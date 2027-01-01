"""在庫・入荷予定リストの出力（社内用・公開用・海外向けの 3 種を 1 回で作る）。

- 社内用: 1 枚 1 行。買取の最高値と店、照合の結果つき。
- 公開用: 同じカード・同じグレードをまとめて数量にする。価格は載せない。
- 海外向け: 公開用と同じ並びに、ドル建ての価格を付ける。価格は「海外に売ったときの手残りが、
  国内買取の最高値 ×(1 − 引く割合) になる額」。
  提示価格(ドル) = (目標の手残り + 1 枚あたりの固定費) ÷ (1 − 率で引かれる費用) ÷ 為替（切り上げ）。

価格が取れないカードは空欄のままにする（推測で埋めない）。照合できなかった行は「照合」の列で分かる。
出力には実データが入るので、リポジトリの外に書く（呼び出し側で確かめる）。
"""

from __future__ import annotations

import csv
import math
import re
import unicodedata
from pathlib import Path

from .core import card_key

SHEET = "在庫台帳"
# 在庫の一覧の見出し（在庫管理の Excel の列名）と、CSV で使える別名
ALIASES = {
    "id": ("在庫番号", "id", "stock_id"),
    "status": ("状態", "status"),
    "name": ("カード名", "name"),
    "number": ("型番", "番号", "number"),
    "grade": ("グレード", "grade"),
    "cert": ("認定番号", "cert"),
    "submission": ("提出ID", "psa_order"),
    "sold_on": ("売却日", "sold_on"),
    "sold_price": ("販売金額", "sold_price"),
    "card_key": ("card_key",),
}
IN_STOCK, INCOMING = "在庫", "入荷予定"
KUBUN = {"在庫": IN_STOCK, "返却済": IN_STOCK, "鑑定済": IN_STOCK, "鑑定中": INCOMING, "入荷予定": INCOMING}
EN_KUBUN = {IN_STOCK: "In stock", INCOMING: "Incoming"}

MATCHED = "照合済"
MATCHED_SHORT = "照合済(型番の先頭 2 区切りで照合)"
NO_NUMBER = "未照合(型番なし)"
NOT_FOUND = "未照合(買取表に無い)"
NO_GRADE_PRICE = "価格なし(このグレードの買取が無い)"
ODD_GRADE = "価格なし(グレードが PSA の数字でない)"

INTERNAL_COLS = ["在庫番号", "区分", "カード名", "型番", "グレード", "認定番号", "買取の最高値", "最高値の店", "照合",
                 "海外向けの価格(USD)", "海外の手残り(円)", "最高値との差(円)"]
LABEL_COL = INTERNAL_COLS.index("照合")
PUBLIC_COLS = ["No", "区分", "カード名", "型番", "グレード", "数量"]
OVERSEAS_COLS = ["No", "Status", "Card name", "Card No.", "Grade", "Qty", "Price (USD)"]


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return unicodedata.normalize("NFKC", str(v)).strip()


def _pick(row: dict, field: str) -> str:
    for key in ALIASES[field]:
        if key in row and _text(row[key]):
            return _text(row[key])
    return ""


def _status(row: dict, returned: set[str]) -> str:
    """状態の列が無い（または式のままで値が無い）とき、在庫管理の Excel と同じ決め方で出す。"""
    s = _pick(row, "status")
    if s and not s.startswith("="):
        return s
    if _pick(row, "sold_price") or _pick(row, "sold_on"):
        return "売却済"
    if _pick(row, "grade"):
        return "鑑定済"
    sub = _pick(row, "submission")
    if sub:
        return "返却済" if sub in returned else "鑑定中"
    return "在庫"


def _items(rows: list[dict], returned: set[str] = frozenset()) -> list[dict]:
    out = []
    for row in rows:
        name, key = _pick(row, "name"), _pick(row, "card_key")
        number = _pick(row, "number") or (key.split("|")[0] if key else "")
        if not name and not number:
            continue
        grade = _pick(row, "grade")
        out.append({"id": _pick(row, "id"), "status": _status(row, returned), "name": name, "number": number,
                    "grade": "" if grade.upper() == "RAW" else grade, "cert": _pick(row, "cert")})
    return out


