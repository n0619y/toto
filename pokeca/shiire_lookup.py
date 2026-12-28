"""帳簿の仕入れ行から、品名で仕入れ単価を拾う（python -m pokeca shiire-lookup）。

入力は 2 つ。どちらも実データはリポジトリの外に置く。
  1. 仕入れ行の CSV（既定の列名: date, name, amount, place, zaiko。qty の列があれば行の数量として読む）
  2. 探したい品目の一覧（CSV: 「品名」「枚数」の列 / テキスト: 1 行 1 品目。行末の「×2」は枚数）

決めごと:
  - 表記ゆれは normalize() の 1 か所で吸収する。
  - 箱・パック・デッキ・セット・カートン・単品の種別が違う行は候補にしない。
  - メモ欄に売却を示す語がある行は除く。鑑定に出しただけの語は除かず、出力に印を付ける。
  - 正規化後の完全一致が「一致」、片方がもう片方を含むだけなら「おそらく」。完全一致があれば包含の行は使わない。
  - 金額は pick="high"（候補のうち高いほう）か pick="newest"（新しい仕入れから 1 枚ずつ当てる）。
"""

from __future__ import annotations

import csv
import re
import unicodedata
from datetime import date
from pathlib import Path

# メモ欄の語。設定（config/pokeca.yaml の shiire_lookup）か引数で差し替えられる。
SOLD_WORDS = ["売却", "売", "販売済"]
SUBMITTED_WORDS = ["アメリカ", "レギュラー", "提出", "鑑定", "PSA"]

# 種別の判定。上から順に見て、最初に当たったものにする（「拡張パック ○○ BOX」は箱）。
KINDS = [
    ("カートン", ["カートン", "carton"]),
    ("箱", ["ボックス", "box", "箱"]),
    ("デッキ", ["デッキ", "deck"]),
    ("セット", ["セット", "set"]),
    ("パック", ["パック", "pack"]),
]
PLAIN = "単品"

COLUMNS = {"date": "date", "name": "name", "amount": "amount", "place": "place", "zaiko": "zaiko", "qty": "qty"}
OUT_COLS = ["探した品名", "枚目", "仕入れ単価", "仕入日", "購入場所", "確からしさ", "帳簿の出どころ", "候補の数", "メモ"]
OUT_NAME = "仕入れ単価の照合.xlsx"

_KEEP = set("&()/+")
_BRACKETS = str.maketrans("[]{}【】〔〕「」『』〈〉《》", "()()()()()()()()")
_KANA = re.compile(r"[ァ-ヴヽヾ]")


def _nfkc(v) -> str:
    return unicodedata.normalize("NFKC", "" if v is None else str(v)).strip()


def normalize(name) -> str:
    """品名の表記ゆれを吸収した比較用の文字列を返す。

    全角/半角・大文字小文字（NFKC と小文字化）、ひらがな→カタカナ、空白・中黒・★ などの記号の除去、
    括弧の種類の統一、「ボックス/箱」→ box、「1BOX」「1パック」の 1 の除去、語の末尾の長音（ルフィー → ルフィ）を扱う。
    語の途中の長音は残す（メガトーキョー と メガトウキョー は別の文字列のまま）。
    """
    s = _nfkc(name).lower().translate(_BRACKETS)
    s = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)      # ひらがな → カタカナ
    s = s.replace("ボックス", "box").replace("箱", "box")
    # 文字・数字と、意味のある記号（& ( ) / +）だけ残す。空白、中黒、★、ピリオド、アポストロフィは落ちる。
    s = "".join(c for c in s if c in _KEEP or unicodedata.category(c)[0] in "LN")
    s = re.sub(r"(?<!\d)1(?=box|パック|デッキ|セット|カートン)", "", s)                  # 「1BOX」「1パック」の 1
    # 長音は、次がカタカナのときだけ残す（＝語の途中）。語の末尾の長音は落とす。
    out = []
    for i, c in enumerate(s):
        if c == "ー" and not (i + 1 < len(s) and _KANA.match(s[i + 1])):
            continue
        out.append(c)
    return "".join(out)


def kind_of(name, kinds=None) -> str:
    """品名から種別（箱・パック・デッキ・セット・カートン・単品）を決める。"""
    s = _nfkc(name).lower()
    for kind, words in kinds or KINDS:
        for w in words:
            w = w.lower()
            # 英字の語は単語として現れたときだけ（"reset" を set と読まない）
            if w.isascii():
                if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", s):
                    return kind
            elif w in s:
                return kind
    return PLAIN


def parse_amount(v) -> float | None:
    s = _nfkc(v).replace(",", "").replace("円", "").replace("¥", "").replace("\\", "").replace(" ", "")
    if not s:
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    return int(n) if n == int(n) else n


def parse_date(v) -> date | None:
    """2030-01-05 / 2030/1/5 / 2030年1月5日 / 20300105 を読む。年の無い日付は読まない（順番が決められないため）。"""
    s = _nfkc(v)
    m = re.match(r"^(\d{4})\D+(\d{1,2})\D+(\d{1,2})", s) or re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if not m:
        return None
    try:
        return date(*(int(x) for x in m.groups()))
    except ValueError:
        return None


