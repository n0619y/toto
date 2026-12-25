"""PSA への提出の記録（提出ごとのプラン・枚数・申告額）。

メールからは、請求が来るまでプランが分からず、申告額はどこにも出ない。提出したときに 1 行書いておき、
納期の見張り（watch.py）がメールと突き合わせる。ファイルは CSV（Excel で開いて直してもよい）。
実データなので、リポジトリの外に置く。書式と使い方は pokeca/psa/README.md。
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

COLUMNS = ("提出番号", "提出日", "プラン", "枚数", "申告額(USD)", "メモ")
DEFAULT_PATH = "~/psa-watch/提出の記録.csv"


def _day(text: str) -> date:
    """2030-01-05 のほか、Excel が書き直した 2030/1/5 も読む。"""
    parts = str(text).strip().replace("/", "-").split("-")
    if len(parts) != 3:
        raise ValueError(f"日付は 2030-01-05 の形で書いてください: {text!r}")
    return date(*(int(p) for p in parts))


def _clean(submission, day, plan=None, qty=None, declared_usd=None, note=None) -> dict:
    num = str(submission or "").strip()
    if not num:
        raise ValueError("提出番号がありません")
    blank = lambda v: v is None or str(v).strip() == ""
    rec = {
        "submission": num,
        "date": day if isinstance(day, date) else _day(day),
        "plan": "" if blank(plan) else str(plan).strip(),
        "qty": None if blank(qty) else int(str(qty).strip()),
        "declared_usd": None if blank(declared_usd) else float(str(declared_usd).replace(",", "").strip()),
        "note": "" if blank(note) else str(note).strip(),
    }
    if rec["qty"] is not None and rec["qty"] <= 0:
        raise ValueError(f"枚数は 1 以上にしてください: {rec['qty']}")
    if rec["declared_usd"] is not None and rec["declared_usd"] < 0:
        raise ValueError(f"申告額は 0 以上にしてください: {rec['declared_usd']}")
    return rec


def load(path: str | Path) -> list[dict]:
    """記録を読む。ファイルが無ければ空。同じ提出番号が 2 行あれば、下の行を採る。"""
    p = Path(path).expanduser()
    if not p.exists():
        return []
    out: dict[str, dict] = {}
    with open(p, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS[:2] if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"提出の記録に列がありません: {'、'.join(missing)}（{p}）")
        for no, row in enumerate(reader, 2):
            if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
                continue
            try:
                rec = _clean(row.get("提出番号"), row.get("提出日") or "", row.get("プラン"), row.get("枚数"),
                             row.get("申告額(USD)"), row.get("メモ"))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"提出の記録の {no} 行目を読めません: {exc}") from None
            out[rec["submission"]] = rec
    return sorted(out.values(), key=lambda r: (r["date"], r["submission"]))


def save(path: str | Path, records: list[dict]) -> None:
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    num = lambda v: "" if v is None else (int(v) if float(v) == int(v) else v)
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for r in sorted(records, key=lambda r: (r["date"], r["submission"])):
            w.writerow([r["submission"], r["date"].isoformat(), r["plan"], num(r["qty"]), num(r["declared_usd"]), r["note"]])


def add(path: str | Path, submission, day=None, plan=None, qty=None, declared_usd=None, note=None,
        default_day: date | None = None) -> tuple[dict, bool]:
    """1 件を書く。同じ提出番号がすでにあれば、渡した項目だけを書き換える。戻り値は (記録, 書き換えだったか)。

    day を省くと、新しい記録なら default_day、書き換えなら元の提出日のまま。
    """
    records = {r["submission"]: r for r in load(path)}
    old = records.get(str(submission or "").strip())
    if day is None and not old and default_day is None:
        raise ValueError("提出日がありません")
    new = _clean(submission, day if day is not None else (old["date"] if old else default_day),
                 plan, qty, declared_usd, note)
    if old:
        given = {"plan": plan, "qty": qty, "declared_usd": declared_usd, "note": note}
        new = {**old, "date": new["date"], **{k: new[k] for k, v in given.items() if v is not None}}
    records[new["submission"]] = new
    save(path, list(records.values()))
    return new, old is not None
