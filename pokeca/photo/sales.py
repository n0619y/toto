"""カードごとの PSA10 の成約（日付と金額）を取得する。

取得元は Scrydex の公式 API（https://scrydex.com）。eBay などの海外の成約（主にドル建て）が返る。
国内のスニーカーダンク・メルカリ・magi は、規約で自動取得を禁じているので使わない。

★ このファイルの Scrydex の呼び出しは、2026-12 に検索結果の要約から組み立てたもので、
  公式ドキュメントの原文との照合も、実際の呼び出しもまだしていない（キーが無く、接続先も未許可）。
  項目名が違っていたら FIELDS と PARAMS を直す。

必要な環境変数: SCRYDEX_API_KEY, SCRYDEX_TEAM_ID
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from datetime import date, datetime

import requests

BASE = "https://api.scrydex.com/pokemon/v1"
DELAY_SECONDS = 0.5
# 応答の項目名（未照合）。別名を並べておき、最初に見つかったものを使う
FIELDS = {
    "date": ("sold_at", "soldAt", "date"),
    "price": ("price", "sold_price"),
    "currency": ("currency",),
    "title": ("title", "name"),
    "url": ("url", "link"),
    "source": ("source",),
}
PARAMS = {"company": "PSA", "grade": "10", "page_size": 20}


def _norm(s) -> str:
    return re.sub(r"[\s・\-!！?？']+", "", unicodedata.normalize("NFKC", str(s or ""))).upper()


def _pick(d: dict, key: str):
    return next((d[k] for k in FIELDS[key] if d.get(k) not in (None, "")), None)


def parse_date(text) -> str:
    """ "2026/11/30" "2026-11-30T12:00:00Z" → "2026-11-30"。読めなければ空文字。"""
    m = re.match(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", str(text or ""))
    return date(int(m[1]), int(m[2]), int(m[3])).isoformat() if m else ""


def parse_listings(payload) -> list[dict]:
    """listings の応答 → 成約の一覧（新しい順）。PSA10 以外が混ざっていたら除く。"""
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        company, grade = str(r.get("company", "PSA")).upper(), str(r.get("grade", "10"))
        if company != "PSA" or grade.strip() not in ("10", "10.0"):
            continue
        try:
            price = float(str(_pick(r, "price")).replace(",", ""))
        except (TypeError, ValueError):
            continue
        out.append({"date": parse_date(_pick(r, "date")), "price": price,
                    "currency": str(_pick(r, "currency") or "USD").upper(),
                    "title": str(_pick(r, "title") or ""), "url": str(_pick(r, "url") or ""),
                    "source": str(_pick(r, "source") or "")})
    return sorted(out, key=lambda s: s["date"], reverse=True)


def choose(card: dict, candidates: list[dict]) -> tuple[dict | None, str]:
    """検索で出た候補から、写真のカードと同じものを選ぶ。1 つに絞れなければ選ばない。

    番号が読めていれば番号で決める。読めていなければ、名前と HP が合う候補が 1 つだけのときに限り採用する。
    （同じ名前のカードは弾ごとに何種類もあり、取り違えると別のカードの値段が並んでしまう）
    """
    name = _norm(card.get("name"))
    same = [c for c in candidates if _norm(c.get("name")) == name] or candidates
    num = _norm(card.get("number")).split("/")[0].lstrip("0")
    if num:
        hit = [c for c in same if _norm(c.get("number") or c.get("printed_number")).split("/")[0].lstrip("0") == num]
        if len(hit) == 1:
            return hit[0], "番号で一致"
        if hit:
            same = hit
    hp = str(card.get("hp") or "")
    if hp:
        by_hp = [c for c in same if str(c.get("hp") or "") == hp]
        same = by_hp or same
    if len(same) == 1:
        return same[0], "名前と HP で一致（番号は未確認）"
    return None, f"候補が {len(same)} 件あり、絞れません" if same else "該当するカードが見つかりません"


class Scrydex:
    def __init__(self, key: str | None = None, team: str | None = None, session=None):
        self.key = key or os.getenv("SCRYDEX_API_KEY", "")
        self.team = team or os.getenv("SCRYDEX_TEAM_ID", "")
        if not (self.key and self.team):
            raise RuntimeError("SCRYDEX_API_KEY と SCRYDEX_TEAM_ID が未設定です（scrydex.com で発行）")
        self.http = session or requests.Session()

    def _get(self, path: str, **params):
        time.sleep(DELAY_SECONDS)
        r = self.http.get(BASE + path, params=params, timeout=30,
                          headers={"X-Api-Key": self.key, "X-Team-ID": self.team})
        r.raise_for_status()
        return r.json()

    def search(self, card: dict) -> list[dict]:
        lang = "/ja" if card.get("language") == "日本語" else ""
        name = card["name"] if lang else (card.get("name_en") or card["name"])
        res = self._get(f"{lang}/cards", q=f'name:"{name}"', page_size=50)
        return res.get("data", []) if isinstance(res, dict) else res

    def listings(self, card_id: str) -> list[dict]:
        return parse_listings(self._get(f"/cards/{card_id}/listings", **PARAMS))


def fetch(cards: list[dict], source, known: dict | None = None, limit: int = 5) -> dict:
    """cards の各カードの成約を取得する。返り値: {カードID: {"match":…, "sales":[…]}}

    known に結果が入っているカードは取り直さない（途中で止まっても続きから再開できる）。
    カードに "source_id" があれば検索せずにそれを使う（人が確認して書き足す用）。
    同じカードが複数枚あるときは 1 回だけ取得して使い回す。
    """
    out = dict(known or {})
    cache: dict[tuple, dict] = {}
    for card in cards:
        if card["id"] in out and out[card["id"]].get("sales") is not None:
            continue
        key = (card.get("source_id") or "", _norm(card["name"]), card.get("language"), card.get("number"), card.get("hp"),
               tuple(card.get("features") or ()))
        if key not in cache:
            try:
                if card.get("source_id"):
                    hit, why, cands = {"id": card["source_id"]}, "手入力の ID", []
                else:
                    cands = source.search(card)
                    hit, why = choose(card, cands)
                cache[key] = {
                    "match": why, "source_id": hit["id"] if hit else "",
                    "matched_name": (hit or {}).get("name", ""),
                    "candidates": [] if hit else [
                        {"id": c.get("id"), "name": c.get("name"), "number": c.get("number") or c.get("printed_number"),
                         "set": (c.get("expansion") or c.get("set") or {}).get("name", "")} for c in cands[:20]],
                    "sales": source.listings(hit["id"])[:limit] if hit else None,
                    "fetched_at": datetime.now().isoformat(timespec="seconds"),
                }
            except requests.RequestException as exc:
                cache[key] = {"match": f"取得に失敗: {exc}", "source_id": "", "candidates": [], "sales": None}
        out[card["id"]] = cache[key]
    return out
