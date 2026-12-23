"""PSA の注文一覧の取り込み: capture.js（ブラウザ側）と psa-import（表に直す側）のテスト。

材料はすべて作り物（実在しない注文番号・cert・カード名）。psacard.com へは通信しない。
"""

import csv
import json
import os
import shutil
import subprocess
import urllib.parse
from pathlib import Path

import pytest

from pokeca.__main__ import main
from pokeca.psa import orders

ROOT = Path(__file__).resolve().parents[1]
PSA = ROOT / "pokeca" / "psa"
JS = ROOT / "tests" / "psa_capture"
URL = "https://www.psacard.com/myaccount/myorders"


def cap(page=None, details=None, **extra):
    page = {"url": URL, "title": "", "text": "", "tables": [], "json": [], "links": [], **(page or {})}
    return {"tool": "psa-capture", "version": 1, "page": page, "details": details or [], "stopped": None, **extra}


def detail(no, **fields):
    return {"url": f"{URL}/{no}", "status": 200, "title": "", "text": "", "tables": [], "json": [], **fields}


def by(rows, col):
    return {r[col]: r for r in rows}


# ---- capture.js ----

def node_env():
    env = dict(os.environ)
    extra = "/opt/node-tools/node_modules"
    if Path(extra).is_dir():
        env["NODE_PATH"] = extra + (os.pathsep + env["NODE_PATH"] if env.get("NODE_PATH") else "")
    return env


def test_bookmarklet_is_built_from_source():
    """配っている 1 行が、capture.js から作り直したものと同じ（作り直し忘れを防ぐ）。"""
    src = (PSA / "capture.js").read_text(encoding="utf-8")
    code = "\n".join(line.strip() for line in src.splitlines() if line.strip() and not line.strip().startswith("//"))
    text = (PSA / "capture_bookmarklet.txt").read_text(encoding="utf-8").strip()
    assert text.startswith("javascript:") and "\n" not in text
    decoded = urllib.parse.unquote(text[len("javascript:"):])
    assert "\n".join(l.strip() for l in decoded.splitlines() if l.strip()) == code
    import html
    assert html.escape(text) in (PSA / "page.html").read_text(encoding="utf-8")


