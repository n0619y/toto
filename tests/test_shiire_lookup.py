"""帳簿から仕入れ単価を拾う（shiire-lookup）。帳簿も品目もすべて作り物。"""
import csv
from pathlib import Path

import pytest
from openpyxl import load_workbook

from pokeca import shiire_lookup as sh
from pokeca.__main__ import main

ROOT = Path(__file__).resolve().parents[1]


def row(n, name, amount, day="2030-01-01", place="ショップA", memo="", qty=1):
    return {"row": n, "name": name, "amount": amount, "date_text": day, "date": sh.parse_date(day),
            "place": place, "memo": memo, "qty": qty}


def find(ledger, name, qty=1, **kw):
    return sh.lookup(ledger, [{"name": name, "qty": qty}], **kw)["rows"]


# --- 表記ゆれ ---------------------------------------------------------------

@pytest.mark.parametrize("a, b", [
    ("サンプル甲Ｌｖ３２", "サンプル甲Lv32"),              # 全角/半角
    ("サンプル甲 LV.32", "サンプル甲Lv32"),               # 空白、大文字小文字、ピリオド
    ("サンプル甲　Lv.32", "サンプル甲lv32"),
    ("サンプル甲・サンプル乙", "サンプル甲サンプル乙"),     # 中黒
    ("サンプル甲＆サンプル乙", "サンプル甲&サンプル乙"),    # ＆
    ("★サンプル甲", "サンプル甲"),                        # 先頭の記号
    ("サンプル甲（プロモ）", "サンプル甲(プロモ)"),         # 括弧
    ("わるいサンプル", "ワルイサンプル"),                  # ひらがな/カタカナ
    ("サンプルルフィー", "サンプルルフィ"),                # 末尾の長音
    ("サンプルルフィー&サンプル乙", "サンプルルフィ&サンプル乙"),
    ("サンプルカー Lv30", "サンプルカーLv30"),
    ("ｻﾝﾌﾟﾙ", "サンプル"),                               # 半角カナ
    ("SAMPLE's card", "sample’s CARD"),                  # アポストロフィ
    ("サンプル乙 ボックス", "サンプル乙BOX"),
    ("サンプル乙 1パック", "サンプル乙パック"),
])
def test_normalize_absorbs_variants(a, b):
    assert sh.normalize(a) == sh.normalize(b)


@pytest.mark.parametrize("a, b", [
    ("メガトーキョーのサンプル", "メガトウキョーのサンプル"),   # 語の途中の長音は別物のまま
    ("サンプル甲Lv1", "サンプル甲Lv10"),
    ("サンプル甲", "サンプル乙"),
    ("スーパーサンプル", "スパサンプル"),
])
def test_normalize_keeps_different_names_apart(a, b):
    assert sh.normalize(a) != sh.normalize(b)


def test_lookup_matches_through_variants():
    ledger = [row(2, "★サンプル甲 ＬＶ．３２", 1000), row(3, "さんぷる乙＆サンプル丙・ルフィー", 2000)]
    r = find(ledger, "サンプル甲Lv32")[0]
    assert (r["仕入れ単価"], r["確からしさ"], r["帳簿の出どころ"]) == (1000, "一致", "2 行目: ★サンプル甲 ＬＶ．３２")
    r = find(ledger, "サンプル乙&サンプル丙 ルフィ")[0]
    assert (r["仕入れ単価"], r["確からしさ"]) == (2000, "一致")


# --- 箱とパックの区別 --------------------------------------------------------

@pytest.mark.parametrize("name, kind", [
    ("拡張パック サンプル乙 BOX", "箱"), ("サンプル乙 ボックス", "箱"), ("サンプル乙 1箱", "箱"), ("サンプル乙 ＢＯＸ", "箱"),
    ("拡張パック サンプル乙", "パック"), ("サンプル乙 1パック", "パック"),
    ("スターターデッキ サンプル", "デッキ"), ("サンプル スペシャルセット", "セット"), ("サンプル乙 1カートン", "カートン"),
    ("サンプル甲Lv32", "単品"), ("サンプル reset", "単品"),
])
def test_kind_of(name, kind):
    assert sh.kind_of(name) == kind


def test_box_and_pack_do_not_cross():
    ledger = [row(2, "サンプル乙 BOX", 6000), row(3, "サンプル乙 パック", 200), row(4, "サンプル乙", 50)]
    assert find(ledger, "サンプル乙 ボックス")[0]["仕入れ単価"] == 6000
    assert find(ledger, "サンプル乙 1パック")[0]["仕入れ単価"] == 200
    assert find(ledger, "サンプル乙")[0]["仕入れ単価"] == 50
    for q in ("サンプル乙 ボックス", "サンプル乙 パック", "サンプル乙"):
        assert find(ledger, q)[0]["候補の数"] == 1


def test_other_kind_only_is_unknown_with_hint():
    r = find([row(2, "サンプル乙 パック", 200)], "サンプル乙 ボックス")[0]
    assert r["仕入れ単価"] is None and r["確からしさ"] == "不明" and r["候補の数"] == 0
    assert "種別の違う行はあり: パック" in r["メモ"]