def read_stock(path: str | Path) -> list[dict]:
    """在庫の一覧を読む。在庫管理の Excel（「在庫台帳」シート）か、同じ見出しの CSV。"""
    p = Path(path).expanduser()
    if p.suffix.lower() == ".csv":
        with open(p, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if rows and not any(k in rows[0] for k in ALIASES["name"]):
            raise ValueError(f"在庫の一覧に「カード名」の列がありません（{p}）")
        return _items(rows)
    from openpyxl import load_workbook

    wb = load_workbook(p, data_only=True, read_only=True)
    if SHEET not in wb.sheetnames:
        raise ValueError(f"「{SHEET}」シートがありません（{p}）")
    it = wb[SHEET].iter_rows(values_only=True)
    header = None
    for _ in range(5):                       # 見出しは 2 行目（1 行目は区分の帯）
        row = next(it, None)
        if row and "カード名" in [_text(c) for c in row]:
            header = [_text(c) for c in row]
            break
    if header is None:
        raise ValueError(f"「{SHEET}」シートに「カード名」の見出しがありません（{p}）")
    rows = [dict(zip(header, r)) for r in it]
    returned = set()
    if "PSA提出" in wb.sheetnames:           # 提出ID → 返却日が入っていれば返却済
        ps = wb["PSA提出"].iter_rows(min_row=2, values_only=True)
        head = [_text(c) for c in next(ps, ())]
        if "提出ID" in head and "返却日" in head:
            a, b = head.index("提出ID"), head.index("返却日")
            returned = {_text(r[a]) for r in ps if len(r) > max(a, b) and _text(r[a]) and _text(r[b])}
    return _items(rows, returned)


def from_db(stock_rows: list[dict]) -> list[dict]:
    """python -m pokeca stock で登録した在庫（DB の行）を同じ形にする。"""
    return _items(stock_rows)


def _lookup(item: dict, best: dict, keys: set[str]) -> tuple[dict | None, str]:
    """在庫 1 行 → (最高値の行 または None, 照合の結果)。"""
    if not item["number"]:
        return None, NO_NUMBER
    g = re.fullmatch(r"PSA\s*(\d{1,2})", item["grade"].upper()) if item["grade"] else None
    grade = "RAW" if not item["grade"] else (f"PSA{int(g.group(1))}" if g else None)
    full = card_key(item["number"], item["name"])
    cands = [(full, MATCHED)]
    # 「110/076/M6/B」のように弾の記号が後ろに付いた型番は、先頭の 2 区切り（110/076）でも探す
    m = re.match(r"([^/|]+/[^/|]+)/.+", full.split("|")[0])
    if m:
        cands.append((card_key(m.group(1), item["name"]), MATCHED_SHORT))
    for key, label in cands:
        if key in keys:
            if grade is None:
                return None, ODD_GRADE
            offer = best.get((key, grade))
            return (offer, label) if offer else (None, NO_GRADE_PRICE)
    return None, NOT_FOUND


def check_rates(haircut_rate: float = 0, fee_rate: float = 0, fixed_cost_jpy: float = 0) -> None:
    """設定値の範囲を確かめる。おかしければ ValueError。"""
    if not 0 <= float(haircut_rate) < 1:
        raise ValueError("国内最高値から引く割合（haircut_rate）は 0 以上 1 未満にしてください（5% なら 0.05）")
    if not 0 <= float(fee_rate) < 1:
        raise ValueError("率で引かれる費用（fee_rate）は 0 以上 1 未満にしてください（4% なら 0.04）")
    if float(fixed_cost_jpy) < 0:
        raise ValueError("1 枚あたりの固定費（fixed_cost_jpy）は 0 以上にしてください")


def usd_price(best_jpy: float, usd_jpy: float, haircut_rate: float = 0, fee_rate: float = 0,
              fixed_cost_jpy: float = 0, round_usd: float = 1) -> float:
    """国内買取の最高値（円）→ 海外向けの提示価格（ドル）。

    手残りが「最高値 ×(1 − haircut_rate)」になる額を、round_usd の単位に切り上げる
    （切り上げなので、手残りが目標を下回ることはない）。
    """
    check_rates(haircut_rate, fee_rate, fixed_cost_jpy)
    unit = float(round_usd) or 1
    target = float(best_jpy) * (1 - float(haircut_rate))
    raw = (target + float(fixed_cost_jpy)) / (1 - float(fee_rate)) / float(usd_jpy)
    v = math.ceil(round(raw / unit, 6)) * unit
    return int(v) if v == int(v) else round(v, 2)


def net_jpy(usd: float, usd_jpy: float, fee_rate: float = 0, fixed_cost_jpy: float = 0) -> int:
    """提示価格（ドル）で売れたときの手残り（円）。受け取る額から、率の費用と固定費を引く。"""
    return round(float(usd) * float(usd_jpy) * (1 - float(fee_rate)) - float(fixed_cost_jpy))


def build(items: list[dict], best: dict, usd_jpy: float, haircut_rate: float = 0, fee_rate: float = 0,
          fixed_cost_jpy: float = 0, round_usd: float = 1) -> dict:
    """3 種の表（見出しと行）と件数を返す。売却済の行は載せない。"""
    check_rates(haircut_rate, fee_rate, fixed_cost_jpy)

    def quote(price):
        return usd_price(price, usd_jpy, haircut_rate, fee_rate, fixed_cost_jpy, round_usd)

    keys = {k[0] for k in best}
    internal, groups = [], {}
    skipped = 0
    for it in items:
        kubun = KUBUN.get(it["status"])
        if not kubun:
            skipped += 1
            continue
        offer, label = _lookup(it, best, keys)
        price = round(offer["price"]) if offer else None
        internal.append([it["id"], kubun, it["name"], it["number"], it["grade"] or "未鑑定", it["cert"],
                         price if price is not None else "", offer["shop"] if offer else "", label])
        if price is not None:                 # 海外向けの提示価格と、そのときの手残り・国内最高値との差
            usd = quote(price)
            net = net_jpy(usd, usd_jpy, fee_rate, fixed_cost_jpy)
            internal[-1] += [usd, net, net - price]
        else:
            internal[-1] += ["", "", ""]
        gk = (kubun, it["name"], it["number"], it["grade"] or "未鑑定", price)
        groups[gk] = groups.get(gk, 0) + 1
    public, merged = [], {}
    for (kubun, name, number, grade, _), n in groups.items():   # 公開用は価格で分けない
        merged[(kubun, name, number, grade)] = merged.get((kubun, name, number, grade), 0) + n
    for i, ((kubun, name, number, grade), n) in enumerate(merged.items(), 1):
        public.append([i, kubun, name, number, grade, n])
    overseas = []
    for i, ((kubun, name, number, grade, price), n) in enumerate(groups.items(), 1):
        usd = quote(price) if price is not None else ""
        overseas.append([i, EN_KUBUN[kubun], name, number, "Raw" if grade == "未鑑定" else grade, n, usd])
    unmatched = sum(1 for r in internal if r[LABEL_COL].startswith("未照合"))
    return {"internal": (INTERNAL_COLS, internal), "public": (PUBLIC_COLS, public),
            "overseas": (OVERSEAS_COLS, overseas),
            "counts": {"rows": len(internal), "priced": sum(1 for r in internal if r[6] != ""),
                       "unmatched": unmatched, "skipped": skipped}}


def _xlsx(path: Path, title: str, cols: list[str], rows: list[list], note: str = "") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="344054")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append(r)
    for i, col in enumerate(cols, 1):
        width = max([len(str(col))] + [len(str(r[i - 1])) for r in rows]) * 1.8 + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 8), 50)
        if col in ("買取の最高値", "Price (USD)", "海外向けの価格(USD)", "海外の手残り(円)", "最高値との差(円)"):
            for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                row[0].number_format = "#,##0.##" if "USD" in col else "#,##0"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    if note:
        ws.cell(len(rows) + 3, 1, note).font = Font(color="667085", size=9)
    wb.save(path)


def _csv(path: Path, cols: list[str], rows: list[list]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def write(result: dict, out_dir: str | Path, day: str) -> list[Path]:
    """Excel 3 つと、公開用・海外向けの CSV を書く。day は 20300105 の形。"""
    out = Path(out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    p = out / f"在庫リスト_社内用_{day}.xlsx"
    _xlsx(p, "社内用", *result["internal"],
          note="買取の最高値は取得済みの買取表から。空欄は価格が取れなかった行（「照合」の列に理由）。"
               "海外の手残り = 海外向けの価格 × 為替 ×(1 − 率の費用) − 固定費（費用は設定値で、仮の値を含む）。社外に出さない。")
    paths.append(p)
    for name, key, title in ((f"在庫リスト_公開用_{day}", "public", "在庫リスト"),
                             (f"StockList_USD_{day}", "overseas", "Stock list")):
        cols, rows = result[key]
        _xlsx(out / f"{name}.xlsx", title, cols, rows)
        _csv(out / f"{name}.csv", cols, rows)
        paths += [out / f"{name}.xlsx", out / f"{name}.csv"]
    return paths
