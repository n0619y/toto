"""型番の正規化を 1 か所にまとめたことと、買取価格の照合（型番なし・区切りの多い型番）。データはすべて作り物。"""
import json

import pytest

from pokeca import stock_lists as sl
from pokeca.core import (best_offers, card_key, is_card_number, name_key, normalize_number, number_head,
                         number_match_key, rarities_in)
from pokeca.db import DB

A, B = "ショップA", "ショップB"


def price(shop, number, name, grade, yen):
    return {"shop": shop, "number": number, "name": name, "grade": grade, "price": yen}


def item(stock_id, name, number="", grade="PSA10"):
    return {"id": stock_id, "status": "在庫", "name": name, "number": number, "grade": grade, "cert": ""}


def build(prices, items):
    db = DB(":memory:")
    db.save_prices(prices, "2030-01-01")
    res = sl.build(items, best_offers(db.latest_prices()), usd_jpy=150)
    return {r[0]: r for r in res["internal"][1]}, res["counts"]


# ---- 型番の正規化（1 か所） -------------------------------------------------

@pytest.mark.parametrize("raw, want", [
    ("201/165", "201/165"),
    ("２０１／１６５", "201/165"),                 # 全角
    (" 201 / 165 ", "201/165"),                    # 空白
    ("110/076/m6/b", "110/076/M6/B"),              # 区切りが多い・小文字
    ("110 ／ 076 ／ M6 ／ B", "110/076/M6/B"),
    ("110//076/", "110/076"),                      # 重なった区切り・末尾の区切り
    ("110|076", "110/076"),                        # キーの区切りと同じ文字は「/」にする
    ("030/SVーP", "030/SV-P"),                     # ハイフンの仲間
    ("030/SV−P", "030/SV-P"),
    ("", ""), (None, ""),
])
def test_normalize_number(raw, want):
    assert normalize_number(raw) == want
    assert normalize_number(normalize_number(raw)) == want          # 何度通しても同じ


def test_number_helpers():
    assert number_match_key("096/071") == number_match_key("96/71") == "96/71"      # ゼロ詰めの違いは比べるときだけ無視
    assert number_match_key("001/SV-P") == "1/SV-P" and number_match_key("000/010") == "0/10"
    assert number_match_key("10/100") != number_match_key("100/100")                 # 末尾の 0 は落とさない
    assert number_match_key("A01/0B0") == "A01/0B0"                                   # 英字まじりの区切りは触らない
    assert number_head("110/076/M6/B") == "110/076" and number_head("201/165") == "201/165"
    assert is_card_number("201/165") and is_card_number("030/SV-P") and is_card_number("110/076/M6/B")
    assert is_card_number("２０１／１６５")
    assert not is_card_number("対象レアリティ AR SR") and not is_card_number("No.004") and not is_card_number("-")
    assert not is_card_number("1/2/3/4/5") and not is_card_number("201") and not is_card_number("")


def test_card_key_uses_the_shared_normalization():
    assert card_key("201/165", "サンプルカード甲 SAR") == "201/165|サンプルカード甲"     # ふつうの型番のキーは今までと同じ
    assert card_key("２０１／１６５", "サンプルカード甲") == card_key(" 201 / 165", "サンプルカード甲 SAR")
    assert card_key("110 / 076 / m6 / b", "サンプルカード乙") == "110/076/M6/B|サンプルカード乙"
    assert card_key("110|076", "サンプルカード乙").count("|") == 1                      # キーが壊れない
    assert name_key("サンプルカード甲 SAR（X1）") == name_key("サンプルカード甲") == "サンプルカード甲"
    assert rarities_in("サンプルカード甲 SAR（X1 SR）") == {"SAR"} and rarities_in("サンプルカード甲") == set()


# ---- 買取表を読む側 ---------------------------------------------------------

def test_price_table_and_stock_meet_on_the_same_key():
    """買取表の側の型番が、全角・空白つき・ゼロ詰めなし・区切りが多い、のどれでも在庫と合う。"""
    rows, counts = build(
        [price(A, "２０１／１６５", "サンプルカード甲 SAR", "PSA10", 50000),
         price(B, "201 / 165", "サンプルカード甲", "PSA10", 52000),
         price(A, "96/71", "サンプルカード乙", "PSA10", 30000),
         price(A, "110/076/M6/B", "サンプルカード丙 SAR", "PSA10", 31000),
         price(A, "030/SVーP", "サンプルカード丁", "PSA10", 9000)],
        [item("T-1", "サンプルカード甲 SAR", "201/165"), item("T-2", "サンプルカード乙", "096/071"),
         item("T-3", "サンプルカード丙 SAR", "110/076/m6/b"), item("T-4", "サンプルカード丁", "030/SV-P"),
         item("T-5", "サンプルカード乙", "０９６／０７１")])
    assert rows["T-1"][6:9] == [52000, B, sl.MATCHED]
    assert rows["T-2"][6:9] == [30000, A, sl.MATCHED]            # ゼロ詰めの違い
    assert rows["T-3"][6:9] == [31000, A, sl.MATCHED]            # 区切りの多い型番が、買取表の側でも落ちない
    assert rows["T-4"][6:9] == [9000, A, sl.MATCHED]
    assert rows["T-5"][6:9] == [30000, A, sl.MATCHED]
    assert counts["unmatched"] == 0


