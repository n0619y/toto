"""PSA の注文一覧の取り込み（capture.js が保存した JSON）を、注文の表・カードの表・PSA10 率に直す。

読む順: 埋め込みの JSON → table → 本文の正規表現。前のもので拾えた注文・カードは、後ろのもので上書きしない
（空いている項目だけ埋める）。拾えなかった注文は「未解析」として残す。

PSA の画面の作りは見えていないので、項目名は「それらしい名前」の候補で当てている。実物に合わせて候補を足す。
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ORDER_COLS = ["注文番号", "提出番号", "状態", "サービス", "枚数", "日付", "年", "読めたカード", "解析", "出どころ", "URL"]
CARD_COLS = ["注文番号", "cert番号", "カード名", "グレード", "グレード数値", "出どころ"]
RATE_COLS = ["区分", "注文番号", "日付", "カード", "グレードあり", "PSA10", "PSA9", "PSA8以下", "グレードなし", "PSA10率"]

_norm = lambda k: re.sub(r"[^a-z0-9]", "", str(k).lower())

# 埋め込み JSON の項目名（小文字・記号なしに直したもの）の候補。先にあるものを優先する
K_ORDER = ["ordernumber", "orderno", "ordernum", "orderid", "order"]
K_SUB = ["submissionnumber", "submissionno", "submissionnum", "submissionid", "submission"]
K_STATUS = ["orderstatus", "currentstatus", "statusname", "statusdescription", "status", "state", "stage"]
K_SERVICE = ["servicelevelname", "servicelevel", "servicename", "service", "plan", "tier"]
K_QTY = ["itemcount", "totalitems", "numberofitems", "itemscount", "quantity", "qty", "cardcount", "totalcards"]
K_DATE = ["orderdate", "ordereddate", "createdat", "createddate", "datecreated", "submitteddate", "submittedat",
          "receiveddate", "arriveddate", "completeddate", "shippeddate", "date"]
K_CERT = ["certnumber", "certno", "certificationnumber", "certificatenumber", "certnum", "certid", "cert"]
K_GRADE = ["gradedescription", "finalgrade", "gradename", "itemgrade", "cardgrade", "grade"]
K_NAME = ["itemdescription", "carddescription", "description", "cardname", "itemname", "subject", "title", "name"]
K_LABEL = ["name", "label", "title", "description", "text", "value", "displayname"]

GRADE_WORD = (r"GEM[\s-]*MT|GEM[\s-]*MINT|NM[\s-]*MT\+?|EX[\s-]*MT\+?|VG[\s-]*EX\+?|MINT|NM\+?|EX\+?|VG\+?|GOOD\+?|FAIR|FR|POOR|PR|PSA")
GRADE_RE = re.compile(rf"\b(?:{GRADE_WORD})\s*(10|[1-9](?:\.5)?)\b(?!\s*[/:\-]\s*\d)", re.I)
NOGRADE_RE = re.compile(r"\b(AUTHENTIC(?:\s+ALTERED)?|ALTERED|N[0-9]|NO\s+GRADE|UNGRADED|MIN(?:IMUM)?\s+GRADE)\b", re.I)
CERT_RE = re.compile(r"(?<![\d.,/$#-])(\d{8,9})(?![\d.,/-])")
ORDER_TEXT_RE = re.compile(r"\bOrder\s*(?:#|No\.?|Number|ID)?\s*[:#]?\s*#?\s*(\d{5,10})\b", re.I)
SUB_TEXT_RE = re.compile(r"\bSub(?:mission)?\s*(?:#|No\.?|Number|ID)?\s*[:#]?\s*#?\s*(\d{5,10})\b", re.I)
STATUS_TEXT_RE = re.compile(r"\b(?:Order\s+)?Status\s*:?\s*([A-Za-z][A-Za-z &/-]{2,40})")
SERVICE_TEXT_RE = re.compile(r"\bService(?:\s+Level)?\s*:?\s*([A-Za-z][A-Za-z0-9 ()&/-]{2,40})")
QTY_TEXT_RE = re.compile(r"\b(?:Items|Quantity|Qty|Cards)\s*[:(]?\s*(\d{1,4})\b", re.I)
DATE_TEXT_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b")


def _scalar(v) -> str:
    """項目の値を文字にする。{name: ..} のような入れ子は、名前らしい項目を採る。"""
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, (str, int, float)):
        s = str(v).strip()
        return "" if s == "[削除]" else s
    if isinstance(v, dict):
        low = {_norm(k): x for k, x in v.items()}
        for k in K_LABEL:
            if k in low and not isinstance(low[k], (dict, list)):
                return _scalar(low[k])
    return ""


def _pick(low: dict, keys: list[str]) -> str:
    for k in keys:
        if k in low:
            s = _scalar(low[k])
            if s:
                return s
    return ""


def grade_number(grade: str) -> float | None:
    """「GEM MT 10」「PSA 9」「10」から数値を取る。数値の無いグレード（Authentic など）は None。"""
    s = str(grade or "").strip()
    if not s or NOGRADE_RE.search(s):
        return None
    m = GRADE_RE.search(s) or re.fullmatch(r"(10|[1-9](?:\.5)?)(?:\.0)?", s) or re.search(r"(?:^|\s)(10|[1-9](?:\.5)?)\s*(?:\(\w+\))?$", s)
    return float(m.group(1)) if m else None


def year_of(date: str) -> str:
    m = re.search(r"\b(20\d\d)\b", str(date or ""))
    return m.group(1) if m else ""


def _digits(s, lo=5, hi=10) -> str:
    m = re.fullmatch(rf"#?\s*(\d{{{lo},{hi}}})", str(s or "").strip())
    return m.group(1) if m else ""


class Book:
    """注文とカードをためる入れ物。同じ注文・同じ cert は 1 つにまとめ、空いている項目だけ埋める。"""

    def __init__(self):
        self.orders: dict[str, dict] = {}
        self.cards: dict[str, dict] = {}
        self._n = 0

    def order(self, order_no="", sub_no="", source="", **fields) -> dict | None:
        order_no, sub_no = _digits(order_no) or str(order_no or "").strip(), _digits(sub_no) or str(sub_no or "").strip()
        if not order_no and not sub_no:
            return None
        row = self.orders.get("o" + order_no) if order_no else None
        if row is None and sub_no:
            row = next((o for o in self.orders.values() if o["提出番号"] == sub_no and (not order_no or not o["注文番号"])), None)
        if row is None:
            row = {c: "" for c in ORDER_COLS}
            row["出どころ"] = source
            self._n += 1
            self.orders["o" + order_no if order_no else f"s{sub_no}"] = row
        elif order_no and not row["注文番号"]:                     # 提出番号だけで作った行に、注文番号が付いた
            key = next(k for k, v in self.orders.items() if v is row)
            del self.orders[key]
            self.orders["o" + order_no] = row
        for col, val in {"注文番号": order_no, "提出番号": sub_no, **fields}.items():
            val = str(val or "").strip()
            if val and not row.get(col):
                row[col] = val
        return row

    def card(self, order_no="", cert="", name="", grade="", source="") -> None:
        cert, name, grade = _digits(cert, 7, 10), str(name or "").strip(), str(grade or "").strip()
        if not cert and not name and not grade:
            return
        order_no = str(order_no or "").strip()
        key = "c" + cert if cert else f"n{order_no}|{name}|{len(self.cards)}"
        row = self.cards.get(key)
        if row is None:
            row = self.cards[key] = {"注文番号": "", "cert番号": cert, "カード名": "", "グレード": "", "グレード数値": "", "出どころ": source}
        for col, val in {"注文番号": order_no, "カード名": name, "グレード": grade}.items():
            if val and not row[col]:
                row[col] = val


# ---- 1. 埋め込み JSON ----

def _from_json(node, book: Book, ctx: str, source: str, found: dict) -> None:
    if isinstance(node, list):
        for x in node:
            _from_json(x, book, ctx, source, found)
        return
    if not isinstance(node, dict):
        return
    low = {_norm(k): v for k, v in node.items()}
    cert = _digits(_pick(low, K_CERT), 7, 10)
    grade = _pick(low, K_GRADE)
    order_no = _digits(_pick(low, K_ORDER))
    sub_no = _digits(_pick(low, K_SUB))
    if cert or (grade and _pick(low, K_NAME) and (ctx or order_no)):
        book.card(order_no or ctx, cert, _pick(low, K_NAME), grade, source)
        found["cards"] += 1
    elif order_no or sub_no:
        row = book.order(order_no, sub_no, source, 状態=_pick(low, K_STATUS), サービス=_pick(low, K_SERVICE),
                         枚数=_pick(low, K_QTY), 日付=_pick(low, K_DATE))
        found["orders"] += 1
        ctx = (row or {}).get("注文番号") or order_no or sub_no or ctx
    for v in node.values():
        if isinstance(v, (dict, list)):
            _from_json(v, book, ctx, source, found)


# ---- 2. table ----

def _col(header: list[str], pattern: str, avoid: str = "") -> int | None:
    for i, h in enumerate(header):
        if re.search(pattern, h, re.I) and not (avoid and re.search(avoid, h, re.I)):
            return i
    return None


def _from_tables(tables, book: Book, ctx: str, source: str, found: dict) -> None:
    for table in tables or []:
        rows = [[str(c or "").strip() for c in r] for r in table if isinstance(r, list)]
        if len(rows) < 2:
            continue
        head = rows[0]
        c_cert, c_grade = _col(head, r"cert"), _col(head, r"grade", r"service|level|type")
        c_order, c_sub = _col(head, r"order", r"date|status|type"), _col(head, r"submission|sub\s*#", r"date|status|type")
        get = lambda r, i: r[i] if i is not None and i < len(r) else ""
        if c_cert is not None or c_grade is not None:
            c_name = _col(head, r"description|item|card|name|subject", r"cert|grade|#|count|qty|items")
            for r in rows[1:]:
                cert = _digits(get(r, c_cert), 7, 10)
                if not cert and not get(r, c_grade) and not get(r, c_name):
                    continue
                book.card(_digits(get(r, c_order)) or ctx, cert, get(r, c_name), get(r, c_grade), source)
                found["cards"] += 1
        elif c_order is not None or c_sub is not None:
            c_status, c_service = _col(head, r"status|state"), _col(head, r"service|level|plan")
            c_qty, c_date = _col(head, r"items|qty|quantity|cards|count"), _col(head, r"date|created|received|placed")
            for r in rows[1:]:
                if book.order(_digits(get(r, c_order)), _digits(get(r, c_sub)), source, 状態=get(r, c_status),
                              サービス=get(r, c_service), 枚数=_digits(get(r, c_qty), 1, 4), 日付=get(r, c_date)):
                    found["orders"] += 1


# ---- 3. 本文の正規表現 ----

def _from_text(text: str, book: Book, ctx: str, source: str, found: dict, one_order: bool, scan_cards: bool = True) -> str:
    text = str(text or "")
    orders = list(dict.fromkeys(ORDER_TEXT_RE.findall(text)))
    subs = list(dict.fromkeys(SUB_TEXT_RE.findall(text)))
    if one_order and (ctx or len(orders) == 1 or (not orders and len(subs) == 1)):
        first = lambda rx: (rx.search(text).group(1).strip() if rx.search(text) else "")
        row = book.order(ctx or (orders[0] if orders else ""), subs[0] if len(subs) == 1 else "", source,
                         状態=first(STATUS_TEXT_RE).split("\n")[0], サービス=first(SERVICE_TEXT_RE).split("\n")[0],
                         枚数=first(QTY_TEXT_RE), 日付=first(DATE_TEXT_RE))
        if row:
            found["orders"] += 1
            ctx = row["注文番号"] or ctx
    elif not one_order:
        for o in orders:                                            # 一覧の本文: 番号だけ拾い、行は作っておく
            if book.order(o, "", source):
                found["orders"] += 1
    if not scan_cards:
        return ctx
    known = set(orders) | set(subs) | {ctx}
    known |= {o[c] for o in book.orders.values() for c in ("注文番号", "提出番号")}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        for m in CERT_RE.finditer(line):
            cert = m.group(1)
            if cert in known or re.search(r"(order|submission|sub|tracking|invoice|phone|tel)\s*(#|no\.?|number|id)?\s*[:#]?\s*#?\s*$",
                                          line[:m.start()], re.I):
                continue
            window = [line] + [x for x in lines[i + 1:i + 4]]
            grade, name = "", ""
            for j, w in enumerate(window):
                if j and CERT_RE.search(w):
                    break                                           # 次のカードの行に入った
                g = GRADE_RE.search(w) or NOGRADE_RE.search(w)
                if g and not grade:
                    grade = g.group(0).strip()
            rest = CERT_RE.sub(" ", line)
            rest = GRADE_RE.sub(" ", NOGRADE_RE.sub(" ", rest))
            rest = re.sub(r"\b(cert(ification)?|grade)\b\s*(#|no\.?|number)?\s*:?", " ", rest, flags=re.I)
            name = re.sub(r"\s+", " ", rest).strip(" \t|:-#")
            if len(name) < 4 and i > 0 and not CERT_RE.search(lines[i - 1]) and not GRADE_RE.search(lines[i - 1]):
                name = lines[i - 1][:160]
            book.card(ctx, cert, name, grade, source)
            found["cards"] += 1
    return ctx


def _url_number(url: str) -> str:
    path = re.sub(r"^https?://[^/]+", "", str(url or ""))
    nums = re.findall(r"\d{5,10}", path)
    return nums[-1] if nums else ""


def _doc(doc: dict, book: Book, is_detail: bool, label: str) -> dict:
    """1 つのページ（一覧か詳細）を読む。どの段で何件拾えたかを返す。"""
    found = {"orders": 0, "cards": 0}
    ctx = ""
    before_cards = len(book.cards)
    if is_detail:
        # 詳細ページの注文番号: 本文に「Order # 123」が 1 つだけあればそれ、次に埋め込み JSON に 1 つだけある注文番号、
        # どちらも無ければ URL の数字
        nums = list(dict.fromkeys(ORDER_TEXT_RE.findall(str(doc.get("text") or ""))))
        if len(nums) != 1:
            probe = Book()
            for item in doc.get("json") or []:
                _from_json(item.get("data") if isinstance(item, dict) else item, probe, "", "", {"orders": 0, "cards": 0})
            nums = [o["注文番号"] for o in probe.orders.values() if o["注文番号"]]
        ctx = nums[0] if len(nums) == 1 else _url_number(doc.get("url"))
    for item in doc.get("json") or []:
        _from_json(item.get("data") if isinstance(item, dict) else item, book, ctx, f"{label}:JSON", found)
    _from_tables(doc.get("tables"), book, ctx, f"{label}:表", found)
    # 本文は最後の手段。一覧では、JSON と表のどちらからも何も拾えなかったときだけ読む
    # （一覧の本文には注文番号が並ぶので、cert と取り違えやすい）
    if is_detail or not (found["orders"] or found["cards"]):
        # 詳細でも、JSON か表でカードが拾えていれば、本文からは注文の項目だけ補う（数字の取り違えを避ける）
        _from_text(doc.get("text"), book, ctx, f"{label}:本文", found, one_order=is_detail, scan_cards=not found["cards"])
    found["new_cards"] = len(book.cards) - before_cards
    found["ctx"] = ctx
    return found


def parse(captures: list[dict]) -> dict:
    """capture.js の JSON（1 個以上）を読み、orders / cards / rates / notes を返す。"""
    book = Book()
    notes: list[str] = []
    unparsed: list[dict] = []
    for n, cap in enumerate(captures, 1):
        if not isinstance(cap, dict) or "page" not in cap:
            raise ValueError(f"{n} 個目のファイルは、取り込みの JSON ではありません（page がありません）")
        page = cap.get("page") or {}
        page_url = str(page.get("url") or "")
        details = [d for d in cap.get("details") or [] if isinstance(d, dict)]
        # 注文の詳細の画面で「このページだけ保存」したものは、詳細として読む
        page_is_detail = not details and bool(_url_number(page_url)) and not (page.get("links") or [])
        res = _doc(page, book, page_is_detail, "詳細" if page_is_detail else "一覧")
        if not res["orders"] and not res["new_cards"]:
            notes.append(f"ファイル {n}: 開いていたページから注文もカードも拾えませんでした。")
        done = set()
        for d in details:
            num = _url_number(d.get("url"))
            done.add(str(d.get("url") or ""))
            if d.get("error"):
                unparsed.append({"num": num, "url": d.get("url") or "", "why": f"未解析（{d['error']}）"})
                continue
            r = _doc(d, book, True, "詳細")
            if not r["new_cards"] and not r["cards"]:
                unparsed.append({"num": r["ctx"] or num, "url": d.get("url") or "", "why": "未解析（詳細ページからカードを拾えない）"})
            elif r["ctx"]:
                row = book.orders.get("o" + r["ctx"])
                if row is not None and not row["URL"]:
                    row["URL"] = str(d.get("url") or "")
        for link in page.get("links") or []:
            href = str((link or {}).get("href") or "")
            if href and href not in done and not page_is_detail and (details or cap.get("stopped") or cap.get("skipped_over_limit")):
                unparsed.append({"num": _url_number(href), "url": href, "why": "未解析（詳細を読んでいない）"})
        if cap.get("stopped"):
            notes.append(f"ファイル {n}: 途中で止まっています（{cap['stopped']}）。")
        if cap.get("skipped_over_limit"):
            notes.append(f"ファイル {n}: 一度に読める件数を超えた {cap['skipped_over_limit']} 件は読んでいません。")

    # 本文から拾った「cert」が、じつは注文番号・提出番号だったものを外す
    numbers = {o[c] for o in book.orders.values() for c in ("注文番号", "提出番号")} - {""}
    cards = [c for c in book.cards.values() if not (c["出どころ"].endswith("本文") and c["cert番号"] in numbers)]
    for c in cards:
        g = grade_number(c["グレード"])
        c["グレード数値"] = "" if g is None else (int(g) if g == int(g) else g)
    count: dict[str, int] = {}
    for c in cards:
        count[c["注文番号"]] = count.get(c["注文番号"], 0) + 1
    # 番号が提出番号としてしか知られていないカードは、その注文へ寄せる
    by_sub = {o["提出番号"]: o["注文番号"] for o in book.orders.values() if o["提出番号"] and o["注文番号"]}
    for c in cards:
        if c["注文番号"] in by_sub and "o" + c["注文番号"] not in book.orders:
            c["注文番号"] = by_sub[c["注文番号"]]
    count = {}
    for c in cards:
        count[c["注文番号"]] = count.get(c["注文番号"], 0) + 1

    for u in unparsed:
        row = book.orders.get("o" + u["num"]) or next((o for o in book.orders.values() if u["num"] and o["提出番号"] == u["num"]), None)
        if row is None:
            row = {c: "" for c in ORDER_COLS}
            row.update({"注文番号": u["num"], "出どころ": "リンク"})
            book.orders["u" + (u["num"] or u["url"])] = row
        if not count.get(row["注文番号"]):
            row["解析"] = u["why"]
        row["URL"] = row["URL"] or u["url"]
    for num in count:                                               # カードだけ見つかって、注文の行が無いもの
        if num and "o" + num not in book.orders and not any(o["注文番号"] == num for o in book.orders.values()):
            book.order(num, "", "カードから")
    orders = list(book.orders.values())
    for o in orders:
        n_cards = count.get(o["注文番号"], 0) if o["注文番号"] else 0
        o["読めたカード"] = n_cards
        o["年"] = year_of(o["日付"])
        if n_cards:
            o["解析"] = "済"
        elif not o["解析"]:
            o["解析"] = "カード未取得"
    return {"orders": orders, "cards": cards, "rates": rates(orders, cards), "notes": notes}


def _rate_row(kind: str, order_no: str, date: str, cards: list[dict]) -> dict:
    nums = [c["グレード数値"] for c in cards if c["グレード数値"] != ""]
    g10 = sum(1 for g in nums if g == 10)
    return {"区分": kind, "注文番号": order_no, "日付": date, "カード": len(cards), "グレードあり": len(nums),
            "PSA10": g10, "PSA9": sum(1 for g in nums if 9 <= g < 10), "PSA8以下": sum(1 for g in nums if g < 9),
            "グレードなし": len(cards) - len(nums), "PSA10率": f"{g10 / len(nums) * 100:.1f}%" if nums else ""}


def rates(orders: list[dict], cards: list[dict]) -> list[dict]:
    """PSA10 率。分母は、数値のグレードが付いたカード（Authentic や未確定は入れない）。"""
    out = [_rate_row("全体", "", "", cards)]
    date_of = {o["注文番号"]: o["日付"] for o in orders if o["注文番号"]}
    years: dict[str, list[dict]] = {}
    for c in cards:
        years.setdefault(year_of(date_of.get(c["注文番号"], "")) or "日付不明", []).append(c)
    if set(years) != {"日付不明"}:
        out += [_rate_row(f"年別 {y}", "", "", cs) for y, cs in sorted(years.items())]
    seen: list[str] = []
    for c in cards:
        if c["注文番号"] not in seen:
            seen.append(c["注文番号"])
    out += [_rate_row("注文別", num or "(注文不明)", date_of.get(num, ""), [c for c in cards if c["注文番号"] == num]) for num in seen]
    return out


def load(paths: list[str]) -> list[dict]:
    caps = []
    for p in paths:
        try:
            caps.append(json.loads(Path(p).read_text(encoding="utf-8-sig")))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{p} を JSON として読めません: {exc}") from exc
    return caps


def write(result: dict, out_dir: str) -> list[Path]:
    """注文一覧.csv / カード一覧.csv / PSA10率.csv と、3 枚のシートを持つ Excel を書く。"""
    from openpyxl import Workbook

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sheets = [("注文一覧", ORDER_COLS, result["orders"]), ("カード一覧", CARD_COLS, result["cards"]),
              ("PSA10率", RATE_COLS, result["rates"])]
    paths = []
    wb = Workbook()
    wb.remove(wb.active)
    for name, cols, rows in sheets:
        path = out / f"{name}.csv"
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        paths.append(path)
        ws = wb.create_sheet(name)
        ws.append(cols)
        for r in rows:
            ws.append([r.get(c, "") for c in cols])
        ws.freeze_panes = "A2"
        for i, c in enumerate(cols):
            ws.column_dimensions[chr(65 + i)].width = 44 if c in ("カード名", "URL") else 16
    xlsx = out / "PSA取り込み.xlsx"
    wb.save(xlsx)
    return paths + [xlsx]


def summary(result: dict) -> str:
    orders, cards, total = result["orders"], result["cards"], result["rates"][0]
    pending = [o for o in orders if o["解析"] != "済"]
    lines = [f"注文 {len(orders)} 件（うちカードまで読めた {len(orders) - len(pending)} 件、未解析・カード未取得 {len(pending)} 件）",
             f"カード {len(cards)} 枚（グレードあり {total['グレードあり']} 枚、PSA10 {total['PSA10']} 枚、PSA10率 {total['PSA10率'] or '—'}）"]
    return "\n".join(lines + result["notes"])