def _decode(path) -> str:
    data = Path(path).expanduser().read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"{path}: 文字コードが読めません（UTF-8 か Shift_JIS で保存してください）")


def _open_rows(path) -> list[list[str]]:
    return list(csv.reader(_decode(path).splitlines()))


def read_ledger(path, columns: dict | None = None, amount_is_total: bool = False) -> list[dict]:
    """仕入れ行の CSV を読む。row は CSV の行番号（見出しが 1 行目）。"""
    cols = {**COLUMNS, **(columns or {})}
    rows = _open_rows(path)
    if not rows:
        raise ValueError(f"{path}: 行がありません")
    head = [_nfkc(h) for h in rows[0]]
    for need in ("name", "amount"):
        if cols[need] not in head:
            raise ValueError(f"{path}: 列「{cols[need]}」がありません（見出し: {', '.join(head)}）。"
                             f"列名が違うときは --col-{need} で指定してください")
    idx = {k: head.index(v) for k, v in cols.items() if v in head}
    get = lambda r, k: _nfkc(r[idx[k]]) if k in idx and idx[k] < len(r) else ""
    out = []
    for n, r in enumerate(rows[1:], 2):
        name = get(r, "name")
        if not name:
            continue
        qty = parse_amount(get(r, "qty"))
        qty = int(qty) if qty and qty >= 1 else 1
        amount = parse_amount(get(r, "amount"))
        if amount is not None and amount_is_total and qty > 1:
            amount = round(amount / qty)
        out.append({"row": n, "name": name, "amount": amount, "date_text": get(r, "date"),
                    "date": parse_date(get(r, "date")), "place": get(r, "place"), "memo": get(r, "zaiko"), "qty": qty})
    return out


_QTY_TAIL = re.compile(r"\s*(?:[×✕✖]|(?<=\s)[xX＊*])\s*(\d+)\s*(?:枚|個|箱|パック)?\s*$")
_ITEM_HEADS = {"name": ("品名", "name", "カード名", "商品名"), "qty": ("枚数", "qty", "個数", "数量", "数")}


def read_items(path) -> list[dict]:
    """探したい品目の一覧を読む。CSV（見出しに「品名」か name がある）か、1 行 1 品目のテキスト。"""
    rows = _open_rows(path)
    head = [_nfkc(h).lower() for h in rows[0]] if rows else []
    ni = next((head.index(h) for h in _ITEM_HEADS["name"] if h in head), None)
    items = []
    if ni is not None:
        qi = next((head.index(h) for h in _ITEM_HEADS["qty"] if h in head), None)
        for r in rows[1:]:
            name = _nfkc(r[ni]) if ni < len(r) else ""
            if not name:
                continue
            q = parse_amount(r[qi]) if qi is not None and qi < len(r) else None
            items.append({"name": name, "qty": int(q) if q and q >= 1 else 1})
        return items
    # テキスト: タブより後ろ（金額のメモなど）は読まない。行末の「×2」だけを枚数にする。
    for line in _decode(path).splitlines():
        name = line.split("\t")[0].strip()
        if not name or name.startswith("#"):
            continue
        qty = 1
        m = _QTY_TAIL.search(name)
        if m and name[:m.start()].strip():
            name, qty = name[:m.start()].strip(), max(int(m.group(1)), 1)
        items.append({"name": _nfkc(name), "qty": qty})
    return items


def _contains(long: str, short: str) -> bool:
    """short が long に含まれるか。数字の途中で切れる当たり方（Lv1 と Lv10）は含むと見なさない。"""
    if len(short) < 2 or len(short) >= len(long):
        return False
    start = long.find(short)
    while start != -1:
        end = start + len(short)
        cut_head = short[0].isdigit() and start > 0 and long[start - 1].isdigit()
        cut_tail = short[-1].isdigit() and end < len(long) and long[end].isdigit()
        if not cut_head and not cut_tail:
            return True
        start = long.find(short, start + 1)
    return False


def _core(norm: str) -> str:
    """種別の語を外した品名（種別だけが違う行があるかを知らせるために使う）。"""
    return re.sub(r"box|パック|デッキ|セット|カートン", "", norm)


def _has(memo: str, words) -> list[str]:
    m = _nfkc(memo).lower()
    return [w for w in words if _nfkc(w).lower() in m]


