import csv
from types import SimpleNamespace

from PIL import Image

from pokeca.photo import reader, report, sales, tiles


def card(**kw):
    base = dict(row=1, col=1, name="ピカチュウ", language="日本語", kind="ポケモン", hp="60", level="", attacks=[],
                number="", era="SM", features=[], set_guess="", name_en="Pikachu", sticker_price=20000,
                sticker_text="20000", confidence="高", note="")
    return {**base, **kw}


def test_grid_boxes_cover_every_card_once():
    boxes = tiles.grid_boxes(1686, 875, 3, 8)
    assert [(r, a, b) for r, a, b, _ in boxes] == [(1, 1, 4), (1, 5, 8), (2, 1, 4), (2, 5, 8), (3, 1, 4), (3, 5, 8)]
    for _, _, _, (x0, y0, x1, y1) in boxes:
        assert 0 <= x0 < x1 <= 1686 and 0 <= y0 < y1 <= 875
    # 余白ぶん、隣のタイルと重なる（境目のカードが切れない）
    assert boxes[0][3][2] > boxes[1][3][0]


def test_split_enlarges_small_tiles():
    ts = tiles.split(Image.new("RGB", (1686, 875)), 3, 8)
    assert len(ts) == 6 and max(ts[0].image.size) == tiles.LONG_EDGE
    assert ts[1].label == "1行目の左から5〜8枚目"


def test_read_photo_sends_overview_and_tiles(tmp_path):
    path = tmp_path / "p.jpg"
    Image.new("RGB", (800, 400)).save(path)
    calls = []

    class Stream:
        def __init__(self, kw): self.kw = kw
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get_final_message(self):
            calls.append(self.kw)
            out = (reader.Layout(rows=2, cols=4, is_grid=True) if self.kw["output_format"] is reader.Layout
                   else reader.Cards(cards=[reader.Card(**card(row=2, col=1)), reader.Card(**card(row=1, col=3))]))
            return SimpleNamespace(stop_reason="end_turn", parsed_output=out)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream(kw))))
    cards = reader.read_photo(str(path), client=client)
    assert [(c["row"], c["col"]) for c in cards] == [(1, 3), (2, 1)]
    images = [b for b in calls[1]["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == 1 + 2          # 全体 + 2行ぶんの拡大
    assert calls[1]["model"] == reader.MODEL


def test_parse_listings_keeps_psa10_newest_first():
    got = sales.parse_listings({"data": [
        {"company": "PSA", "grade": "10", "price": "1,200", "sold_at": "2026/10/01", "currency": "USD", "source": "ebay"},
        {"company": "PSA", "grade": "9", "price": 300, "sold_at": "2026/11/20"},
        {"company": "CGC", "grade": "10", "price": 500, "sold_at": "2026/11/21"},
        {"company": "PSA", "grade": "10", "price": 1500, "sold_at": "2026/11/05"},
    ]})
    assert [(s["date"], s["price"]) for s in got] == [("2026-11-05", 1500.0), ("2026-10-01", 1200.0)]


def test_choose_needs_a_single_match():
    cands = [{"id": "a", "name": "ピカチュウ", "number": "211/XY-P", "hp": 60},
             {"id": "b", "name": "ピカチュウ", "number": "395/SM-P", "hp": 60},
             {"id": "c", "name": "ピカチュウ", "number": "001/SM-P", "hp": 70}]
    assert sales.choose(card(number="395/SM-P"), cands)[0]["id"] == "b"
    assert sales.choose(card(), cands)[0] is None                      # 番号なし・HP60 が2件 → 選ばない
    assert sales.choose(card(hp="70"), cands)[0]["id"] == "c"
    assert sales.choose(card(), [])[0] is None


class FakeSource:
    def __init__(self): self.searches = 0
    def search(self, c):
        self.searches += 1
        return [{"id": "x1", "name": c["name"], "number": "395/SM-P", "hp": 60}]
    def listings(self, cid):
        return [{"date": f"2026-11-{d:02d}", "price": 100.0 + d, "currency": "USD", "title": "t", "url": "", "source": "ebay"}
                for d in (20, 10, 5)]


def test_fetch_reuses_duplicates_and_resumes():
    cards = [{**card(), "id": "1-1-1"}, {**card(), "id": "1-1-2"}, {**card(name="ミュウ"), "id": "1-1-3"}]
    src = FakeSource()
    got = sales.fetch(cards, src, limit=2)
    assert src.searches == 2 and len(got["1-1-2"]["sales"]) == 2
    sales.fetch(cards, src, known=got)
    assert src.searches == 2                                            # 取得済みは取り直さない


def test_report_files(tmp_path):
    doc = {"photos": [{"file": "a.jpg", "cards": [card(), card(col=2, name="ミュウ <ex>", note="要確認", sticker_price=None)]}]}
    s = {"1-1-1": {"match": "番号で一致", "sales": FakeSource().listings("x")}}
    files = report.write_all(tmp_path, doc, s, 150)
    rows = list(csv.DictReader(open(files[0], encoding="utf-8-sig")))
    assert rows[0]["PSA10 直近の成約日"] == "2026-11-20" and rows[0]["円換算"] == "18000"
    assert rows[1]["成約の照合"] == "未取得" and rows[1]["値札(円)"] == ""
    assert len(list(csv.DictReader(open(files[1], encoding="utf-8-sig")))) == 3
    page = files[2].read_text(encoding="utf-8")
    assert "ミュウ &lt;ex&gt;" in page and "2026-11-20" in page


def test_match_fills_number_from_page_titles(tmp_path):
    from pokeca.photo import match

    assert match.numbers_in("ピカチュウ ２９１/SM-P ポケモンパン / リザードンex 134/108 2018/10/01") == ["291/SM-P", "134/108"]
    web = {"pagesWithMatchingImages": [{"pageTitle": "ピカチュウ <b>291/SM-P</b> プロモ"}, {"pageTitle": "PSA10 ピカチュウ 291/SM-P"},
                                       {"pageTitle": "ピカチュウ 395/SM-P"}], "bestGuessLabels": [{"label": "pikachu daiichi pan"}]}
    assert match.decide(match.parse(web)) == "291/SM-P"
    assert match.decide(match.parse({"pagesWithMatchingImages": [{"pageTitle": "ピカチュウ 291/SM-P"}]})) == ""   # 1件だけでは決めない

    path = tmp_path / "p.jpg"
    Image.new("RGB", (400, 300)).save(path)
    photo = {"file": "p.jpg", "cards": [card(), card(col=2, number="001/SM-P")]}
    http = SimpleNamespace(post=lambda *a, **k: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: {"responses": [{"webDetection": web}]}))
    assert match.match_photo(str(path), photo, key="k", http=http) == 1
    assert photo["cards"][0]["number"] == "291/SM-P" and photo["cards"][0]["number_from"] == "画像検索"
    assert photo["cards"][1]["number"] == "001/SM-P"                     # 読めていた番号はそのまま


def test_komp_link_uses_english_name_and_number_head():
    assert report.komp_url(card(number="091/SM-P")) == "https://app.komptcg.com/card-search?q=Pikachu+91&mode=sales"
    assert report.komp_url(card(name_en="", name="ミュウ")).endswith("q=%E3%83%9F%E3%83%A5%E3%82%A6&mode=sales")
