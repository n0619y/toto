"""plan (予定一覧) → roster の雛形 (予定だけを埋めたコマ表) を作る.

1枚目の予定文字列 "外来 (AM/PM), web会議 (19時～)" を、3 コマ (AM / PM / NIGHT) の予定に落とす。
当番 (1st / 2nd) はここでは入れない。人が (将来は自動割り当てが) 埋める。

観察した対応 (samples/ の 2026-09 より):

    外来 (AM/PM)          → AM, PM に 外来
    外来 (PM)             → PM に 外来
    外来 (AM), 休暇 (PM)  → AM 外来, PM 休暇
    休暇                  → AM, PM に 休暇 (夜は空き)
    休暇, 平鹿 (PM)       → AM 休暇, PM 平鹿   (無印の休暇は他の予定に譲る)
    男鹿 (AM)             → AM に 男鹿
    男鹿前日              → 夜は当番に入れない (出発のため). コマは空きのまま, コメントに残す
    ○○会議 (16時～)      → PM に 会議   (16 時台は PM 扱い)
    web会議 (19時～)      → NIGHT に Web会議
    空港発 (15時50分)     → PM, NIGHT (移動)
    空港着 (11時25分)     → AM (移動)
    OSCE外部評価者 (佐賀) → 終日 (括弧内が時刻でなければ場所とみなし, ラベルは括弧内)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Roster, SlotSpec
from .parse_plan import DEPT_KEY, Plan

# 表示名の置き換え (元表で使われていた略称). 必要に応じて config で上書き可能.
DEFAULT_ALIASES = {
    "web会議": "Web会議",
    "医療安全管理部担当者会議": "会議",
}

# 「前日」= 翌日朝から出張のため夜は不可、という記法
PREV_DAY_SUFFIX = "前日"


def load_aliases(path: str | None) -> dict[str, str]:
    """略称ファイル (yaml: 予定名 → 表示名) を読む."""
    if not path:
        return {}
    import yaml

    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return {str(k): str(v) for k, v in data.items()}


@dataclass
class ParsedEvent:
    name: str
    qualifier: str | None  # 括弧内
    slots: list[int] = field(default_factory=list)  # 0=AM 1=PM 2=NIGHT
    label: str = ""
    unavailable_night: bool = False
    note_only: bool = False  # "1st不可" のような制約: コマには入れずコメントに残す
    duty: str | None = None  # "night" (当直) / "day" (日直): その人がその時間帯の当番 (1st) を兼務する
    request: str | None = None  # "1st" / "2nd": その日はこの当番に入りたいという指定 (予定表に "1st" と書く)
    priority: int = 1  # 大きいほど優先 (同じコマに複数の予定があるとき)


_AMPM = {
    "AM": [0],
    "PM": [1],
    "AM/PM": [0, 1],
    "PM/AM": [0, 1],
    "午前": [0],
    "午後": [1],
    "午前/午後": [0, 1],
    "終日": [0, 1],
    "夜間": [2],
    "夜": [2],
    "NIGHT": [2],
}


def split_top_level(text: str, separators: str = ",、/") -> list[str]:
    """括弧の外にあるカンマ (と "/") で分割する. "雄勝(AM)/大曲厚生 (PM)" のような書き方にも対応."""
    out, depth, buf = [], 0, ""
    for ch in text:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in separators and depth == 0:
            if buf.strip():
                out.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    # "大学外来 (AM) 日赤 (PM)" / "外来 (AM/PM)　当直" のように、閉じ括弧の後の空白 (全角含む) で区切られた項目も分ける
    split_out: list[str] = []
    for item in out:
        split_out.extend(x.strip() for x in re.split(r"(?<=[)）])[ \u3000]+(?=\S)", item) if x.strip())
    return split_out


def _hour_of(q: str) -> float | None:
    m = re.search(r"(\d{1,2})\s*時\s*(\d{1,2})?\s*分?", q)
    if not m:
        m2 = re.search(r"(\d{1,2}):(\d{2})", q)
        if not m2:
            return None
        return int(m2.group(1)) + int(m2.group(2)) / 60
    return int(m.group(1)) + (int(m.group(2)) / 60 if m.group(2) else 0)


def _slot_of_hour(h: float) -> int:
    if h < 12:
        return 0
    if h < 17:
        return 1
    return 2


def parse_event(item: str, aliases: dict[str, str] | None = None) -> ParsedEvent:
    aliases = {**DEFAULT_ALIASES, **(aliases or {})}
    item = item.strip()
    if item.lower() in ("1st", "2nd", "1st希望", "2nd希望"):  # 当番の希望指定
        ev = ParsedEvent(name=item, qualifier=None, label=item)
        ev.request = item.lower()[:3]
        ev.note_only = True
        return ev
    # "PM:小児救急講義" / "PM小児救急講義" のような接頭辞
    pre = re.match(r"^(AM|PM|午前|午後)[:：]?\s*(?=[^\x00-\x7F])(.+)$", item, re.I)
    if pre:
        name, qual = pre.group(2).strip(), pre.group(1).upper()
        name = re.sub(r"\s*[(（]\s*(AM|PM|午前|午後)\s*[)）]\s*$", "", name, flags=re.I)
    else:
        m = re.match(r"^(.*?)\s*[(（](.*?)[)）]\s*$", item)
        name, qual = (m.group(1).strip(), m.group(2).strip()) if m else (item, None)
    ev = ParsedEvent(name=name, qualifier=qual, label=aliases.get(name, name))

    if name.endswith(PREV_DAY_SUFFIX):
        ev.unavailable_night = True
        ev.slots = []
        return ev
    if "不可" in name or "希望" in name:  # "1st不可", "1st不可(私用)", "当番希望" → 制約として注記のみ
        ev.note_only = True
        ev.slots = []
        return ev

    if qual is None:
        if name.endswith("当直") or name.upper() == "NICU":  # 当直 (または単に NICU) = 夜間
            ev.slots = [2]
            ev.duty = "night"
            if name.upper() == "NICU":
                ev.label = aliases.get("NICU当直", "NICU")
            return ev
        if name.endswith("日直"):  # 日直 = 昼間
            ev.slots = [0, 1]
            ev.duty = "day"
            return ev
        # 無印: 休暇などは昼間 (AM/PM). 他の予定に譲る (優先度低)
        ev.slots = [0, 1]
        ev.priority = 0
        return ev

    q = qual.replace(" ", "").upper()
    if q in _AMPM:
        ev.slots = list(_AMPM[q])
        return ev

    hour = _hour_of(qual)
    if hour is not None:
        start = _slot_of_hour(hour)
        if "～" in qual or "〜" in qual or "~" in qual or "-" in qual:
            # "16時～" のような開始時刻: そのコマのみ (夜にまたがる会議は稀なので広げない)
            ev.slots = [start]
        elif "発" in name:
            ev.slots = list(range(start, 3))  # 出発以降は移動
        elif "着" in name:
            ev.slots = list(range(0, start + 1))  # 到着まで移動
        else:
            ev.slots = [start]
        return ev

    # 括弧内が時刻でも AM/PM でもない → 場所とみなして終日.
    # ラベルは場所 (元表の "OSCE外部評価者 (佐賀)" → "佐賀")。ただし名前が短ければ名前のまま ("私用 (岩手)" → "私用")
    ev.slots = [0, 1, 2]
    if name not in aliases and len(name) > 4:
        ev.label = aliases.get(qual, qual)
    return ev


def events_to_slots(text: str, aliases: dict[str, str] | None = None) -> tuple[list[SlotSpec], list[str]]:
    """予定文字列 → 3 コマの SlotSpec と、コマに落とせなかった注記."""
    slots: list[SlotSpec | None] = [None, None, None]
    prio = [-1, -1, -1]
    notes: list[str] = []
    for item in split_top_level(text):
        if not item:
            continue
        ev = parse_event(item, aliases)
        if ev.unavailable_night:
            notes.append(f"{ev.name} (夜は当番不可)")
            continue
        if ev.note_only:
            notes.append(item if not ev.request else f"{ev.request} 希望")
            continue
        placed = False
        for s in ev.slots:
            if ev.priority > prio[s]:
                slots[s] = SlotSpec(event=ev.label)
                prio[s] = ev.priority
                placed = True
        if not placed and ev.slots:
            notes.append(item)
    return [s or SlotSpec() for s in slots], notes


def merge_next_month(plan: Plan, next_plan: Plan | None, extra_days: int) -> Plan:
    """翌月の先頭 extra_days 日分を day = ndays+1.. として plan に足した新しい Plan を返す."""
    import calendar as _cal

    if not extra_days:
        return plan
    ndays = _cal.monthrange(plan.year, plan.month)[1]
    merged = Plan(plan.year, plan.month, list(plan.members), set(plan.holidays), {d: dict(r) for d, r in plan.days.items()})
    for i in range(1, extra_days + 1):
        if next_plan is not None:
            if i in next_plan.holidays:
                merged.holidays.add(ndays + i)
            row = next_plan.days.get(i)
            if row:
                merged.days[ndays + i] = dict(row)
    return merged


def build_skeleton(
    plan: Plan,
    aliases: dict[str, str] | None = None,
    title: str = "",
    extra_days: int = 0,
) -> tuple[Roster, dict[int, list[str]]]:
    """plan から予定だけを入れた Roster を作る. 戻り値の 2 つ目は日ごとのコメント (元の予定文字列).

    plan に翌月分 (day > ndays) が含まれているときは extra_days を指定する (merge_next_month 参照)。
    """
    roster = Roster(
        year=plan.year,
        month=plan.month,
        members=list(plan.members),
        title=title,
        extra_days=extra_days,
    )
    roster.holidays = {d for d in plan.holidays if roster.date(d).weekday() < 5}
    comments: dict[int, list[str]] = {}
    for day in range(1, roster.last_day + 1):
        row = plan.days.get(day) or {}
        lines: list[str] = []
        for member in plan.members:
            text = row.get(member, "")
            if not text:
                continue
            specs, notes = events_to_slots(text, aliases)
            roster.days.setdefault(day, {})[member] = specs
            note = f"  ※{'; '.join(notes)}" if notes else ""
            lines.append(f"{member}: {text}{note}")
        if row.get(DEPT_KEY):
            lines.append(f"{DEPT_KEY}: {row[DEPT_KEY]}")
        comments[day] = lines
    return roster, comments


def plan_date_is_weekday(plan: Plan, day: int) -> bool:
    import datetime as dt

    return dt.date(plan.year, plan.month, day).weekday() < 5


def skeleton_yaml(roster: Roster, comments: dict[int, list[str]]) -> str:
    """コメント付きの roster.yaml テキストを作る (PyYAML はコメントを出せないので手組み)."""
    out = [
        f"month: {roster.year:04d}-{roster.month:02d}",
        f"title: {roster.title or roster.default_title()}",
        "members: [" + ", ".join(roster.members) + "]",
        "holidays: [" + ", ".join(roster.day_key(d) for d in sorted(roster.holidays)) + "]",
        *([f"extra_days: {roster.extra_days}"] if roster.extra_days else []),
        "# コマの書き方: 'AM, PM, NIGHT' の順. - = 空き, 1st / 2nd = 当番, 予定名 = 予定, 予定名/2nd = 予定しながら当番,",
        "#               1st+補足 = 当番ラベルの下に補足行, × = バツ印",
        "days:",
    ]
    for day in range(1, roster.last_day + 1):
        wd = "月火水木金土日"[roster.date(day).weekday()]
        hol = " 休" if roster.is_holiday(day) else ""
        out.append(f"  {roster.day_key(day)}:  # {roster.day_label(day)} {wd}{hol}")
        for c in comments.get(day, []):
            out.append(f"    # {c}")
        for member in roster.members:
            specs = roster.slots(day, member)
            out.append(f"    {member}: " + ", ".join(s.to_text() for s in specs))
    return "\n".join(out) + "\n"
