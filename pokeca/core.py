"""計算ロジック（外部サービスに依存しない純粋関数）。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


RARITIES = r"(?:SAR|CSR|CHR|SSR|RRR|ACE|BWR|SR|AR|UR|HR|MA|RR|PR|TR|S|A|K|H)"


_NUMBER_PART = r"[0-9A-Z\-]{1,12}"
_NUMBER_SHAPE = re.compile(rf"{_NUMBER_PART}(?:/{_NUMBER_PART}){{1,3}}")
# 文章の中から型番を拾うときの形（例: 096/071, 020/M-P, 110/076/M6/B）。normalize_number と同じ区切りを前提にする
NUMBER_IN_TEXT = r"[0-9A-Za-z\-]{1,12}(?:\s*/\s*[0-9A-Za-z\-]{1,12}){1,3}"


def normalize_number(number) -> str:
    """型番（カード番号）の表記ゆれを吸収する。在庫の側も買取表の側も、型番は必ずここを通す。

    全角 → 半角、大文字、空白なし。区切りは「/」にそろえ（／ ⁄ ∕ ＼ | と、重なった区切り・前後の区切り）、
    ハイフンの仲間（‐ – — − ー など）は「-」にする。区切りの数は変えない（「110/076/M6/B」はそのまま）。
    ゼロ詰めはここでは変えない（表示とキーに使うため）。比べるときは number_match_key を使う。
    """
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(number or "")).upper())
    t = re.sub(r"[\\|⁄∕]", "/", t)
    t = re.sub(r"[‐‑‒–—―−ー]", "-", t)
    return re.sub(r"/{2,}", "/", t).strip("/")


def number_match_key(number) -> str:
    """型番を比べるための形。normalize_number に加えて、数字だけの区切りのゼロ詰めを無視する。

    例: "096/071" と "96/71" は同じ "96/71"。"001/SV-P" は "1/SV-P"。
    """
    parts = normalize_number(number).split("/")
    return "/".join((x.lstrip("0") or "0") if re.fullmatch(r"[0-9]+", x) else x for x in parts)


def number_head(number, parts: int = 2) -> str:
    """型番の先頭の区切り（既定は 2 つ）。「110/076/M6/B」→「110/076」。"""
    return "/".join(normalize_number(number).split("/")[:parts])


def is_card_number(number) -> bool:
    """個別のカードの型番の形か（英数字とハイフンの区切りが 2〜4 個）。まとめ買取の枠名などは False。"""
    return bool(_NUMBER_SHAPE.fullmatch(normalize_number(number)))


def card_key(number: str, name: str) -> str:
    """店ごとの表記ゆれを吸収するカード識別キー。

    例: ("096/071", "ナンジャモ SAR（SV2D）") -> "096/071|ナンジャモ"
    番号だけでは別の弾と重なることがあるので、カード名（レアリティ・括弧書きを除く）を添える。
    番号は normalize_number を通す（在庫の側と買取表の側で同じ関数）。
    """
    norm = lambda s: unicodedata.normalize("NFKC", str(s or "")).upper()
    num = normalize_number(number)
    # 括弧書き（弾の記号・仕様の注記）は除く。ただし言語違いは別のカードなので残す
    nm = re.sub(r"[(\[【](.*?)[)\]】]",
                lambda m: m.group(1) if re.search(r"語|海外|ENGLISH|CHINESE|KOREAN", m.group(1)) else "",
                norm(name))
    nm = nm.replace(num, "") if num else nm
    nm = re.sub(rf"(?<![A-Z0-9]){RARITIES}(?![A-Z0-9])", "", nm)  # 単独のレアリティ表記を除く
    nm = re.sub(r"PSA\s*\d{1,2}", "", nm)
    nm = re.sub(r"[\s・/\-]+", "", nm)
    return f"{num}|{nm}"


def name_key(name: str) -> str:
    """カード名だけの照合に使う形。card_key の名前の部分と同じ正規化（別の正規化を作らない）。"""
    return card_key("", name).split("|", 1)[1]


def rarities_in(name: str) -> set[str]:
    """カード名に単独で付いているレアリティ表記（card_key が取り除くのと同じもの）。括弧書きの中は見ない。"""
    t = re.sub(r"[(\[【].*?[)\]】]", " ", unicodedata.normalize("NFKC", str(name or "")).upper())
    return set(re.findall(rf"(?<![A-Z0-9]){RARITIES}(?![A-Z0-9])", t))


def normalize_grade(text: str) -> str:
    """ "PSA 10" "psa10" "PSA１０" -> "PSA10" / 未鑑定は "RAW" """
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()
    m = re.fullmatch(r"PSA(\d{1,2})", t)
    return f"PSA{int(m.group(1))}" if m else "RAW"


def best_offers(prices: list[dict]) -> dict[tuple[str, str], dict]:
    """(カード, グレード) ごとの最高買取。prices は各店の最新行。"""
    best: dict[tuple[str, str], dict] = {}
    for p in prices:
        k = (p["card_key"], p["grade"])
        if k not in best or p["price"] > best[k]["price"]:
            best[k] = p
    return best


@dataclass
class Costs:
    """1枚あたりの費用（円）。"""

    grading: float
    ship_out: float
    ship_back: float
    import_tax: float
    us_duty: float
    misc: float

    @property
    def total(self) -> float:
        return self.grading + self.ship_out + self.ship_back + self.import_tax + self.us_duty + self.misc


def per_card_costs(cfg: dict) -> Costs:
    c, fx, n = cfg["costs"], float(cfg["usd_jpy"]), float(cfg["costs"]["cards_per_shipment"])
    grading = float(c["psa_fee_usd"]) * fx
    ship_back = float(c["return_shipping_usd"]) * fx / n
    return Costs(
        grading=grading,
        ship_out=float(c["outbound_shipping_jpy"]) / n,
        ship_back=ship_back,
        import_tax=(grading + ship_back) * float(c["import_tax_rate"]),
        us_duty=float(c.get("us_duty_per_shipment_usd", 0)) * fx / n,
        misc=float(c["misc_per_card_jpy"]),
    )


def recommend(card: str, best: dict, cfg: dict, probs: dict | None = None) -> dict | None:
    """未鑑定カード1種の推奨仕入れ上限を計算する。

    期待売値 = Σ 確率(グレード) × そのグレードの最高買取
    推奨上限 = (期待売値 − 費用) ÷ (1 + 目標利益率)
    PSA10 の買取が無いカードは鑑定に出す根拠が無いので None。
    """
    probs = probs or cfg["grade_probabilities"]
    p10 = best.get((card, "PSA10"))
    if not p10:
        return None
    price = lambda g: best.get((card, g), {}).get("price", 0.0)
    raw = price("RAW")
    # PSA9 以下は買取表に無いことが多い。無ければ未鑑定買取 × 係数で控えめに置く。
    v9 = price("PSA9") or raw * float(cfg["fallback"]["psa9_of_raw"])
    v_low = raw * float(cfg["fallback"]["low_of_raw"])
    expected = probs["PSA10"] * p10["price"] + probs["PSA9"] * v9 + probs["LOW"] * v_low
    costs = per_card_costs(cfg).total
    max_buy = (expected - costs) / (1 + float(cfg["target_margin"]))
    return {
        "card_key": card,
        "name": p10.get("name", ""),
        "psa10_price": p10["price"], "psa10_shop": p10["shop"],
        "psa9_value": v9, "raw_price": raw,
        "expected_sale": expected, "costs": costs,
        "max_buy": max(0.0, max_buy // 100 * 100),          # 100円単位に切り下げ
        "breakeven_buy": expected - costs,
        "profit_if_psa10": p10["price"] - costs,             # ここから仕入れ値を引く
        # 未鑑定のまま売るより得か。未鑑定の買取価格が無いカードは比べられないので None
        "worth_grading": (max_buy > raw) if raw else None,
    }


def sell_plan(items: list[dict], best: dict) -> list[dict]:
    """在庫1点ごとに最高値の買取店を選ぶ。"""
    out = []
    for it in items:
        offer = best.get((it["card_key"], it["grade"]))
        out.append({
            **it,
            "shop": offer["shop"] if offer else None,
            "price": offer["price"] if offer else None,
            "profit": (offer["price"] - it["cost_basis"]) if offer else None,
        })
    return out