def test_capture_core_in_node():
    """リンクの選び方、40 件の上限、GET だけ、エラーで止まる、トークンらしい項目を落とす。"""
    if not shutil.which("node"):
        pytest.skip("node が無い")
    res = subprocess.run(["node", str(JS / "core_test.js")], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stdout + res.stderr


def test_bookmarklet_in_chromium_then_import(tmp_path, capsys):
    """配っている 1 行を Chromium の中の作り物の PSA で動かし、落ちたファイルを psa-import まで通す。"""
    if not shutil.which("node"):
        pytest.skip("node が無い")
    env = node_env()
    if subprocess.run(["node", "-e", "require('playwright')"], env=env, capture_output=True).returncode != 0:
        pytest.skip("playwright が無い（CI では動かない。手元で確かめる）")
    res = subprocess.run(["node", str(JS / "browser_test.js"), str(tmp_path)], env=env, capture_output=True, text=True, timeout=300)
    assert res.returncode == 0, res.stdout + res.stderr
    files = json.loads(res.stdout.strip().splitlines()[-1])

    out = tmp_path / "out"
    assert main(["psa-import", files["full"], "--out", str(out)]) == 0
    rows = list(csv.DictReader(open(out / "注文一覧.csv", encoding="utf-8-sig")))
    assert len(rows) == 45
    assert sum(r["解析"] == "済" for r in rows) == 40
    assert sum(r["解析"].startswith("未解析") for r in rows) == 5
    cards = list(csv.DictReader(open(out / "カード一覧.csv", encoding="utf-8-sig")))
    assert len(cards) == 120 and all(c["注文番号"] for c in cards)
    total = next(csv.DictReader(open(out / "PSA10率.csv", encoding="utf-8-sig")))
    assert (total["グレードあり"], total["PSA10"], total["PSA10率"]) == ("100", "40", "40.0%")
    assert (out / "PSA取り込み.xlsx").stat().st_size > 0

    stopped = orders.parse(orders.load([files["stopped"]]))
    assert len(stopped["orders"]) == 10                       # 止まっても、一覧の 10 件は落とさない
    assert by(stopped["orders"], "注文番号")["90000003"]["解析"] == "未解析（HTTP 429）"
    assert any("429" in n for n in stopped["notes"])
    page_only = orders.parse(orders.load([files["pageOnly"]]))
    assert [o["解析"] for o in page_only["orders"]] == ["カード未取得"] * 3
    assert page_only["cards"] == []


# ---- psa-import ----

def test_grade_number():
    g = orders.grade_number
    assert [g("GEM MT 10"), g("MINT 9"), g("PSA 10"), g("NM-MT 8"), g("10"), g("9.0"), g("EX-MT 6.5"), g("NM-MT+ 8.5")] == \
        [10, 9, 10, 8, 10, 9, 6.5, 8.5]
    assert [g(""), g("AUTHENTIC"), g("N6"), g("Pending"), g(None)] == [None] * 5


def test_embedded_json_is_preferred_and_cards_follow_their_order():
    data = {"props": {"pageProps": {"orders": [
        {"orderNumber": 90000001, "submissionNumber": "70000001", "status": {"name": "Complete"}, "serviceLevel": "Value",
         "itemCount": 2, "orderDate": "2031-03-02T00:00:00Z",
         "items": [{"certNumber": "99000001", "description": "2099 SAMPLE #001 TESTMON ALPHA", "grade": "GEM MT 10"},
                   {"certNumber": 99000002, "description": "2099 SAMPLE #002 TESTMON BETA", "grade": "MINT 9"}]},
        {"orderNumber": "90000002", "status": "Grading", "orderDate": "2030-12-30", "items": []}]}}}
    # 表と本文には、わざと食い違う値を入れてある。JSON で拾えた項目は上書きされない
    res = orders.parse([cap({"json": [{"id": "__NEXT_DATA__", "data": data}],
                             "tables": [[["Order #", "Status"], ["90000001", "WRONG"]]],
                             "text": "Order # 90000001 99000001 PSA 1"})])
    o = by(res["orders"], "注文番号")
    assert o["90000001"] == {"注文番号": "90000001", "提出番号": "70000001", "状態": "Complete", "サービス": "Value", "枚数": "2",
                             "日付": "2031-03-02T00:00:00Z", "年": "2031", "読めたカード": 2, "解析": "済", "出どころ": "一覧:JSON", "URL": ""}
    assert o["90000002"]["解析"] == "カード未取得" and o["90000002"]["年"] == "2030"
    c = by(res["cards"], "cert番号")
    assert c["99000001"] == {"注文番号": "90000001", "cert番号": "99000001", "カード名": "2099 SAMPLE #001 TESTMON ALPHA",
                             "グレード": "GEM MT 10", "グレード数値": 10, "出どころ": "一覧:JSON"}
    assert c["99000002"]["グレード数値"] == 9
    rates = {(r["区分"], r["注文番号"]): r for r in res["rates"]}
    assert rates[("全体", "")]["PSA10率"] == "50.0%"
    assert rates[("年別 2031", "")]["カード"] == 2
    assert rates[("注文別", "90000001")]["PSA10"] == 1


def test_tables_when_no_json():
    res = orders.parse([cap(
        {"tables": [[["Order #", "Submission #", "Status", "Service Level", "Items", "Order Date"],
                     ["90000011", "70000011", "Complete", "Value Bulk", "2", "01/15/2031"],
                     ["90000012", "70000012", "Arrived", "Regular", "1", "02/01/2031"]]],
         "links": [{"href": f"{URL}/90000011", "text": ""}, {"href": f"{URL}/90000012", "text": ""}]},
        [detail(90000011, tables=[[["Cert #", "Item", "Grade"], ["99000111", "2099 SAMPLE #011 TESTMON", "GEM MT 10"],
                                   ["99000112", "2099 SAMPLE #012 TESTMON", "NM-MT 8"]]]),
         detail(90000012, tables=[[["Label", "Value"], ["Foo", "Bar"]]], text="Nothing useful here")])])
    o = by(res["orders"], "注文番号")
    assert (o["90000011"]["状態"], o["90000011"]["サービス"], o["90000011"]["枚数"], o["90000011"]["年"]) == ("Complete", "Value Bulk", "2", "2031")
    assert o["90000011"]["解析"] == "済" and o["90000011"]["読めたカード"] == 2
    assert o["90000012"]["解析"] == "未解析（詳細ページからカードを拾えない）"       # 落とさずに残す
    assert [c["注文番号"] for c in res["cards"]] == ["90000011", "90000011"]
    # 表でカードが拾えた詳細では、本文の 8〜9 桁の数字をカードにしない
    again = orders.parse([cap(None, [detail(90000013, text="Ref 98765432 GEM MT 10",
                                            tables=[[["Cert #", "Grade"], ["99000131", "MINT 9"]]])])])
    assert [c["cert番号"] for c in again["cards"]] == ["99000131"]
    assert res["cards"][0]["出どころ"] == "詳細:表"


def test_text_regex_as_last_resort():
    text = """Order # 90000021
Submission # 70000021
Status: Complete
Service Level: Value
Items: 4
Order Date: Jan 5, 2031
2099 SAMPLE #021 TESTMON DELTA
Cert # 99000211 GEM MT 10
99000212 2099 SAMPLE #022 TESTMON EPSILON MINT 9
2099 SAMPLE #023 TESTMON ZETA
Cert: 990002130
PSA 10
2099 SAMPLE #024 TESTMON ETA
99000214
AUTHENTIC
Tracking # 123456789012
Total: $1,234.00"""
    res = orders.parse([cap({"links": [{"href": f"{URL}/90000021", "text": ""}]}, [detail(90000021, text=text)])])
    o = res["orders"][0]
    assert (o["注文番号"], o["提出番号"], o["状態"], o["サービス"], o["枚数"], o["日付"], o["年"], o["解析"]) == \
        ("90000021", "70000021", "Complete", "Value", "4", "Jan 5, 2031", "2031", "済")
    c = by(res["cards"], "cert番号")
    assert set(c) == {"99000211", "99000212", "990002130", "99000214"}       # 注文番号・提出番号・追跡番号は cert にしない
    assert [c[k]["グレード数値"] for k in ("99000211", "99000212", "990002130", "99000214")] == [10, 9, 10, ""]
    assert c["99000211"]["カード名"] == "2099 SAMPLE #021 TESTMON DELTA"
    assert c["99000212"]["カード名"] == "2099 SAMPLE #022 TESTMON EPSILON"
    assert c["99000214"]["グレード"] == "AUTHENTIC"
    assert all(x["注文番号"] == "90000021" and x["出どころ"] == "詳細:本文" for x in res["cards"])
    total = res["rates"][0]
    assert (total["カード"], total["グレードあり"], total["PSA10"], total["グレードなし"], total["PSA10率"]) == (4, 3, 2, 1, "66.7%")


def test_unparsed_orders_are_kept():
    links = [{"href": f"{URL}/{n}", "text": ""} for n in (90000031, 90000032, 90000033, 90000034)]
    res = orders.parse([cap(
        {"links": links, "text": "client rendered shell"},
        [detail(90000031, text="Loading..."), {"url": f"{URL}/90000032", "status": 429, "error": "HTTP 429"}],
        stopped="HTTP 429 が返ったので止めた", skipped_over_limit=0)])
    o = by(res["orders"], "注文番号")
    assert set(o) == {"90000031", "90000032", "90000033", "90000034"}
    assert o["90000031"]["解析"] == "未解析（詳細ページからカードを拾えない）"
    assert o["90000032"]["解析"] == "未解析（HTTP 429）"
    assert o["90000033"]["解析"] == o["90000034"]["解析"] == "未解析（詳細を読んでいない）"
    assert all(r["URL"] for r in res["orders"])
    assert res["cards"] == [] and res["rates"][0]["PSA10率"] == ""
    assert any("止まっています" in n for n in res["notes"])


def test_detail_page_saved_alone_and_merging_files():
    """詳細の画面で「このページだけ保存」したファイルと、一覧のファイルを一緒に渡す。"""
    listing = cap({"tables": [[["Order #", "Status", "Date"], ["90000041", "Complete", "2031-04-01"]]]})
    one = cap({"url": f"{URL}/90000041", "text": "Order # 90000041",
               "tables": [[["Cert #", "Description", "Grade"], ["99000411", "2099 SAMPLE #041 TESTMON", "10"]]]})
    res = orders.parse([listing, one, one])                                 # 同じファイルを 2 回渡しても増えない
    assert len(res["orders"]) == 1 and len(res["cards"]) == 1
    assert res["orders"][0]["解析"] == "済" and res["orders"][0]["状態"] == "Complete"
    assert res["cards"][0]["グレード数値"] == 10


def test_cli_refuses_to_write_inside_repo_and_bad_files(tmp_path, capsys):
    good = tmp_path / "a.json"
    good.write_text(json.dumps(cap()), encoding="utf-8")
    assert main(["psa-import", str(good), "--out", str(ROOT / "data" / "psa-import-test")]) == 1
    assert "リポジトリの外" in capsys.readouterr().out
    assert not (ROOT / "data" / "psa-import-test").exists()
    bad = tmp_path / "b.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main(["psa-import", str(bad), "--out", str(tmp_path / "o")]) == 1
    other = tmp_path / "c.json"
    other.write_text("{}", encoding="utf-8")
    assert main(["psa-import", str(other), "--out", str(tmp_path / "o")]) == 1
    assert main(["psa-import", str(good), "--out", str(tmp_path / "o")]) == 0     # 空の一覧でも落ちない
    assert (tmp_path / "o" / "注文一覧.csv").exists()