def lookup(ledger: list[dict], items: list[dict], pick: str = "high", sold_words=None, submitted_words=None,
           kinds=None) -> dict:
    """品目ごとに仕入れ行を当てる。返り値は {"rows": 出力の行（辞書）, "counts": 件数}。"""
    if pick not in ("high", "newest"):
        raise ValueError("pick は high か newest")
    sold_words = SOLD_WORDS if sold_words is None else sold_words
    submitted_words = SUBMITTED_WORDS if submitted_words is None else submitted_words
    pool, sold, no_amount = [], 0, 0
    for r in ledger:
        if _has(r["memo"], sold_words):
            sold += 1
            continue
        if r["amount"] is None:
            no_amount += 1
            continue
        pool.append({**r, "norm": normalize(r["name"]), "kind": kind_of(r["name"], kinds), "left": r["qty"],
                     "submitted": bool(_has(r["memo"], submitted_words))})
    # 新しい順: 日付が読める行が先（新しいほど先）、読めない行は後ろ。同じ日なら帳簿で下にある行が先。
    newest_first = lambda c: (c["date"] is not None, c["date"] or date.min, c["row"])

    out = []
    for it in items:
        norm, kind = normalize(it["name"]), kind_of(it["name"], kinds)
        same_kind = [c for c in pool if c["kind"] == kind]
        cands, conf = [c for c in same_kind if c["norm"] == norm], "一致"
        if not cands and norm:
            cands, conf = [c for c in same_kind if _contains(c["norm"], norm) or _contains(norm, c["norm"])], "おそらく"
        notes = []
        core = _core(norm)
        other_kind = sorted({c["kind"] for c in pool if c["kind"] != kind and len(core) >= 2 and
                             (_core(c["norm"]) == core or _contains(_core(c["norm"]), core))})
        names = sorted({c["name"] for c in cands})
        if conf == "おそらく" and len(names) > 1:
            notes.append(f"要確認: 品名の違う候補が {len(names)} 通り（{' / '.join(names[:5])}{' ほか' if len(names) > 5 else ''}）")
        if not cands:
            notes.append("帳簿に見つからない" + (f"（種別の違う行はあり: {'・'.join(other_kind)}。探した側は{kind}）" if other_kind else ""))
        n_cands = sum(c["qty"] for c in cands)

        if pick == "high":
            best = max(cands, key=lambda c: (c["amount"], newest_first(c)), default=None)
            chosen = [best] * it["qty"]
            if best and len({c["amount"] for c in cands}) > 1:
                notes.append("金額の違う候補あり。高いほうを採用")
        else:
            chosen = []
            for c in sorted(cands, key=newest_first, reverse=True):
                while c["left"] > 0 and len(chosen) < it["qty"]:
                    c["left"] -= 1
                    chosen.append(c)
            if any(c["date"] is None for c in chosen):
                notes.append("仕入日が読めない行あり（新しい順は帳簿の並びで判断）")
            chosen += [None] * (it["qty"] - len(chosen))

        for i, c in enumerate(chosen, 1):
            memo = list(notes)
            if c is None and cands:
                memo.append(f"要確認: 候補が足りない（{it['qty']} 枚のうち当てられたのは {sum(x is not None for x in chosen)} 枚）")
            if c and c["submitted"]:
                memo.append(f"提出済みのメモあり（{c['memo']}）")
            out.append({
                "探した品名": it["name"], "枚目": i,
                "仕入れ単価": c["amount"] if c else None,
                "仕入日": (c["date"].isoformat() if c["date"] else c["date_text"]) if c else None,
                "購入場所": c["place"] if c else None,
                "確からしさ": conf if c else "不明",
                "帳簿の出どころ": f"{c['row']} 行目: {c['name']}" if c else None,
                "候補の数": n_cands,
                "メモ": "。".join(memo),
            })
    conf_count = lambda v: sum(r["確からしさ"] == v for r in out)
    return {"rows": out, "counts": {
        "rows": len(out), "exact": conf_count("一致"), "maybe": conf_count("おそらく"), "unknown": conf_count("不明"),
        "check": sum("要確認" in r["メモ"] for r in out), "sold": sold, "no_amount": no_amount, "ledger": len(ledger)}}


def write(result: dict, out_dir, pick: str = "high") -> Path:
    """Excel を 1 つ書く（同じ名前で上書き）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    path = out / OUT_NAME
    wb = Workbook()
    ws = wb.active
    ws.title = "仕入れ単価"
    ws.append(OUT_COLS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="344054")
        c.alignment = Alignment(horizontal="center")
    warn = PatternFill("solid", fgColor="FEF0C7")
    for r in result["rows"]:
        ws.append([r[c] for c in OUT_COLS])
        if r["確からしさ"] != "一致" or "要確認" in r["メモ"]:
            for c in ws[ws.max_row]:
                c.fill = warn
    for i, col in enumerate(OUT_COLS, 1):
        width = max([len(col)] + [len(str(r[col] or "")) for r in result["rows"]]) * 1.8 + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 8), 60)
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        row[0].number_format = "#,##0"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    c = result["counts"]
    how = "候補が複数なら高いほう" if pick == "high" else "新しい仕入れから 1 枚ずつ"
    ws.cell(len(result["rows"]) + 3, 1,
            f"金額の決め方: {how}。色の付いた行は「一致」でないか、要確認の行。"
            f"帳簿 {c['ledger']} 行のうち、売却済みで除いた行 {c['sold']}、金額が空で除いた行 {c['no_amount']}。"
            ).font = Font(color="667085", size=9)
    wb.save(path)
    return path