# --- 売却済みの除外、提出済みの印 ---------------------------------------------

def test_sold_rows_are_excluded_and_submitted_rows_are_kept():
    ledger = [row(2, "サンプル甲", 9000, memo="売却"), row(3, "サンプル甲", 8000, memo="12/1 売"),
              row(4, "サンプル甲", 7000, memo="販売済"), row(5, "サンプル甲", 1200, memo="アメリカ"),
              row(6, "サンプル甲", 1000, memo="レギュラー提出")]
    res = sh.lookup(ledger, [{"name": "サンプル甲", "qty": 1}])
    r = res["rows"][0]
    assert r["仕入れ単価"] == 1200 and r["候補の数"] == 2
    assert "提出済みのメモあり" in r["メモ"]
    assert res["counts"]["sold"] == 3


def test_all_sold_is_unknown():
    r = find([row(2, "サンプル甲", 9000, memo="売却")], "サンプル甲")[0]
    assert (r["仕入れ単価"], r["確からしさ"], r["メモ"]) == (None, "不明", "帳簿に見つからない")


def test_words_are_configurable():
    ledger = [row(2, "サンプル甲", 9000, memo="発送済"), row(3, "サンプル甲", 500, memo="売却")]
    assert find(ledger, "サンプル甲", sold_words=["発送済"])[0]["仕入れ単価"] == 500
    r = find(ledger, "サンプル甲", sold_words=["売却"], submitted_words=["発送済"])[0]
    assert r["仕入れ単価"] == 9000 and "提出済みのメモあり（発送済）" in r["メモ"]


# --- high と newest ---------------------------------------------------------

LEDGER = [row(2, "サンプル甲", 1000, "2030-01-05"), row(3, "サンプル甲", 1500, "2030-02-10"),
          row(4, "サンプル甲", 1200, "2030-03-01")]


def test_pick_high_uses_the_highest_for_every_copy():
    rows = find(LEDGER, "サンプル甲", qty=2)
    assert [r["仕入れ単価"] for r in rows] == [1500, 1500]
    assert [r["枚目"] for r in rows] == [1, 2]
    assert all(r["候補の数"] == 3 and "高いほうを採用" in r["メモ"] for r in rows)
    assert rows[0]["仕入日"] == "2030-02-10" and rows[0]["購入場所"] == "ショップA"


def test_pick_newest_assigns_one_row_per_copy():
    rows = find(LEDGER, "サンプル甲", qty=3, pick="newest")
    assert [r["仕入れ単価"] for r in rows] == [1200, 1500, 1000]
    assert [r["仕入日"] for r in rows] == ["2030-03-01", "2030-02-10", "2030-01-05"]
    assert not any("要確認" in r["メモ"] for r in rows)


def test_pick_newest_shortage_is_blank_and_flagged():
    rows = find(LEDGER, "サンプル甲", qty=5, pick="newest")
    assert [r["仕入れ単価"] for r in rows] == [1200, 1500, 1000, None, None]
    assert [r["確からしさ"] for r in rows] == ["一致"] * 3 + ["不明"] * 2
    assert all("要確認: 候補が足りない（5 枚のうち当てられたのは 3 枚）" in r["メモ"] for r in rows[3:])
    assert not any("要確認" in r["メモ"] for r in rows[:3])


def test_pick_newest_does_not_reuse_a_row_across_lines():
    """同じ品名が一覧に 2 行あるとき、同じ仕入れ行を 2 回使わない。"""
    res = sh.lookup(LEDGER[:2], [{"name": "サンプル甲", "qty": 1}] * 3, pick="newest")
    assert [r["仕入れ単価"] for r in res["rows"]] == [1500, 1000, None]
    assert res["counts"]["check"] == 1


def test_pick_newest_uses_row_quantity_and_undated_rows_last():
    ledger = [row(2, "サンプル甲", 300, "", qty=2), row(3, "サンプル甲", 500, "2030-01-01")]
    rows = find(ledger, "サンプル甲", qty=3, pick="newest")
    assert [r["仕入れ単価"] for r in rows] == [500, 300, 300]
    assert "仕入日が読めない行あり" in rows[0]["メモ"]


def test_bad_pick_is_rejected():
    with pytest.raises(ValueError):
        sh.lookup(LEDGER, [{"name": "サンプル甲", "qty": 1}], pick="low")


# --- あいまい一致の誤爆なし ---------------------------------------------------

def test_short_name_is_never_exact_for_a_longer_card():
    ledger = [row(2, "サンプル市のぴかサンプル", 800), row(3, "サンプル団のぴかサンプル", 700)]
    r = find(ledger, "ぴかサンプル")[0]
    assert r["確からしさ"] == "おそらく" and r["候補の数"] == 2
    assert "要確認: 品名の違う候補が 2 通り" in r["メモ"]