def test_old_rows_in_the_ledger_still_match():
    """正規化を直す前に保存された行（キーに空白以外のゆれが残っている）も、読むときに同じ関数を通す。"""
    best = {("110//076|サンプルカード丙", "PSA10"): {"shop": A, "price": 31000, "name": "サンプルカード丙",
                                                    "card_key": "110//076|サンプルカード丙", "grade": "PSA10"}}
    res = sl.build([item("T-1", "サンプルカード丙", "110/076")], best, usd_jpy=150)
    assert res["internal"][1][0][6:9] == [31000, A, sl.MATCHED]


def test_long_number_against_short_number():
    prices = [price(A, "110/076", "サンプルカード乙 SAR", "PSA10", 31000),          # 買取表は 2 区切り
              price(A, "120/076/M6/B", "サンプルカード丙", "PSA10", 20000),          # 買取表は 4 区切り
              price(A, "130/076/M6/A", "サンプルカード丁", "PSA10", 10000),          # 同じ先頭で、後ろが違う 2 種
              price(B, "130/076/M6/B", "サンプルカード丁", "PSA10", 90000),
              price(A, "140/076/M6/A", "サンプルカード戊", "PSA10", 7000)]
    rows, counts = build(prices, [
        item("T-1", "サンプルカード乙 SAR", "110/076/M6/B"),      # 在庫が長い → 先頭 2 区切りで照合
        item("T-2", "サンプルカード丙", "120/076"),               # 在庫が短い → 買取表の長い型番が 1 通りなら照合
        item("T-3", "サンプルカード丁", "130/076"),               # 2 通りあるので当てない
        item("T-4", "サンプルカード戊", "140/076/M6/B"),          # 後ろが違うので当てない
        item("T-5", "別のカード", "110/076"),                     # 型番が同じでも名前が違えば当てない
    ])
    assert rows["T-1"][6:9] == [31000, A, sl.MATCHED_SHORT]
    assert rows["T-2"][6:9] == [20000, A, sl.MATCHED_SHORT]
    assert rows["T-3"][6:8] == ["", ""] and rows["T-3"][8].startswith(sl.MULTI_NUMBER)
    assert "130/076/M6/A" in rows["T-3"][8] and "130/076/M6/B" in rows["T-3"][8]
    assert rows["T-4"][6:9] == ["", "", sl.NOT_FOUND]
    assert rows["T-5"][6:9] == ["", "", sl.NOT_FOUND]
    assert counts["ambiguous"] == 1 and counts["unmatched"] == 3


