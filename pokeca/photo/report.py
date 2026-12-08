"""カードの一覧と PSA10 の成約を CSV と HTML に書き出す。"""

from __future__ import annotations

import csv
import html
import json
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
            "成約の照合": s.get("match", "未取得"), "検索語": search_words(c),
        })
    return rows


def sale_rows(cards: list[dict], sales: dict, usd_jpy: float) -> list[dict]:
    return [{"ID": c["id"], "カード名": c["name"], "番号": c["number"], "成約日": s["date"], "金額": s["price"],
             "通貨": s["currency"], "円換算": to_jpy(s, usd_jpy) or "", "取引の題名": s["title"],
             "取得元": s["source"], "URL": s["url"]}
            for c in cards for s in (sales.get(c["id"]) or {}).get("sales") or []]


CSS = """body{font-family:system-ui,sans-serif;margin:12px;color:#222}h1{font-size:1.2rem}h2{font-size:1rem;margin-top:1.6em}
table{border-collapse:collapse;width:100%;font-size:.85rem}th,td{border-bottom:1px solid #ddd;padding:6px 4px;text-align:left;vertical-align:top}
th{position:sticky;top:0;background:#f4f4f4}td.n{text-align:right;white-space:nowrap}.low{background:#fff4e5}.sub{color:#666;font-size:.78rem}
.wrap{overflow-x:auto}"""


def to_html(cards: list[dict], sales: dict, usd_jpy: float, title: str) -> str:
    e = html.escape
    yen = lambda v: f"{v:,}円" if isinstance(v, (int, float)) else ""
    parts = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
             f"<title>{e(title)}</title><style>{CSS}</style><h1>{e(title)}</h1>",
             f"<p class=sub>{len(cards)}枚。色の付いた行は読み取りに確認が必要なもの。"
             f"円換算は 1ドル={usd_jpy:g}円（config/pokeca.yaml の値）。</p>"]
    for photo in dict.fromkeys(c["photo"] for c in cards):
        parts.append(f"<h2>{e(photo)}</h2><div class=wrap><table><tr><th>位置<th>カード<th>値札<th>PSA10 の成約（新しい順）</tr>")
        for c in (c for c in cards if c["photo"] == photo):
            s = sales.get(c["id"]) or {}
            if s.get("sales"):
                sale_html = "<br>".join(
                    f'{e(x["date"])} {x["price"]:,.0f} {e(x["currency"])}'
                    + (f' <span class=sub>(約{to_jpy(x, usd_jpy):,}円)</span>' if to_jpy(x, usd_jpy) else "")
                    for x in s["sales"])
            else:
                sale_html = f'<span class=sub>{e(s.get("match", "未取得"))}</span>'
            detail = " / ".join(x for x in (c["number"], c["era"], f'HP{c["hp"]}' if c["hp"] else "",
                                            f'LV.{c["level"]}' if c["level"] else "", "、".join(c["features"]),
                                            c["set_guess"]) if x)
            note = f'<br><span class=sub>⚠ {e(c["note"])}</span>' if c["note"] else ""
            low = " class=low" if c["confidence"] == "低" or c["note"] else ""
            parts.append(f'<tr{low}><td>{c["row"]}-{c["col"]}<td><b>{e(c["name"])}</b><br><span class=sub>{e(detail)}</span>{note}'
                         f'<td class=n>{yen(c["sticker_price"])}<td>{sale_html}</tr>')
        parts.append("</table></div>")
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
