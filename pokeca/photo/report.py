"""カードの一覧と PSA10 の成約を CSV と HTML に書き出す。"""

from __future__ import annotations

import csv
import html
import json
from urllib.parse import urlencode
from pathlib import Path


def flatten(doc: dict) -> list[dict]:
    """cards.json → カードの一覧。各カードに ID（写真番号-行-列）を付ける。"""
    out = []
    for i, photo in enumerate(doc["photos"], 1):
        for c in photo["cards"]:
            out.append({**c, "id": f'{i}-{c["row"]}-{c["col"]}', "photo": photo["file"]})
    return out


def search_words(card: dict) -> str:
    """海外の成約を人が探すときの検索語。"""
    parts = [card.get("name_en") or card["name"], card.get("number", ""),
             "Japanese" if card.get("language") == "日本語" else "", "PSA 10"]
    return " ".join(p for p in parts if p)


def komp_url(card: dict) -> str:
    """Komp TCG（スニダンの成約も載せている相場サイト）で、このカードの成約を人が開くためのリンク。

    Komp の規約は機械での取得を禁じているので、プログラムからは読まない。リンクを置くだけにする。
    検索語は「英語名 + 番号の先頭」（PSA のラベルの書き方に合わせる）。当たり方は未検証。
    """
    head = (card.get("number") or "").split("/")[0].lstrip("0")
    q = " ".join(x for x in (card.get("name_en") or card["name"], head) if x)
    return "https://app.komptcg.com/card-search?" + urlencode({"q": q, "mode": "sales"})


def to_jpy(sale: dict, usd_jpy: float) -> int | None:
    rate = {"JPY": 1.0, "USD": usd_jpy}.get(sale.get("currency", ""))
    return round(sale["price"] * rate) if rate else None


