"""在庫管理の Excel のひな形(pokeca/zaiko_excel/build.py)。データはすべて作り物。"""
import datetime
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / "pokeca" / "zaiko_excel" / "build.py"
SHEET = "未開封・漫画"
CSV = """区分,品名,数量,仕入れ単価,備考
ボックス,てすとの箱A,3,1000,作り物
パック,てすとのパックB,10,200,
パック,てすとのパックC,,300,数量が空
漫画,てすとの漫画D 1巻,2,,単価が空
セット,"てすとのセットE, 特別版","1,000",50,
,てすとの区分なしF,1,400,
漫画,,5,999,品名が空の行は入らない
"""


def build(out, *extra):
    return subprocess.run([sys.executable, str(BUILD), str(out), "担当A,担当B", "", "2027", *extra],
                          capture_output=True, text=True)


def make(tmp_path, csv_text=None, encoding="utf-8"):
    out = tmp_path / "zaiko.xlsx"
    extra = []
    if csv_text is not None:
        src = tmp_path / "unopened.csv"
        src.write_bytes(csv_text.encode(encoding))
        extra = ["--unopened-csv", str(src)]
    r = build(out, *extra)
    assert r.returncode == 0, r.stderr
    return out


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    return make(tmp_path_factory.mktemp("plain"))


@pytest.fixture(scope="module")
def filled(tmp_path_factory):
    return make(tmp_path_factory.mktemp("filled"), CSV)


def test_sheets_and_headers(plain):
    wb = load_workbook(plain)
    assert wb.sheetnames == ["使い方", "在庫台帳", SHEET, "PSA提出", "月次", "在庫まとめ", "棚卸", "設定"]
    assert wb.active.title == "在庫台帳"
    ws = wb[SHEET]
    assert [c.value for c in ws[2]] == ["区分", "品名", "数量", "仕入れ単価", "仕入れ額", "仕入れ日", "仕入れ先", "保管場所",
                                        "状態", "売却日", "販売経路", "売却額", "備考"]
    assert ws["E3"].value == '=IF(OR(C3="",D3=""),"",C3*D3)'
    assert ws["I3"].value == '=IF(B3="","",IF(L3<>"","売却済","在庫"))'
    assert ws["E502"].value == '=IF(OR(C502="",D502=""),"",C502*D502)' and ws["E503"].value is None
    assert ws.freeze_panes == "C3"
    assert ws["B3"].value is None  # CSV なしなら空のひな形
    lists = {str(d.sqref): d.formula1 for d in ws.data_validations.dataValidation if d.type == "list"}
    assert lists == {"A3:A502": "=設定!$M$6:$M$45", "K3:K502": "=設定!$K$6:$K$45"}
    st = wb["設定"]
    assert [st.cell(r, 13).value for r in range(5, 11)] == ["区分(未開封・漫画)", "ボックス", "パック", "セット", "漫画", "その他"]


def test_existing_sheets_unchanged(plain):
    wb = load_workbook(plain)
    ws = wb["在庫台帳"]
    assert ws["A3"].value == "2027-0001" and ws["E2"].value == "カード名"
    assert ws["U3"].value == '=IF(R3="","",R3-N(S3)-N(T3)-N(H3)-N(I3)-N(M3)-N(K3))'
    ss = wb["在庫まとめ"]
    assert ss["A9"].value == "未売却の合計(期末在庫)" and ss["B9"].value == "=SUM(B5:B8)"
    assert ss["B5"].value == "=COUNTIF(在庫台帳!$B$3:$B$3002,A5)"
    assert ss["A14"].value == '=IF(設定!$A$6="","",設定!$A$6)'