def test_exact_match_wins_over_containing_rows():
    ledger = [row(2, "サンプル市のぴかサンプル", 9999), row(3, "ぴかサンプル", 100)]
    r = find(ledger, "ぴかサンプル")[0]
    assert (r["仕入れ単価"], r["確からしさ"], r["候補の数"]) == (100, "一致", 1)


def test_unrelated_and_near_names_do_not_match():
    ledger = [row(2, "サンプル甲Lv10", 100), row(3, "メガトーキョーのサンプル", 200), row(4, "サンプル乙", 300)]
    for q in ("サンプル甲Lv1", "メガトウキョーのサンプル", "サンプル丙", "ル"):
        r = find(ledger, q)[0]
        assert r["仕入れ単価"] is None and r["確からしさ"] == "不明", q


def test_rows_without_amount_are_not_candidates():
    res = sh.lookup([row(2, "サンプル甲", None)], [{"name": "サンプル甲", "qty": 1}])
    assert res["rows"][0]["確からしさ"] == "不明" and res["counts"]["no_amount"] == 1


# --- 読み込みと書き出し -------------------------------------------------------

def write_csv(path, head, rows, encoding="utf-8-sig"):
    with open(path, "w", encoding=encoding, newline="") as f:
        csv.writer(f).writerows([head] + rows)


def test_read_ledger_with_custom_columns_and_amount_forms(tmp_path):
    p = tmp_path / "帳簿.csv"
    write_csv(p, ["日付", "品名", "金額", "店", "メモ", "数"], [
        ["2030/1/5", "サンプル甲", "￥2,980", "ショップA", "", ""],
        ["2030年2月3日", "サンプル乙", "３０００円", "ショップB", "売却", "2"],
        ["", "", "100", "", "", ""],
    ], encoding="cp932")
    cols = {"date": "日付", "name": "品名", "amount": "金額", "place": "店", "zaiko": "メモ", "qty": "数"}
    a, b = sh.read_ledger(p, cols)
    assert (a["row"], a["amount"], a["date"].isoformat(), a["qty"]) == (2, 2980, "2030-01-05", 1)
    assert (b["amount"], b["date"].isoformat(), b["memo"], b["qty"]) == (3000, "2030-02-03", "売却", 2)
    assert sh.read_ledger(p, cols, amount_is_total=True)[1]["amount"] == 1500
    with pytest.raises(ValueError, match="列「name」がありません"):
        sh.read_ledger(p)


def test_read_items_text_and_csv(tmp_path):
    t = tmp_path / "品目.txt"
    t.write_bytes("サンプル丁 ×4\n".encode("cp932"))
    assert sh.read_items(t) == [{"name": "サンプル丁", "qty": 4}]
    t.write_text("# メモ\nサンプル甲×2\nサンプル乙 x 3\nサンプル丙\t2980\n\nサンプルex\n", encoding="utf-8")
    assert sh.read_items(t) == [{"name": "サンプル甲", "qty": 2}, {"name": "サンプル乙", "qty": 3},
                                {"name": "サンプル丙", "qty": 1}, {"name": "サンプルex", "qty": 1}]
    c = tmp_path / "品目.csv"
    write_csv(c, ["品名", "枚数"], [["サンプル甲", "2"], ["サンプル乙", ""]])
    assert sh.read_items(c) == [{"name": "サンプル甲", "qty": 2}, {"name": "サンプル乙", "qty": 1}]


def test_cli_writes_excel_from_sample(tmp_path, capsys):
    args = ["shiire-lookup", "--ledger", str(ROOT / "pokeca/sample/shiire.csv"),
            "--items", str(ROOT / "pokeca/sample/shiire_items.txt"), "--out", str(tmp_path)]
    assert main(args) == 0
    assert "8 行（一致 4、おそらく 3、不明 1、要確認 1）" in capsys.readouterr().out
    rows = list(load_workbook(tmp_path / sh.OUT_NAME).active.iter_rows(values_only=True))
    assert list(rows[0]) == sh.OUT_COLS
    assert [r[2] for r in rows[1:9]] == [1500, 1500, 1500, 6000, 200, 3000, 800, None]
    assert rows[8][5] == "不明"

    assert main(args + ["--pick", "newest"]) == 0
    rows = list(load_workbook(tmp_path / sh.OUT_NAME).active.iter_rows(values_only=True))
    assert [r[2] for r in rows[1:4]] == [1200, 1500, 1000]
    assert "提出済みのメモあり" in rows[1][8]
    assert [p.name for p in tmp_path.iterdir()] == [sh.OUT_NAME]          # ファイルは 1 つ（上書き）


def test_cli_refuses_output_inside_repo_and_bad_input(tmp_path, capsys):
    base = ["shiire-lookup", "--items", str(ROOT / "pokeca/sample/shiire_items.txt")]
    assert main(base + ["--ledger", str(ROOT / "pokeca/sample/shiire.csv"), "--out", str(ROOT / "data")]) == 1
    assert "リポジトリの外" in capsys.readouterr().out
    assert main(base + ["--ledger", str(tmp_path / "無い.csv"), "--out", str(tmp_path)]) == 1
    assert not (ROOT / "data" / sh.OUT_NAME).exists()