def _write(path: Path, rows: list[dict], header: list[str]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


def card_rows(cards: list[dict], sales: dict, usd_jpy: float) -> list[dict]:
    rows = []
    for c in cards:
        s = sales.get(c["id"]) or {}
        latest = (s.get("sales") or [None])[0]
        rows.append({
            "ID": c["id"], "写真": c["photo"], "行": c["row"], "列": c["col"], "カード名": c["name"],
            "言語": c["language"], "HP": c["hp"], "LV": c["level"], "番号": c["number"], "世代": c["era"],
            "特徴": "、".join(c["features"]), "ワザ": "、".join(c["attacks"]), "収録の推定": c["set_guess"],
            "値札(円)": c["sticker_price"] if c["sticker_price"] is not None else "", "値札の表示": c["sticker_text"],
            "読み取りの自信": c["confidence"], "確認事項": c["note"],
            "番号の出どころ": c.get("number_from", "写真" if c["number"] else ""),
            "画像検索の候補": " | ".join((c.get("web") or {}).get("titles", [])[:3]),
            "PSA10 直近の成約日": latest["date"] if latest else "",
            "PSA10 直近の成約額": latest["price"] if latest else "", "通貨": latest["currency"] if latest else "",
            "円換算": (to_jpy(latest, usd_jpy) or "") if latest else "",
            "成約の照合": s.get("match", "未取得"), "検索語": search_words(c), "Kompで見る": komp_url(c),
        })
    return rows


def sale_rows(cards: list[dict], sales: dict, usd_jpy: float) -> list[dict]:
    return [{"ID": c["id"], "カード名": c["name"], "番号": c["number"], "成約日": s["date"], "金額": s["price"],
             "通貨": s["currency"], "円換算": to_jpy(s, usd_jpy) or "", "取引の題名": s["title"],
             "取得元": s["source"], "URL": s["url"]}
            for c in cards for s in (sales.get(c["id"]) or {}).get("sales") or []]


# 黒地に角丸のパネルを並べる見た目。補助の文字も明るめの灰色にして、屋外のスマホでも読めるコントラストにする
CSS = """*{box-sizing:border-box}body{margin:0;padding:16px;background:#000;color:#fff;
font-family:system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif;font-size:16px;line-height:1.5}
h1{font-size:1.35rem;margin:4px 0 12px}h2{font-size:1.1rem;margin:28px 0 12px;color:#c9c9d1;font-weight:600}
.sum{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.box,.card{border:1.5px solid #34343b;border-radius:16px;background:#0b0b0d;padding:14px 16px}
.lab{color:#b4b4bd;font-size:.85rem;letter-spacing:.04em}.big{font-size:1.5rem;font-weight:700;font-variant-numeric:tabular-nums}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:12px}
.card.warn{border-color:#b7791f}.head{display:flex;gap:12px;justify-content:space-between;align-items:flex-start}
.pos{display:inline-block;border:1px solid #55555e;border-radius:8px;padding:0 8px;font-size:.8rem;color:#c9c9d1;margin-right:6px}
.name{font-size:1.15rem;font-weight:700}.sub{color:#b4b4bd;font-size:.88rem}.note{color:#ffc163;font-size:.88rem;margin-top:4px}
.price{text-align:right;white-space:nowrap}.row{display:flex;justify-content:space-between;align-items:baseline;
border-top:1px solid #2a2a30;margin-top:12px;padding-top:10px}
.up{color:#5fe07a}.down{color:#ff7b72}
table{width:100%;border-collapse:collapse;margin-top:8px;font-variant-numeric:tabular-nums}
th{color:#b4b4bd;font-weight:500;font-size:.8rem;text-align:left;padding:6px 4px;background:#1b1b20}
td{padding:9px 4px;border-top:1px solid #2a2a30;font-size:.95rem}td.n,th.n{text-align:right}td.src{color:#c9c9d1}
a.btn{display:inline-block;margin-top:12px;border:1.5px solid #55555e;border-radius:10px;padding:8px 14px;color:#fff;
text-decoration:none;font-size:.92rem}a.btn:active{background:#1b1b20}"""


def average_jpy(sale_list: list[dict], usd_jpy: float, n: int = 5) -> int | None:
    """直近 n 件の成約の平均（円）。円に直せない通貨が混ざっていたら、その件は除く。"""
    vals = [v for v in (to_jpy(x, usd_jpy) for x in sale_list[:n]) if v]
    return round(sum(vals) / len(vals)) if vals else None


def to_html(cards: list[dict], sales: dict, usd_jpy: float, title: str) -> str:
    e = html.escape
    yen = lambda v: f"¥{v:,.0f}" if isinstance(v, (int, float)) else "—"
    total = sum(c["sticker_price"] or 0 for c in cards)
    checks = sum(1 for c in cards if c["confidence"] == "低" or c["note"])
    with_sales = sum(1 for c in cards if (sales.get(c["id"]) or {}).get("sales"))
    box = lambda lab, val: f"<div class=box><div class=lab>{lab}</div><div class=big>{val}</div></div>"
    parts = [f"<!doctype html><html lang=ja><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
             f"<meta name=color-scheme content=dark><title>{e(title)}</title><style>{CSS}</style><h1>{e(title)}</h1>",
             "<div class=sum>", box("カード", f"{len(cards)}枚"), box("値札の合計", yen(total)),
             box("PSA10 の成約あり", f"{with_sales}枚"), box("要確認", f"{checks}枚"), "</div>",
             f"<p class=sub>オレンジの枠は読み取りに確認が必要なカード。円換算は 1ドル={usd_jpy:g}円。</p>"]
    for photo in dict.fromkeys(c["photo"] for c in cards):
        parts.append(f"<h2>{e(photo)}</h2><div class=grid>")
        for c in (c for c in cards if c["photo"] == photo):
            s = sales.get(c["id"]) or {}
            lst = s.get("sales") or []
            detail = " · ".join(x for x in (c["number"], c["era"], f'HP{c["hp"]}' if c["hp"] else "",
                                            f'LV.{c["level"]}' if c["level"] else "", "、".join(c["features"]),
                                            c["set_guess"]) if x)
            warn = " warn" if c["confidence"] == "低" or c["note"] else ""
            parts.append(f'<div class="card{warn}"><div class=head><div><span class=pos>{c["row"]}-{c["col"]}</span>'
                         f'<span class=name>{e(c["name"])}</span><div class=sub>{e(detail)}</div>'
                         + (f'<div class=note>⚠ {e(c["note"])}</div>' if c["note"] else "")
                         + f'</div><div class=price><div class=lab>値札</div><div class=big>{yen(c["sticker_price"])}</div></div></div>')
            if lst:
                avg = average_jpy(lst, usd_jpy)
                diff = ""
                if avg and c["sticker_price"]:
                    d = avg - c["sticker_price"]
                    diff = f' <span class="{"up" if d >= 0 else "down"}">({"+" if d >= 0 else "−"}{yen(abs(d))})</span>'
                parts.append(f'<div class=row><span class=lab>PSA10 直近{min(5, len(lst))}件の平均</span>'
                             f'<span class=big>{yen(avg)}</span></div><div class=sub style="text-align:right">値札との差{diff}</div>'
                             "<table><tr><th>取得元<th class=n>金額<th class=n>円換算<th class=n>成約日</tr>")
                for x in lst:
                    parts.append(f'<tr><td class=src>{e(x["source"] or "—")}<td class=n>{x["price"]:,.0f} {e(x["currency"])}'
                                 f'<td class=n>{yen(to_jpy(x, usd_jpy))}<td class=n>{e(x["date"])}</tr>')
                parts.append("</table>")
            else:
                parts.append(f'<div class=row><span class=lab>PSA10 の成約</span><span class=sub>{e(s.get("match", "未取得"))}</span></div>')
            parts.append(f'<a class=btn href="{e(komp_url(c))}" target=_blank rel=noopener>Komp で成約を見る ↗</a></div>')
        parts.append("</div>")
    return "".join(parts)


def write_all(out_dir: str | Path, doc: dict, sales: dict, usd_jpy: float) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cards = flatten(doc)
    rows = card_rows(cards, sales, usd_jpy)
    _write(out / "カード一覧.csv", rows, list(rows[0]) if rows else ["ID"])
    srows = sale_rows(cards, sales, usd_jpy)
    _write(out / "PSA10成約.csv", srows, ["ID", "カード名", "番号", "成約日", "金額", "通貨", "円換算", "取引の題名", "取得元", "URL"])
    (out / "一覧.html").write_text(to_html(cards, sales, usd_jpy, "写真から読み取ったカードと PSA10 の成約"), encoding="utf-8")
    return [out / "カード一覧.csv", out / "PSA10成約.csv", out / "一覧.html"]


def load(path: str | Path, default):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save(path: str | Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
