"""写真の切り出し。

ショーケースの写真は 1 枚に 20〜30 枚のカードが写っていて、そのまま渡すと 1 枚あたり
200 ピクセルほどしかなく、番号や値札の桁が読めない。行ごと・数枚ごとに切って拡大して渡す。
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

LONG_EDGE = 1568        # 1 枚の画像として渡す長辺の上限
CARDS_PER_TILE = 4      # 1 つの切り出しに入れるカードの枚数（横方向）
MARGIN = 0.04           # 切り出しの外側に付ける余白（写真の傾きで端が切れないように）


@dataclass
class Tile:
    row: int            # 1 始まり。0 は写真全体
    col_from: int       # このタイルに入っている最初の列（1 始まり）
    col_to: int
    image: Image.Image

    @property
    def label(self) -> str:
        if self.row == 0:
            return "写真全体"
        return f"{self.row}行目の左から{self.col_from}〜{self.col_to}枚目"


def load(path: str) -> Image.Image:
    """スマホ写真の回転情報を反映して開く。"""
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def fit(im: Image.Image, long_edge: int = LONG_EDGE) -> Image.Image:
    """長辺を long_edge に合わせる（小さい切り出しは拡大、大きい写真は縮小）。"""
    scale = long_edge / max(im.size)
    if abs(scale - 1) < 0.05:
        return im
    return im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)


def grid_boxes(width: int, height: int, rows: int, cols: int,
               per_tile: int = CARDS_PER_TILE) -> list[tuple[int, int, int, tuple[int, int, int, int]]]:
    """等間隔の格子とみなして、(行, 開始列, 終了列, 切り出し範囲) の一覧を返す。"""
    mx, my = width * MARGIN / 2, height * MARGIN / 2
    out = []
    for r in range(rows):
        top, bottom = height * r / rows - my, height * (r + 1) / rows + my
        for c0 in range(0, cols, per_tile):
            c1 = min(cols, c0 + per_tile)
            left, right = width * c0 / cols - mx, width * c1 / cols + mx
            box = (max(0, round(left)), max(0, round(top)), min(width, round(right)), min(height, round(bottom)))
            out.append((r + 1, c0 + 1, c1, box))
    return out


def split(im: Image.Image, rows: int, cols: int) -> list[Tile]:
    return [Tile(r, a, b, fit(im.crop(box))) for r, a, b, box in grid_boxes(im.width, im.height, rows, cols)]


def to_block(im: Image.Image) -> dict:
    """Claude に渡す画像ブロック（JPEG）。"""
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}