def test_summary_formulas(plain):
    ss = load_workbook(plain)["在庫まとめ"]
    assert [ss.cell(24, i).value for i in range(1, 5)] == ["区分", "品目数", "数量", "仕入れ額"]
    u = lambda c: f"'未開封・漫画'!${c}$3:${c}$502"
    assert ss["A25"].value == '=IF(設定!$M$6="","",設定!$M$6)'
    assert ss["B25"].value == f'=IF(A25="","",COUNTIFS({u("A")},A25,{u("I")},"在庫"))'
    assert ss["C25"].value == f'=IF(A25="","",SUMIFS({u("C")},{u("A")},A25,{u("I")},"在庫"))'
    assert ss["D25"].value == f'=IF(A25="","",SUMIFS({u("E")},{u("A")},A25,{u("I")},"在庫"))'
    assert ss["B35"].value == f'=COUNTIF({u("I")},"在庫")'
    assert ss["C35"].value == f'=SUMIFS({u("C")},{u("I")},"在庫")'
    assert ss["D35"].value == f'=SUMIFS({u("E")},{u("I")},"在庫")'


def test_csv_import(filled):
    ws = load_workbook(filled)[SHEET]
    rows = [[ws.cell(r, i).value for i in (1, 2, 3, 4, 13)] for r in range(3, 10)]
    assert rows == [["ボックス", "てすとの箱A", 3, 1000, "作り物"],
                    ["パック", "てすとのパックB", 10, 200, None],
                    ["パック", "てすとのパックC", None, 300, "数量が空"],
                    ["漫画", "てすとの漫画D 1巻", 2, None, "単価が空"],
                    ["セット", "てすとのセットE, 特別版", 1000, 50, None],
                    [None, "てすとの区分なしF", 1, 400, None],
                    [None, None, None, None, None]]
    assert ws["E5"].value == '=IF(OR(C5="",D5=""),"",C5*D5)'  # 式は残る


def test_csv_shift_jis(tmp_path):
    ws = load_workbook(make(tmp_path, CSV, "cp932"))[SHEET]
    assert ws["B3"].value == "てすとの箱A" and ws["C7"].value == 1000


def test_csv_inside_repo_is_rejected(tmp_path):
    inside = REPO / "tests" / "_no_such_unopened.csv"
    r = build(tmp_path / "x.xlsx", "--unopened-csv", str(inside))
    assert r.returncode != 0 and "リポジトリの外" in r.stderr
    assert not (tmp_path / "x.xlsx").exists()


def test_csv_bad_number_stops(tmp_path):
    src = tmp_path / "bad.csv"
    src.write_text("区分,品名,数量,仕入れ単価,備考\nパック,てすとG,たくさん,100,\n", encoding="utf-8")
    r = build(tmp_path / "x.xlsx", "--unopened-csv", str(src))
    assert r.returncode != 0 and "2 行目" in r.stderr and "数量" in r.stderr


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice が無い環境では再計算できない(式の文字列は別のテストで確かめる)")
def test_summary_values_recalculated(tmp_path, filled):
    src = tmp_path / "zaiko.xlsx"
    wb = load_workbook(filled)
    ws = wb[SHEET]
    ws["L4"] = 2500  # てすとのパックB を売却済みにする
    wb["在庫台帳"]["E3"] = "てすとのカード"; wb["在庫台帳"]["H3"] = 700
    wb.save(src)
    out = tmp_path / "calc"
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{tmp_path}/lo", "--convert-to", "xlsx",
                    "--outdir", str(out), str(src)], check=True, capture_output=True, timeout=180)
    wb = load_workbook(out / "zaiko.xlsx", data_only=True)
    ws, ss = wb[SHEET], wb["在庫まとめ"]
    assert [ws.cell(r, 5).value for r in range(3, 9)] == [3000, 2000, None, None, 50000, 400]
    assert [ws.cell(r, 9).value for r in range(3, 10)] == ["在庫", "売却済", "在庫", "在庫", "在庫", "在庫", None]
    got = {ss.cell(r, 1).value: [ss.cell(r, i).value for i in (2, 3, 4)] for r in range(25, 30)}
    assert got == {"ボックス": [1, 3, 3000], "パック": [1, 0, 0], "セット": [1, 1000, 50000], "漫画": [1, 2, 0], "その他": [0, 0, 0]}
    assert [ss.cell(35, i).value for i in (2, 3, 4)] == [5, 1006, 53400]  # 区分なしの行も合計に入る
    assert ss["B36"].value == 1
    assert [ss.cell(5, i).value for i in (2, 3)] == [1, 700]  # カードの集計は元のまま
    assert ss["B9"].value == 1


