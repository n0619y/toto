"""写真 → カードの一覧（Claude の画像読み取り）。

2 回に分けて聞く。
  1 回目: 写真全体を見せて、カードが何行×何列に並んでいるかを聞く。
  2 回目: 行ごとに切って拡大した画像を見せて、1 枚ずつ読ませる。
ANTHROPIC_API_KEY が必要（.env に書く）。
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from . import tiles

log = logging.getLogger("pokeca")

MODEL = "claude-opus-5-5"
# このモデルが安全上の理由で応答を断ったとき、API 側で別のモデルに回して続ける設定
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Layout(BaseModel):
    rows: int = Field(description="カードの行数")
    cols: int = Field(description="1行あたりのカードの枚数（行で違うときは最大）")
    is_grid: bool = Field(description="カードが行と列にそろって並んでいれば true")


class Card(BaseModel):
    row: int = Field(description="上から何行目か（1始まり）")
    col: int = Field(description="左から何枚目か（1始まり）")
    name: str = Field(description="カードに印刷されている名前そのまま。例: ポケパークのラティオス / リザードンex / Mewtwo")
    language: Literal["日本語", "英語", "その他"]
    kind: Literal["ポケモン", "トレーナーズ", "エネルギー", "不明"]
    hp: str = Field(description="HP の数字。読めない・無いときは空文字")
    level: str = Field(description="名前の横の LV. の数字。無いときは空文字")
    attacks: list[str] = Field(description="読めたワザ・特性・ポケパワーの名前")
    number: str = Field(description="カード下部に印刷された番号そのまま。例: 211/SM-P, 134/108。読めないときは空文字。推測で埋めない")
    era: str = Field(description="カード枠の世代。例: 旧裏, e, ADV, PCG, DP, DPt, LEGEND, BW, XY, SM, S, SV, MEGA, 英語旧裏")
    features: list[str] = Field(description="見分ける手がかり。例: プロモマーク, 1ED, キラ, 金色, 全面イラスト, スタンプ『超克の時空へ』, サイン風の印字")
    set_guess: str = Field(description="収録弾・配布元の推定。分からなければ空文字")
    name_en: str = Field(description="海外の成約を探すための英語名。例: Pikachu, Charizard ex")
    sticker_price: int | None = Field(description="カードに貼られた値札の金額（円）。値札が無い・読めないときは null")
    sticker_text: str = Field(description="値札に見えた数字そのまま（桁の区切りや空白も含めて）")
    confidence: Literal["高", "中", "低"] = Field(description="カードの特定にどれだけ自信があるか")
    note: str = Field(description="光の反射で読めない、値札が重なっている、など確認が必要な点。無ければ空文字")


class Cards(BaseModel):
    cards: list[Card]


SYSTEM = """あなたはポケモンカードの鑑定前の仕分け係です。カードショップのショーケースや、
机に並べたカードの写真から、写っているカードを 1 枚ずつ正確に一覧にします。

- 印刷されている文字を読むことを優先し、読めない項目は空文字にする。番号や金額を推測で埋めない。
- 値札は「税込価格」の下に数字が印字されている。先頭の 1 桁だけ枠が分かれていることがある
  （例:「3 00000」は 300000 円）。桁数を数え直してから金額にする。
- 同じカードが複数枚あっても、1 枚ずつ別の行にする。
- カードの世代は枠のデザインで見分ける（黄色い枠で左右に帯がある= e、銀枠で LV. 表記= DP など）。
- 収録弾は、番号・スタンプ・プロモマークなど根拠があるときだけ書く。"""


def _client():
    try:
        import anthropic
    except ImportError as exc:
        raise RuntimeError("anthropic パッケージが必要です: pip install -r requirements.txt") from exc
    return anthropic.Anthropic()


def _ask(client, content: list[dict], schema, effort: str):
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=64000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        output_config={"effort": effort},
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_format=schema,
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason != "end_turn" or msg.parsed_output is None:
        raise RuntimeError(f"読み取りが完了しませんでした (stop_reason={msg.stop_reason})")
    return msg.parsed_output


def read_layout(client, im) -> Layout:
    return _ask(client, [tiles.to_block(tiles.fit(im)),
                         {"type": "text", "text": "この写真にカードは何行×何列で並んでいますか。"}],
                Layout, "low")


def read_photo(path: str, client=None, rows: int | None = None, cols: int | None = None) -> list[dict]:
    """写真 1 枚を読み、カードの辞書の一覧を返す（row, col の順）。"""
    client = client or _client()
    im = tiles.load(path)
    if not (rows and cols):
        lay = read_layout(client, im)
        rows, cols = lay.rows, lay.cols
        if not lay.is_grid:
            log.warning("%s: カードが格子状に並んでいません。読み落としが増えるかもしれません", path)
    log.info("%s: %d行×%d列として読みます", path, rows, cols)

    content: list[dict] = [{"type": "text", "text": "写真全体:"}, tiles.to_block(tiles.fit(im))]
    for t in tiles.split(im, rows, cols):
        content += [{"type": "text", "text": f"拡大（{t.label}。端に隣のカードが少し写り込みます）:"},
                    tiles.to_block(t.image)]
    content.append({"type": "text", "text":
                    f"この写真には {rows}行×{cols}列でカードが並んでいます。拡大画像を使って 1 枚ずつ読み、"
                    "写っているカードをすべて、上の行から・左から順に一覧にしてください。"
                    "空いている場所は飛ばしてください。"})
    cards = _ask(client, content, Cards, "high").cards
    return [c.model_dump() for c in sorted(cards, key=lambda c: (c.row, c.col))]
