"""在庫・入荷予定リスト（stock-lists）。データはすべて作り物。"""
import csv
from pathlib import Path

import pytest
import yaml
from openpyxl import Workbook, load_workbook

from pokeca import stock_lists as sl
from pokeca.__main__ import main
from pokeca.core import best_offers
from pokeca.db import DB

ROOT = Path(__file__).resolve().parents[1]
PRICES = [
    {"shop": "ショップA", "number": "201/165", "name": "サンプルカード甲 SAR", "grade": "PSA10", "price": 52000},
    {"shop": "ショップB", "number": "201/165", "name": "サンプルカード甲 SAR", "grade": "PSA10", "price": 55000},
    {"shop": "ショップA", "number": "201/165", "name": "サンプルカード甲 SAR", "grade": "", "price": 20000},
    {"shop": "ショップA", "number": "110/076", "name": "サンプルカード乙 SAR", "grade": "PSA10", "price": 31000},
]
HEAD = ["在庫番号", "状態", "仕入日", "カード名", "型番", "提出ID", "グレード", "認定番号", "売却日", "販売金額"]
ROWS = [
    ["T-0001", None, None, "サンプルカード甲 SAR", "201/165", "提出1", "PSA10", "00000001", None, None],
    ["T-0002", None, None, "サンプルカード甲 SAR", "201/165", "提出1", "PSA10", "00000002", None, None],
    ["T-0003", None, None, "サンプルカード甲 SAR", "201/165", None, None, None, None, None],          # 未鑑定
    ["T-0004", None, None, "サンプルカード乙 SAR", "110/076/M6/B", "提出1", "PSA10", "00000003", None, None],
    ["T-0005", None, None, "サンプルカード丙", None, None, None, None, None, None],                   # 型番なし
    ["T-0006", None, None, "サンプルカード丁", "999/999", "提出2", None, None, None, None],            # 鑑定中・買取表に無い
    ["T-0007", None, None, "サンプルカード甲 SAR", "201/165", "提出1", "PSA9", "00000004", None, None],  # PSA9 の買取なし
    ["T-0008", None, None, "サンプルカード甲 SAR", "201/165", "提出1", "PSA7以下", None, None, None],
    ["T-0009", None, None, "サンプルカード甲 SAR", "201/165", "提出1", "PSA10", "00000005", "2030-01-05", 60000],  # 売却済
    [None] * 10,
]


@pytest.fixture
def best():
    db = DB(":memory:")
    db.save_prices(PRICES, "2030-01-01")
    return best_offers(db.latest_prices())