# ---------- 過去の鑑定費の列・棚卸・鑑定費の円換算 ----------
LEDGER_HEAD = ["在庫番号", "状態", "仕入日", "仕入れた人", "カード名", "型番", "種別", "購入金額", "仕入送料", "購入場所",
               "過去の鑑定費", "提出ID", "鑑定料(1枚)", "グレード", "認定番号",
               "売却日", "販売経路", "販売金額", "販売手数料", "売却送料", "利益", "メモ"]
D = datetime.datetime


def test_ledger_layout(plain):
    wb = load_workbook(plain)
    ws = wb["在庫台帳"]
    assert [c.value for c in ws[2]] == LEDGER_HEAD
    assert ws["K2"].value == "過去の鑑定費" and ws["L2"].value == "提出ID" and ws["K3"].value is None  # 手入力の列
    assert [ws.cell(1, i).value for i in (3, 11, 16)] == ["① 仕入れ", "② PSA", "③ 売却"]
    assert sorted(str(m) for m in ws.merged_cells.ranges) == ["C1:J1", "K1:O1", "P1:T1"]
    assert ws.auto_filter.ref == "A2:V3002"
    p = "PSA提出!$A$3:$A$202"
    assert ws["B3"].value == ('=IF(E3="","",IF(R3<>"","売却済",IF(N3<>"","鑑定済",IF(L3<>"",IF(IFERROR(INDEX(PSA提出!$L$3:$L$202,'
                              f'MATCH(L3,{p},0))&"","")="","鑑定中","返却済"),"在庫"))))')
    assert ws["M3"].value == f'=IF(L3="","",IFERROR(INDEX(PSA提出!$K$3:$K$202,MATCH(L3,{p},0)),""))'
    # 利益 = 販売金額 − 手数料 − 売却送料 − 購入金額 − 仕入送料 − 鑑定料(1枚) − 過去の鑑定費
    assert ws["U3002"].value == '=IF(R3002="","",R3002-N(S3002)-N(T3002)-N(H3002)-N(I3002)-N(M3002)-N(K3002))'
    lists = {str(d.sqref): d.formula1 for d in ws.data_validations.dataValidation if d.type == "list"}
    assert lists == {"D3:D3002": "=設定!$A$6:$A$45", "G3:G3002": "=設定!$C$6:$C$45", "L3:L3002": f"={p}",
                     "N3:N3002": "=設定!$I$6:$I$45", "Q3:Q3002": "=設定!$K$6:$K$45"}
    assert sorted(str(d.sqref) for d in ws.data_validations.dataValidation if d.type == "date") == ["C3:C3002", "P3:P3002"]
    cf = {str(k.sqref) for k in ws.conditional_formatting}
    assert cf == {"B3:B3002", "C3:V3002", "U3:U3002"}
    ps = wb["PSA提出"]
    assert ps["J3"].value == '=IF(A3="","",COUNTIF(在庫台帳!$L$3:$L$3002,A3))'
    assert ps["N3"].value == '=IF(A3="","",COUNTIFS(在庫台帳!$L$3:$L$3002,A3,在庫台帳!$N$3:$N$3002,"PSA10"))'
    ms = wb["月次"]
    t = lambda c: f"在庫台帳!${c}$3:${c}$3002"
    a, b = '">="&DATE(設定!$B$2,1,1)', '"<"&DATE(設定!$B$2,2,1)'
    assert ms["M5"].value == f'=SUMIFS({t("R")},{t("P")},{a},{t("P")},{b})'
    assert ms["P5"].value == f'=SUMIFS({t("U")},{t("P")},{a},{t("P")},{b})'
    assert ms["Q5"].value == f'=COUNTIFS({t("P")},{a},{t("P")},{b},{t("R")},"<>")'


