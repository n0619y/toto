"""在庫管理の Excel のひな形(pokeca/zaiko_excel/build.py)。データはすべて作り物。"""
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
    assert wb.sheetnames == ["使い方", "在庫台帳", SHEET, "PSA提出", "月次", "在庫まとめ", "設定"]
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
    assert lists == {"A3:A502": "=設定!$M$6:$M$25", "K3:K502": "=設定!$K$6:$K$25"}
    st = wb["設定"]
    assert [st.cell(r, 13).value for r in range(5, 11)] == ["区分(未開封・漫画)", "ボックス", "パック", "セット", "漫画", "その他"]


def test_existing_sheets_unchanged(plain):
    wb = load_workbook(plain)
    ws = wb["在庫台帳"]
    assert ws["A3"].value == "2027-0001" and ws["E2"].value == "カード名"
    assert ws["T3"].value == '=IF(Q3="","",Q3-N(R3)-N(S3)-N(H3)-N(I3)-N(L3))'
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