def make_xlsx(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "在庫台帳"
    ws.append(["", "自動", "① 仕入れ"])
    ws.append(HEAD)
    for r in ROWS:
        ws.append(r)
    ps = wb.create_sheet("PSA提出")
    ps.append(["説明"])
    ps.append(["提出ID", "提出日", "返却日"])
    ps.append(["提出1", "2030-01-01", "2030-02-01"])
    ps.append(["提出2", "2030-02-01", None])
    wb.save(path)
    return path


def test_read_and_build(tmp_path, best):
    items = sl.read_stock(make_xlsx(tmp_path / "zaiko.xlsx"))
    assert [i["status"] for i in items] == ["鑑定済", "鑑定済", "在庫", "鑑定済", "在庫", "鑑定中", "鑑定済", "鑑定済", "売却済"]
    res = sl.build(items, best, usd_jpy=150, markup_rate=0.10)
    rows = {r[0]: r for r in res["internal"][1]}
    assert "T-0009" not in rows                                    # 売却済は載せない
    assert rows["T-0001"][6:] == [55000, "ショップB", sl.MATCHED]   # 最高値の店
    assert rows["T-0003"][4] == "未鑑定" and rows["T-0003"][6] == 20000
    assert rows["T-0004"][6:] == [31000, "ショップA", sl.MATCHED_SHORT]   # 110/076/M6/B → 110/076
    assert rows["T-0005"][6:] == ["", "", sl.NO_NUMBER]            # 型番なしは空欄・未照合
    assert rows["T-0006"][1] == "入荷予定" and rows["T-0006"][6:] == ["", "", sl.NOT_FOUND]
    assert rows["T-0007"][6:] == ["", "", sl.NO_GRADE_PRICE]       # 別グレードの値で埋めない
    assert rows["T-0008"][6:] == ["", "", sl.ODD_GRADE]            # PSA7以下 を未鑑定の値で埋めない
    assert res["counts"] == {"rows": 8, "priced": 4, "unmatched": 2, "skipped": 1}

    cols, pub = res["public"]
    assert not any("値" in c or "Price" in c or "店" in c for c in cols)
    assert [r for r in pub if r[2] == "サンプルカード甲 SAR" and r[4] == "PSA10"][0][5] == 2   # 同じカードは数量にまとめる
    assert all(not isinstance(v, (int, float)) or v < 100 for r in pub for v in r)             # 価格が紛れ込まない

    cols, ov = res["overseas"]
    assert cols[-1] == "Price (USD)"
    first = [r for r in ov if r[3] == "201/165" and r[4] == "PSA10"][0]
    assert first[1] == "In stock" and first[5] == 2 and first[6] == 404     # 55000 × 1.1 ÷ 150 = 403.3 → 切り上げ
    assert [r for r in ov if r[3] == "201/165" and r[4] == "Raw"][0][6] == 147
    assert [r for r in ov if r[3] == "999/999"][0][1::5] == ["Incoming", ""]  # 価格が無ければ空欄


def test_usd_price():
    assert sl.usd_price(15000, 150, 0.10) == 110          # ちょうど割り切れるときは切り上げない
    assert sl.usd_price(15001, 150, 0.10) == 111
    assert sl.usd_price(15000, 150, 0, 5) == 100
    assert sl.usd_price(15100, 150, 0, 5) == 105


def test_csv_input_and_status_column(tmp_path, best):
    p = tmp_path / "zaiko.csv"
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["在庫番号", "状態", "カード名", "型番", "グレード"])
        w.writerow(["1", "入荷予定", "サンプルカード甲 SAR", "２０１/１６５", "PSA 10"])
        w.writerow(["2", "売却済", "サンプルカード甲 SAR", "201/165", "PSA10"])
    res = sl.build(sl.read_stock(p), best, 150, 0.1)
    assert [r[:2] + r[6:7] for r in res["internal"][1]] == [["1", "入荷予定", 55000]]
    (tmp_path / "bad.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        sl.read_stock(tmp_path / "bad.csv")


def run(tmp_path, *extra):
    db = tmp_path / "t.db"
    DB(db).save_prices(PRICES, "2030-01-01")
    return main(["--db", str(db), "stock-lists", *extra])


def test_cli_writes_three_lists(tmp_path, capsys):
    out = tmp_path / "out"
    assert run(tmp_path, "--stock", str(make_xlsx(tmp_path / "zaiko.xlsx")), "--out", str(out), "--usd-jpy", "150", "--markup", "0.1") == 0
    names = sorted(p.name for p in out.iterdir())
    assert len(names) == 5 and sum(n.endswith(".xlsx") for n in names) == 3 and sum(n.endswith(".csv") for n in names) == 2
    assert "未照合 2" in capsys.readouterr().out
    internal = load_workbook(next(out.glob("在庫リスト_社内用_*.xlsx"))).active
    assert [c.value for c in internal[1]] == sl.INTERNAL_COLS
    assert internal.cell(2, 7).value == 55000 and internal.cell(6, 7).value is None
    for f in list(out.glob("在庫リスト_公開用_*")):          # 公開用のどこにも価格・店・認定番号が無い
        text = f.read_text(encoding="utf-8-sig") if f.suffix == ".csv" else \
            "\n".join(str(c.value) for row in load_workbook(f).active.iter_rows() for c in row)
        for word in ("55000", "20000", "31000", "ショップ", "00000001"):
            assert word not in text
    with open(next(out.glob("StockList_USD_*.csv")), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["Price (USD)"] == "404" and "" in {r["Price (USD)"] for r in rows}


def test_cli_refuses_repo_and_uses_db_stock(tmp_path, capsys):
    assert run(tmp_path, "--out", str(ROOT / "output" / "lists")) == 1
    assert "リポジトリの外" in capsys.readouterr().out
    assert not (ROOT / "output" / "lists").exists()
    assert run(tmp_path, "--out", str(tmp_path / "o")) == 1          # 在庫が 1 行も無い
    db = DB(tmp_path / "t.db")
    db.add_stock("201/165", "サンプルカード甲 SAR", 10000, "2030-01-01")
    assert run(tmp_path, "--out", str(tmp_path / "o")) == 0
    with open(next((tmp_path / "o").glob("StockList_USD_*.csv")), encoding="utf-8-sig", newline="") as f:
        assert next(csv.DictReader(f))["Grade"] == "Raw"


def test_shipped_config_has_stock_export():
    cfg = yaml.safe_load((ROOT / "config" / "pokeca.yaml").read_text(encoding="utf-8"))
    assert 0 <= cfg["stock_export"]["markup_rate"] < 1 and cfg["stock_export"]["round_usd"] > 0