def test_channel_list_can_hold_26_or_more(tmp_path):
    out = tmp_path / "z.xlsx"
    names = [f"てすと経路{i:02d}" for i in range(1, 31)]
    r = subprocess.run([sys.executable, str(BUILD), str(out), "担当A", ",".join(names), "2027"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    st = load_workbook(out)["設定"]
    assert [st.cell(6 + i, 11).value for i in range(30)] == names   # 30 件とも入り、プルダウンの範囲(45 行目まで)に収まる


def test_stocktake_sheet_formulas(plain):
    wb = load_workbook(plain)
    tn = wb["棚卸"]
    assert tn["A3"].value == "基準日" and tn["B3"].value == D(2027, 12, 31)   # 既定は「年」の 12/31
    assert tn["A4"].value == "ドル→円のレート"
    import yaml
    assert tn["B4"].value == yaml.safe_load((REPO / "config" / "pokeca.yaml").read_text(encoding="utf-8"))["usd_jpy"]
    assert [tn.cell(8, i).value for i in range(1, 6)] == ["区分", "点数", "仕入れ値", "鑑定費(円)", "棚卸額"]
    assert [tn.cell(r, 1).value for r in range(9, 14)] == ["カード(手元)", "カード(提出中)", "カードの合計",
                                                         "未開封品など(「未開封・漫画」の数量と仕入れ額)", "総合計"]
    assert [tn.cell(16, i).value for i in range(1, 11)] == ["在庫番号", "区分", "カード名", "型番", "グレード", "提出ID", "仕入れ値",
                                                          "払った鑑定費(入力値)", "鑑定費(円)", "棚卸額"]
    assert tn["B17"].value == '=IF(OR(在庫台帳!E3="",AND(ISNUMBER(在庫台帳!P3),在庫台帳!P3<=$B$3)),"",IF(在庫台帳!B3="鑑定中","提出中","手元"))'
    # 鑑定中(提出中)は、今回の鑑定料(1枚)を足さない。1,000 未満はドルとみなしてレートを掛ける
    assert tn["I17"].value == ('=IF(B17="","",ROUND(IF(N(在庫台帳!K3)<1000,N(在庫台帳!K3)*$B$4,N(在庫台帳!K3))'
                               '+IF(B17="提出中",0,IF(N(在庫台帳!M3)<1000,N(在庫台帳!M3)*$B$4,N(在庫台帳!M3))),0))')
    assert tn["J17"].value == '=IF(B17="","",G17+I17)'
    assert tn["J3016"].value == '=IF(B3016="","",G3016+I3016)' and tn["J3017"].value is None  # 在庫台帳の最後の行まで
    assert tn["G3016"].value == '=IF(B3016="","",N(在庫台帳!H3002))'
    ss = wb["在庫まとめ"]
    t = lambda c: f"在庫台帳!${c}$3:${c}$3002"
    c = f"{t('B')},A5"
    assert ss["D5"].value == (f'=ROUND((SUMIFS({t("K")},{c},{t("K")},"<1000")+SUMIFS({t("M")},{c},{t("M")},"<1000"))*棚卸!$B$4'
                              f'+SUMIFS({t("K")},{c},{t("K")},">=1000")+SUMIFS({t("M")},{c},{t("M")},">=1000"),0)')
    text = " ".join(str(c.value) for c in wb["使い方"]["A"] if c.value)
    assert "過去の鑑定費" in text and "棚卸" in text


def test_stocktake_options(tmp_path):
    out = tmp_path / "z.xlsx"
    assert build(out, "--stocktake-date", "2026-12-31", "--usd-jpy", "160").returncode == 0
    tn = load_workbook(out)["棚卸"]
    assert tn["B3"].value == D(2026, 12, 31) and tn["B4"].value == 160
    for bad in (["--stocktake-date", "年末"], ["--usd-jpy", "たかい"], ["--usd-jpy", "0"], ["--usd-jpy"]):
        r = build(tmp_path / "bad.xlsx", *bad)
        assert r.returncode != 0 and r.stderr.strip() and not (tmp_path / "bad.xlsx").exists()


def fill_ledger(wb):
    """作り物の 6 枚。提出A は返却済(3 枚で 6,000 → 1 枚 2,000)、提出B は鑑定中(1 枚で 5,000)。"""
    ps = wb["PSA提出"]
    ps["A3"] = "提出A"; ps["B3"] = D(2027, 2, 1); ps["F3"] = 6000; ps["L3"] = D(2027, 3, 1)
    ps["A4"] = "提出B"; ps["B4"] = D(2027, 11, 1); ps["F4"] = 5000
    ws = wb["在庫台帳"]
    h = {c.value: c.column for c in ws[2]}
    rows = [dict(カード名="てすとA", 型番="001/100", 購入金額=1000),                                              # 在庫
            dict(カード名="てすとB", 購入金額=2000, 過去の鑑定費=20, 提出ID="提出A"),                              # 返却済。過去の鑑定費はドル
            dict(カード名="てすとC", 購入金額=3000, 過去の鑑定費=1500, 提出ID="提出B"),                            # 鑑定中。過去の鑑定費は円
            dict(カード名="てすとD", 購入金額=4000, 過去の鑑定費=10, 提出ID="提出A", グレード="PSA10", 認定番号="00000001",
                 売却日=D(2027, 6, 1), 販売金額=20000, 販売手数料=2000, 売却送料=500),                            # 基準日より前に売却
            dict(カード名="てすとE", 購入金額=5000, 売却日=D(2028, 1, 10), 販売金額=9000),                        # 基準日より後に売却
            dict(カード名="てすとF", 購入金額=600, 提出ID="提出A", グレード="PSA9", **{"鑑定料(1枚)": 25})]         # 鑑定料をドルで上書き
    for k, row in enumerate(rows):
        for name, v in row.items():
            ws.cell(3 + k, h[name], v)
    return wb


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice が無い環境では再計算できない(式の文字列は別のテストで確かめる)")
def test_stocktake_values_recalculated(tmp_path, filled):
    a, b = tmp_path / "a.xlsx", tmp_path / "b.xlsx"
    for path, base, rate in ((a, None, 150), (b, D(2027, 5, 31), 160)):
        wb = fill_ledger(load_workbook(filled))
        us = wb[SHEET]
        us["L4"] = 2500; us["J4"] = D(2027, 5, 1)    # てすとのパックB は 5/1 に売却
        us["L3"] = 9999; us["J3"] = D(2028, 2, 1)    # てすとの箱A は基準日より後に売却 → 棚卸には入る
        wb["棚卸"]["B4"] = rate
        if base: wb["棚卸"]["B3"] = base
        wb.save(path)
    out = tmp_path / "calc"
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{tmp_path}/lo", "--convert-to", "xlsx",
                    "--outdir", str(out), str(a), str(b)], check=True, capture_output=True, timeout=300)
    wb = load_workbook(out / "a.xlsx", data_only=True)
    ws, tn, ss, ps, ms = wb["在庫台帳"], wb["棚卸"], wb["在庫まとめ"], wb["PSA提出"], wb["月次"]
    assert [ws.cell(r, 2).value for r in range(3, 10)] == ["在庫", "返却済", "鑑定中", "売却済", "売却済", "鑑定済", None]
    assert [ws.cell(r, 13).value for r in range(3, 9)] == [None, 2000, 5000, 2000, None, 25]
    assert ws["U6"].value == 20000 - 2000 - 500 - 4000 - 2000 - 10      # 利益に過去の鑑定費(10)が入る
    assert ws["U7"].value == 4000
    assert [ps.cell(3, i).value for i in (10, 11, 13, 14)] == [3, 2000, "返却済", 1]
    assert [ms.cell(10, i).value for i in range(13, 18)] == [20000, 2000, 500, 11490, 1]   # 6月の売上・手数料・送料・利益・枚数
    detail = [[tn.cell(r, i).value for i in range(1, 11)] for r in range(17, 24)]
    assert detail == [["2027-0001", "手元", "てすとA", "001/100", None, None, 1000, 0, 0, 1000],
                      ["2027-0002", "手元", "てすとB", None, None, "提出A", 2000, 2020, 20 * 150 + 2000, 7000],
                      ["2027-0003", "提出中", "てすとC", None, None, "提出B", 3000, 1500, 1500, 4500],   # 鑑定料 5,000 は未払いなので足さない
                      [None] * 10,                                                                   # 基準日より前に売れた行は外れる
                      ["2027-0005", "手元", "てすとE", None, None, None, 5000, 0, 0, 5000],
                      ["2027-0006", "手元", "てすとF", None, "PSA9", "提出A", 600, 25, 25 * 150, 4350],
                      [None] * 10]
    table = [[tn.cell(r, i).value for i in range(2, 6)] for r in range(9, 14)]
    assert table == [[4, 8600, 8750, 17350], [1, 3000, 1500, 4500], [5, 11600, 10250, 21850],
                     [1006, 53400, 0, 53400], [1011, 65000, 10250, 75250]]
    # 在庫まとめ: 鑑定料は円換算(過去の鑑定費も足す)。こちらは原価なので、鑑定中の鑑定料も入る
    got = {ss.cell(r, 1).value: [ss.cell(r, i).value for i in range(2, 6)] for r in range(5, 9)}
    assert got == {"在庫": [1, 1000, 0, 1000], "鑑定中": [1, 3000, 6500, 9500], "返却済": [1, 2000, 5000, 7000], "鑑定済": [1, 600, 3750, 4350]}
    assert [ss.cell(9, i).value for i in range(2, 6)] == [4, 6600, 15250, 21850]

    # 基準日を 5/31、レートを 160 に書き換えた版: 6/1 に売れた てすとD が入り、5/1 に売れたパックは外れたまま
    tn = load_workbook(out / "b.xlsx", data_only=True)["棚卸"]
    assert [tn.cell(20, i).value for i in range(1, 11)] == ["2027-0004", "手元", "てすとD", None, "PSA10", "提出A", 4000, 2010, 10 * 160 + 2000, 7600]
    assert [tn.cell(18, i).value for i in (8, 9, 10)] == [2020, 20 * 160 + 2000, 7200]
    assert [tn.cell(22, i).value for i in (8, 9, 10)] == [25, 4000, 4600]
    assert [[tn.cell(r, i).value for i in range(2, 6)] for r in (9, 10, 12, 13)] == [
        [5, 12600, 12800, 25400], [1, 3000, 1500, 4500], [1006, 53400, 0, 53400], [1012, 69000, 14300, 83300]]