def test_shop_parsers_keep_numbers_with_more_separators():
    from pokeca.shops import shinsoku, toreca_lounge, torecabank, torecaclub

    rec = lambda **k: json.dumps({"id": k["item_id"], **k, "buy_boost": False}, ensure_ascii=False, separators=(",", ":"))
    psa = [{"id": 1, "slug": "psa10", "label": "PSA10", "category_label": "鑑定品"}]
    base = dict(type="PSA", rarity="", tags=psa, is_postal_buy_target=True)
    page = "x".join([
        rec(item_id="IA1", name="サンプルカード乙", postal_purchase_price_s=31000, modelno="110/076/M6/B", **base),
        rec(item_id="IA2", name="サンプルカード甲", postal_purchase_price_s=50000, modelno="２０１／１６５", **base),
        rec(item_id="IA3", name="まとめ買取の枠", postal_purchase_price_s=3600, modelno="対象レアリティ AR SR", **base),
        rec(item_id="IA4", name="区切りが多すぎる", postal_purchase_price_s=100, modelno="1/2/3/4/5", **base),
    ]).replace('"', '\\"')
    assert [(r["number"], r["price"]) for r in shinsoku.parse(page)] == [("110/076/M6/B", 31000), ("２０１／１６５", 50000)]

    row = lambda span: '<div><span>%s:</span><span>%s</span></div>' % span
    card = lambda pid, name, number, kind, yen: (
        f'<a href="/product/{pid}"><div><img alt="{name}" src="x"/></div><div>{name}</div>'
        + row(("型番", number)) + row(("レアリティ/種別", kind)) + f'<div><span>買取価格:</span><span>{yen}</span></div></a>')
    page = "".join([card("P1", "サンプルカード乙", "110/076/M6/B", "SAR / PSA10", "¥31,000"),
                    card("P2", "まとめ買取の枠", "-", "- / PSA10", "¥1")])
    assert [(r["number"], r["price"]) for r in toreca_lounge.parse(page)] == [("110/076/M6/B", 31000)]

    li = lambda slug, alt, name, yen: (
        f'<li><a class="x" href="/pokemon/cards/psa10/{slug}/"><img src="x" alt="{alt}" class="y"/>'
        f'<span><span class="block truncate font-medium">{name}</span></span><strong class="z">{yen}</strong></a></li>')
    page = "<ul>" + li("110-076-M6-B", "サンプルカード乙 110/076/M6/B PSA10", "サンプルカード乙", "¥31,000") \
        + li("XY-P", "サンプルカード 記念 XY/P PSA10", "サンプルカード 記念", "¥32,000") + "</ul>"
    assert [(r["number"], r["price"]) for r in torecaclub.parse(page)] == [("110/076/M6/B", 31000)]

    rec = lambda name, key2, cat: {"product_master_name": name, "product_master_key1": "SR", "product_master_key2": key2,
                                   "product_type_name": "PSA10", "category_id": cat, "buy_price": "31000"}
    store = "const allProducts = " + json.dumps([rec("サンプルカード乙", "110/076/M6/B", "1"),
                                                 rec("別のゲームのカード", "OP99-001/X/Y", "1"),
                                                 rec("サンプルカード甲", "No.004", "1")], ensure_ascii=False) + ";\n"
    assert [(r["number"], r["price"]) for r in torecabank.parse_store(store)] == [("110/076/M6/B", 31000)]
    li = lambda pid, name: (f'<li class="item " data-id="{pid}">\n<p class="name">{name}</p>\n<p class="tag">PSA10</p>\n'
                            '<p class="price">31,000<span>円</span></p>\n</li>')
    mail = li(1, "サンプルカード乙 SR 110/076/M6/B") + li(2, "別のゲームのカード SR OP99-001")
    assert [(r["number"], r["name"]) for r in torecabank.parse_mail(mail)] == [("110/076/M6/B", "サンプルカード乙 SR")]


def test_x_posts_use_the_same_normalization():
    from pokeca.shops.xposts import parse_post, resolve

    rows = parse_post("PSA10 買取\nサンプルカード乙（110/076/M6/B）￥31,000\nサンプルカード甲 SAR ￥50,000\nサンプルカード丙 ￥9,000", A)
    assert [(r["name"], r["number"], r["price"]) for r in rows] == [
        ("サンプルカード乙", "110/076/M6/B", 31000), ("サンプルカード甲 SAR", "", 50000), ("サンプルカード丙", "", 9000)]
    db = DB(":memory:")
    db.save_prices([price(B, "201/165", "サンプルカード甲 SAR（X1）", "PSA10", 48000),
                    price(B, "096/071", "サンプルカード丙", "PSA10", 8000),
                    price(B, "96/71", "サンプルカード丙", "PSA9", 3000),           # ゼロ詰めが違うだけの同じ型番
                    price(B, "030/SV-P", "サンプルカード丁", "PSA10", 8000),
                    price(B, "031/SV-P", "サンプルカード丁", "PSA10", 8000)], "2030-01-01")
    ok, unresolved = resolve(rows + [{"shop": A, "name": "サンプルカード丁", "number": "", "grade": "PSA10", "price": 1000}],
                             {}, db.known_names())
    # レアリティ表記つきの名前も、card_key と同じ正規化で台帳の名前と合う。ゼロ詰め違いは 1 通りと数える
    assert [(r["name"], r["number"]) for r in ok] == [
        ("サンプルカード乙", "110/076/M6/B"), ("サンプルカード甲 SAR", "201/165"), ("サンプルカード丙", "096/071")]
    assert [(u["name"], u["candidates"]) for u in unresolved] == [("サンプルカード丁", ["030/SV-P", "031/SV-P"])]


# ---- 型番の無いカード -------------------------------------------------------

NAME_PRICES = [
    price(A, "201/165", "サンプルカード甲 SAR（X1）", "PSA10", 50000),
    price(B, "201 / 165", "サンプルカード甲 SAR", "PSA10", 52000),       # 同じカード（表記ゆれ）。候補は 1 通りと数える
    price(A, "201/165", "サンプルカード甲 SAR", "", 20000),
    price(A, "096/071", "サンプルカード乙 SAR", "PSA10", 30000),         # 同じ名前が 2 種類
    price(B, "150/071", "サンプルカード乙 SR", "PSA10", 8000),
    price(A, "030/SV-P", "サンプルカード丙(中国語版)", "PSA10", 9000),    # 言語違いは別のカード
    price(A, "120/076", "サンプルカード戊", "PSA10", 5000),               # 同じカードの短い型番と長い型番
    price(B, "120/076/M6/B", "サンプルカード戊", "PSA10", 6000),
]


