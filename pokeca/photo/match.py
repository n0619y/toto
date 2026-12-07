"""カード 1 枚ずつを画像検索にかけて、番号を補う（Google レンズと同じ考え方）。

文字が読めない解像度でも、絵柄が一致する画像はネット上に見つかる。その掲載ページの題名には
番号（例 291/SM-P）が入っていることが多いので、複数のページで一致した番号を採用する。

使うのは Google Cloud Vision API の「ウェブ検出」（公式の API）。環境変数 GOOGLE_VISION_API_KEY が必要。
★ 2026-12 時点で実際の呼び出しは未実施（キーが無い）。応答の項目名は記憶に基づくので、初回に確認する。
"""

from __future__ import annotations

import base64
import io
import os
import re
import time
import unicodedata
from collections import Counter

import requests

from . import tiles

URL = "https://vision.googleapis.com/v1/images:annotate"
DELAY_SECONDS = 0.3
MIN_PAGES = 2            # 同じ番号がこの数以上のページで出たら採用する
# 日本語版の番号: 134/108, 291/SM-P, 020/M-P など
NUMBER_RE = re.compile(r"(?<![\d/])(\d{1,3}\s?/\s?(?:\d{2,3}|[A-Z]{1,4}-[A-Z]{1,2}))(?![\d/A-Z])")


def numbers_in(text: str) -> list[str]:
    t = unicodedata.normalize("NFKC", text or "").upper()
    return [re.sub(r"\s", "", m) for m in NUMBER_RE.findall(t)]


def parse(web: dict) -> dict:
    """ウェブ検出の応答 → 手がかり（推定ラベル・ページの題名・番号の候補）。"""
    titles = [re.sub(r"<[^>]+>", "", p.get("pageTitle", "")).strip()
              for p in web.get("pagesWithMatchingImages", []) if p.get("pageTitle")]
    counts = Counter(n for t in titles for n in set(numbers_in(t)))
    return {
        "best_guess": [b.get("label", "") for b in web.get("bestGuessLabels", [])],
        "entities": [e["description"] for e in web.get("webEntities", []) if e.get("description")][:8],
        "titles": titles[:10],
        "numbers": counts.most_common(5),
    }


def decide(hints: dict) -> str:
    """番号を 1 つに決める。2 位と同数、または一致したページが少ないときは決めない。"""
    top = hints.get("numbers") or []
    if not top or top[0][1] < MIN_PAGES or (len(top) > 1 and top[1][1] == top[0][1]):
        return ""
    return top[0][0]


def detect(image, key: str, http=requests) -> dict:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=90)
    time.sleep(DELAY_SECONDS)
    r = http.post(URL, params={"key": key}, timeout=30, json={"requests": [{
        "image": {"content": base64.standard_b64encode(buf.getvalue()).decode()},
        "features": [{"type": "WEB_DETECTION", "maxResults": 20}]}]})
    r.raise_for_status()
    return parse((r.json().get("responses") or [{}])[0].get("webDetection", {}))


def match_photo(path: str, photo: dict, key: str | None = None, http=requests, redo: bool = False) -> int:
    """写真 1 枚ぶんのカードに画像検索の手がかりを書き足す。番号を補えた枚数を返す。

    カードに番号が読めているときは上書きしない（印刷を読んだ結果を優先する）。
    """
    key = key or os.getenv("GOOGLE_VISION_API_KEY", "")
    if not key:
        raise RuntimeError("GOOGLE_VISION_API_KEY が未設定です（Google Cloud で Vision API を有効にして発行）")
    im = tiles.load(path)
    rows = photo.get("rows") or max(c["row"] for c in photo["cards"])
    cols = photo.get("cols") or max(c["col"] for c in photo["cards"])
    boxes = {(r, a): box for r, a, _, box in tiles.grid_boxes(im.width, im.height, rows, cols, per_tile=1)}
    filled = 0
    for card in photo["cards"]:
        if card.get("web") and not redo:
            continue
        card["web"] = detect(tiles.fit(im.crop(boxes[(card["row"], card["col"])]), 1024), key, http)
        number = decide(card["web"])
        if number and not card.get("number"):
            card["number"], card["number_from"] = number, "画像検索"
            filled += 1
    return filled