def test_readers_find_columns_by_header(tmp_path, plain):
    """在庫台帳を読む側(stock-lists)は、見出しの名前で列を探す。「過去の鑑定費」の列が無い古い形も同じに読める。"""
    from openpyxl import Workbook
    from pokeca import stock_lists as sl
    new = tmp_path / "new.xlsx"
    wb = fill_ledger(load_workbook(plain)); wb.save(new)
    old = tmp_path / "old.xlsx"
    ob = Workbook(); os_ = ob.active; os_.title = "在庫台帳"
    keep = [i for i, name in enumerate(LEDGER_HEAD, 1) if name != "過去の鑑定費"]
    for r in range(1, 12):
        os_.append([wb["在庫台帳"].cell(r, i).value for i in keep])
    assert os_["K2"].value == "提出ID" and os_["T2"].value == "利益"   # 古い形の並び
    op = ob.create_sheet("PSA提出")
    for r in range(1, 6):
        op.append([wb["PSA提出"].cell(r, i).value for i in range(1, 17)])
    ob.save(old)
    want = [("2027-0001", "在庫", "てすとA", "001/100", "", ""), ("2027-0002", "返却済", "てすとB", "", "", ""),
            ("2027-0003", "鑑定中", "てすとC", "", "", ""), ("2027-0004", "売却済", "てすとD", "", "PSA10", "00000001"),
            ("2027-0005", "売却済", "てすとE", "", "", ""), ("2027-0006", "鑑定済", "てすとF", "", "PSA9", "")]
    for path in (new, old):
        got = [(i["id"], i["status"], i["name"], i["number"], i["grade"], i["cert"]) for i in sl.read_stock(path)]
        assert got == want, path.name