def test_no_number_matches_only_when_the_name_is_unique():
    rows, counts = build(NAME_PRICES, [
        item("T-1", "サンプルカード甲　ＳＡＲ"),               # 全角・空白・レアリティの表記ゆれ
        item("T-2", "サンプルカード甲", grade=""),             # 未鑑定
        item("T-3", "サンプルカード乙"),                       # 候補が 2 つ → 当てない
        item("T-4", "サンプルカード丙"),                       # 日本語版は買取表に無い（中国語版だけ）→ 当てない
        item("T-5", "サンプルカード己"),                       # 買取表に無い
        item("T-6", "サンプルカード甲 SR"),                    # レアリティが買取表と違う → 当てない
        item("T-7", "サンプルカード甲", grade="PSA9"),         # カードは決まるが、このグレードの買取が無い
        item("T-8", "サンプルカード戊"),                       # 型番が 2 通り（短い・長い）→ 迷うので当てない
        item("T-9", "（X1）"),                                 # 正規化すると名前が空 → 当てない
    ])
    assert rows["T-1"][6:9] == [52000, B, sl.MATCHED_NAME]
    assert rows["T-2"][6:9] == [20000, A, sl.MATCHED_NAME]
    assert rows["T-3"][6:8] == ["", ""] and rows["T-3"][8].startswith(sl.MULTI_NAME)
    assert "候補が複数" in rows["T-3"][8] and "096/071" in rows["T-3"][8] and "150/071" in rows["T-3"][8]
    assert rows["T-4"][6:9] == ["", "", sl.NO_NUMBER]
    assert rows["T-5"][6:9] == ["", "", sl.NO_NUMBER]
    assert rows["T-6"][6:9] == ["", "", sl.NAME_RARITY_DIFF]
    assert rows["T-7"][6:9] == ["", "", sl.NO_GRADE_PRICE]
    assert rows["T-8"][6:8] == ["", ""] and rows["T-8"][8].startswith(sl.MULTI_NAME)
    assert rows["T-9"][6:9] == ["", "", sl.NO_NUMBER]
    # 照合の列で 4 通り（照合できた / 名前から照合 / 候補が複数 / 未照合）が区別できる
    assert len({sl.MATCHED, sl.MATCHED_NAME, sl.MULTI_NAME, sl.NO_NUMBER, sl.NOT_FOUND}) == 5
    assert counts["by_name"] == 2 and counts["ambiguous"] == 2 and counts["priced"] == 2
    assert counts["unmatched"] == 6                            # 候補が複数の行も未照合に数える
    # 名前から当てた行は、海外向けの価格も同じ値から出る
    assert rows["T-1"][9] == 347


def test_no_number_rows_reach_the_summary(tmp_path, capsys):
    import csv

    import yaml

    from pokeca.__main__ import main

    cfg = tmp_path / "pokeca.yaml"
    cfg.write_text(yaml.safe_dump({"usd_jpy": 150}), encoding="utf-8")
    table = tmp_path / "prices.csv"
    with open(table, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, ["shop", "number", "name", "grade", "price"])
        w.writeheader()
        w.writerows(NAME_PRICES)
    stock = tmp_path / "stock.csv"
    stock.write_text("在庫番号,カード名,型番,グレード\nT-1,サンプルカード甲 SAR,,PSA10\nT-2,サンプルカード乙,,PSA10\n"
                     "T-3,サンプルカード戊,120/076/M6/B,PSA10\n", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["--db", str(tmp_path / "p.db"), "--config", str(cfg), "prices", "import", str(table)]) == 0
    assert main(["--db", str(tmp_path / "p.db"), "--config", str(cfg), "stock-lists", "--stock", str(stock), "--out", str(out)]) == 0
    text = capsys.readouterr().out
    assert "未照合 1" in text and "カード名から照合 1" in text and "候補が複数 1" in text

    from openpyxl import load_workbook
    ws = load_workbook(next(out.glob("在庫リスト_社内用_*.xlsx"))).active
    got = {r[0]: r for r in ws.iter_rows(min_row=2, values_only=True) if r[0]}
    col = sl.INTERNAL_COLS.index("照合")
    assert got["T-1"][col] == sl.MATCHED_NAME and got["T-1"][6] == 52000
    assert got["T-2"][col].startswith(sl.MULTI_NAME) and got["T-2"][6] is None
    assert got["T-3"][col] == sl.MATCHED and got["T-3"][6] == 6000
