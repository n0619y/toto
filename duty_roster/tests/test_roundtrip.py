"""samples/ の 2 つの PDF を使った往復テスト.

* 元カレンダー PDF → roster.yaml → PDF 再描画 → 抽出 が元と一致すること
* 予定一覧 PDF が正しく読めること
* 予定文字列 → コマ変換のルール
"""

from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from duty_roster.check import analyze  # noqa: E402
from duty_roster.compare import compare_calendars, compare_roster_to_calendar, roster_from_calendar  # noqa: E402
from duty_roster.extract_calendar import extract_calendar  # noqa: E402
from duty_roster.model import Roster, SlotSpec, build_cells  # noqa: E402
from duty_roster.parse_plan import parse_plan_pdf  # noqa: E402
from duty_roster.render_pdf import render_pdf  # noqa: E402
from duty_roster.render_xlsx import save_xlsx  # noqa: E402
from duty_roster.skeleton import build_skeleton, events_to_slots, split_top_level  # noqa: E402

CAL = os.path.join(ROOT, "samples", "Sep_2026_1_calendar.pdf")
PLAN = os.path.join(ROOT, "samples", "Schedule_202609_plan.pdf")
ROSTER = os.path.join(ROOT, "data", "2026-09", "roster.yaml")


def test_extract_original_calendar():
    cal = extract_calendar(CAL)
    assert cal.members == ["豊野", "仲本", "佐々木"]
    assert cal.title == "Schedule for September 2026 (Cardiology)"
    assert [s.color for s in cal.slots[(1, "佐々木")]] == ["Y", "Y", "Y"]
    assert [s.label for s in cal.slots[(4, "豊野")]] == ["休暇", "佐賀", "佐賀"]
    assert cal.slots[(30, "豊野")][0].cross is True
    assert cal.slots[(9, "豊野")][2].lines == ("1st", "(19時～)")


def test_roster_yaml_matches_original():
    roster = Roster.load(ROSTER)
    assert compare_roster_to_calendar(roster, extract_calendar(CAL)) == []


def test_roster_from_calendar_roundtrip(tmp_path):
    cal = extract_calendar(CAL)
    roster = roster_from_calendar(cal, 2026, 9)
    assert roster.holidays == {21, 22, 23}
    path = tmp_path / "r.yaml"
    roster.save(str(path))
    assert compare_roster_to_calendar(Roster.load(str(path)), cal) == []


def test_render_pdf_reproduces_original(tmp_path):
    roster = Roster.load(ROSTER)
    pdf = render_pdf(roster, str(tmp_path / "out.pdf"))
    diffs = compare_calendars(extract_calendar(CAL), extract_calendar(pdf))
    assert diffs == []


def test_render_xlsx(tmp_path):
    from openpyxl import load_workbook

    roster = Roster.load(ROSTER)
    path = save_xlsx(roster, str(tmp_path / "out.xlsx"))
    ws = load_workbook(path).active
    assert ws["B1"].value == "Schedule for September 2026 (Cardiology)"
    assert ws["A3"].value == "時刻"
    # 1 日 (火) の佐々木 = 1st 終日 → E..G 結合, 黄色
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert "E7:G7" in merged
    assert ws["E7"].fill.start_color.rgb.endswith("FFFF00")


def test_build_cells_merging():
    roster = Roster(2026, 9, ["A"])
    roster.days[1] = {"A": [SlotSpec.parse(s) for s in ("外来", "外来", "-")]}
    roster.days[2] = {"A": [SlotSpec.parse(s) for s in ("外来", "1st", "1st")]}
    cells = [c for c in build_cells(roster) if c.lines]
    # 1 日 AM+PM の外来 は結合. 2 日 AM の外来は 1 日夜 (空き) で切れる
    spans = {(c.start, c.end, c.text) for c in cells}
    assert (3, 4, "外来") in spans
    assert (6, 6, "外来") in spans
    assert (7, 8, "1st") in spans


def test_slotspec_syntax():
    assert SlotSpec.parse("外来/2nd") == SlotSpec(role="2nd", event="外来")
    assert SlotSpec.parse("1st+一般外来当番").label_lines() == ("1st", "一般外来当番")
    assert SlotSpec.parse("×").cross is True
    assert SlotSpec.parse("-").is_free
    assert SlotSpec.parse("NICU/1st").color(False) == "FFFF00"
    assert SlotSpec.parse("休暇").color(True) == "B1A0C7"
    assert SlotSpec.parse("-").color(True) == "92CDDC"


def test_parse_plan_pdf():
    plan = parse_plan_pdf(PLAN, 2026, 9)
    assert plan.members == ["豊野", "仲本", "佐々木"]
    assert plan.holidays == {5, 6, 12, 13, 19, 20, 21, 22, 23, 26, 27}
    assert plan.days[1]["豊野"] == "外来 (AM/PM), web会議 (19時～)"
    assert plan.days[1]["dept"] == "一般定期健康診断"
    assert plan.days[2]["dept"] == "Cath ? (心室中隔欠損, 乳児), 一般定期健康診断"
    assert plan.days[16]["仲本"] == "市立秋田 (PM), 男鹿前日"
    assert plan.days[24]["豊野"] == "外来 (AM/PM), 附属病院運営会議 (15時30分～)"
    assert plan.days[11]["dept"] == "運動負荷心筋核医学検査 1名"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("外来 (AM/PM), web会議 (19時～)", ["外来", "外来", "Web会議"]),
        ("外来 (PM)", ["-", "外来", "-"]),
        ("外来 (AM), 休暇 (PM)", ["外来", "休暇", "-"]),
        ("休暇", ["休暇", "休暇", "-"]),
        ("休暇, 平鹿 (PM)", ["休暇", "平鹿", "-"]),
        ("男鹿 (AM)", ["男鹿", "-", "-"]),
        ("男鹿前日", ["-", "-", "-"]),
        ("医療安全管理部担当者会議 (16時～)", ["-", "会議", "-"]),
        ("休暇, 空港発 (15時50分)", ["休暇", "空港発", "空港発"]),
        ("空港着 (11時25分)", ["空港着", "-", "-"]),
        ("OSCE外部評価者 (佐賀)", ["佐賀", "佐賀", "佐賀"]),
        ("市立秋田 (PM), 男鹿前日", ["-", "市立秋田", "-"]),
    ],
)
def test_events_to_slots(text, expected):
    specs, _ = events_to_slots(text)
    assert [s.to_text() for s in specs] == expected


def test_split_top_level():
    assert split_top_level("Cath ? (心室中隔欠損, 乳児), 一般定期健康診断") == ["Cath ? (心室中隔欠損, 乳児)", "一般定期健康診断"]


def test_skeleton_matches_plan_events():
    plan = parse_plan_pdf(PLAN, 2026, 9)
    roster, comments = build_skeleton(plan)
    assert roster.holidays == {21, 22, 23}
    assert [s.to_text() for s in roster.slots(9, "豊野")] == ["休暇", "平鹿", "-"]
    assert "仲本: 男鹿前日  ※男鹿前日 (夜は当番不可)" in comments[9]


def test_check_original_has_one_first_per_slot():
    st = analyze(Roster.load(ROSTER))
    assert st.warnings == []


def test_plan_template_roundtrip(tmp_path):
    from duty_roster.parse_plan import Plan, load_plan
    from duty_roster.plan_template import make_plan_template
    from openpyxl import load_workbook

    example = Plan.load(os.path.join(ROOT, "data", "2026-09", "plan.yaml"))
    path = make_plan_template(str(tmp_path / "t.xlsx"), "2026-10", "2027-03", example.members, example)
    wb = load_workbook(path)
    assert wb.sheetnames == ["使い方", "2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02", "2027-03"]
    # 記入例シートは plan.yaml と同じ内容に読み戻せる
    assert load_plan(path, 2026, 9).to_dict() == example.to_dict()
    # 祝日: 10/12 スポーツの日, 11/3, 11/23, 12/29-31, 1/1-3, 1/11, 2/11, 2/23, 3/21-22
    assert load_plan(path, 2026, 10).holidays == {3, 4, 10, 11, 12, 17, 18, 24, 25, 31}
    assert {3, 23} <= load_plan(path, 2026, 11).holidays
    assert {29, 30, 31} <= load_plan(path, 2026, 12).holidays
    assert {1, 2, 3, 11} <= load_plan(path, 2027, 1).holidays
    assert {11, 23} <= load_plan(path, 2027, 2).holidays
    assert {21, 22} <= load_plan(path, 2027, 3).holidays
    ws = wb["2026-10"]
    assert ws["B1"].value == "豊野" and ws["A2"].value == 1 and ws["A32"].value == 31 and ws["E1"].value is None


def test_recurring_expansion():
    import datetime as dt

    from duty_roster.plan_template import holiday_name
    from duty_roster.recurring import Recurring, expand, skipped_on_holidays

    rec = Recurring.load(os.path.join(ROOT, "data", "recurring.yaml"))
    assert rec.members == ["岡﨑", "仲本", "佐々木"]

    def hol(d: dt.date) -> bool:
        return holiday_name(d) is not None

    oct_ = expand(rec, 2026, 10, hol)
    # 偶数月の第二水曜 (10/14) はカテーテル無し, 第一水曜 (10/7) はあり
    assert oct_[7] == {"岡﨑": "心臓カテーテル (AM), センター業務 (PM)", "仲本": "心臓カテーテル (AM)", "佐々木": "心臓カテーテル (AM)"}
    assert oct_[14] == {"岡﨑": "センター業務 (AM), 日赤 (PM)", "仲本": "能代厚生 (PM)"}
    # 第三月曜 (10/19) 検査, 岡﨑は平日既定でセンター業務
    assert oct_[19] == {"岡﨑": "センター業務", "仲本": "検査 (AM)", "佐々木": "検査 (AM)"}
    # 第三金曜 (10/16) 佐々木 夜間 市立救急
    assert oct_[16]["佐々木"] == "市立救急 (夜間)"
    # 祝日 (10/12 スポーツの日) には入れない
    assert 12 not in oct_
    assert (12, "佐々木", "大森 (AM)") in skipped_on_holidays(rec, 2026, 10, hol)
    # 奇数月 (11 月) の第二水曜 (11/11) はカテーテルあり, 仲本 第一金曜は由利組合
    nov = expand(rec, 2026, 11, hol)
    assert nov[11]["仲本"] == "心臓カテーテル (AM)"
    assert nov[6]["仲本"] == "由利組合 (PM)"
    assert nov[10]["仲本"] == "外来 (AM/PM)"


def test_long_event_split_per_day():
    roster = Roster(2026, 10, ["A"])
    for d in range(12, 19):  # 12 (月) 〜 18 (日) 終日 夏季休暇
        roster.days[d] = {"A": [SlotSpec.parse("夏季休暇")] * 3}
    roster.days[10] = {"A": [SlotSpec.parse("仙台")] * 3}  # 10 (土), 11 (日) は 2 日分なので 1 セル
    roster.days[11] = {"A": [SlotSpec.parse("仙台")] * 3}
    spans = {(c.week_index, c.start, c.end, c.text) for c in build_cells(roster) if c.lines}
    assert (1, 15, 20, "仙台") in spans
    assert all((2, di * 3, di * 3 + 2, "夏季休暇") in spans for di in range(7))


@pytest.mark.parametrize(
    "text, expected, note",
    [
        ("大学外来 (AM) 日赤 (PM)", ["大学外来", "日赤", "-"], []),
        ("外来 (AM/PM)　当直", ["外来", "外来", "当直"], []),
        ("センター業務 (PM)　県医師会病院訪問＠大学病院", ["県医師会病院訪問＠大学病院", "センター業務", "-"], []),
        ("心臓カテーテル (AM), 1st不可 ", ["心臓カテーテル", "-", "-"], ["1st不可"]),
        ("1st不可(私用)", ["-", "-", "-"], ["1st不可(私用)"]),
        ("日直", ["日直", "日直", "-"], []),
        ("休み", ["休み", "休み", "-"], []),
    ],
)
def test_events_to_slots_november_notation(text, expected, note):
    specs, notes = events_to_slots(text)
    assert [s.to_text() for s in specs] == expected
    assert notes == note


def test_assign_matches_reference_mostly():
    """11 月の完成版 (手作業) と自動割り当ての 1st が概ね一致する."""
    from duty_roster.assign import assign
    from duty_roster.parse_plan import load_plan
    from duty_roster.skeleton import load_aliases

    xlsx = os.path.join(ROOT, "data", "予定一覧_最新.xlsx")
    plan = load_plan(xlsx, 2026, 11)
    aliases = load_aliases(os.path.join(ROOT, "data", "aliases.yaml"))
    skeleton, _ = build_skeleton(plan, aliases)
    roster, report = assign(plan, skeleton, ["仲本", "佐々木"], aliases)
    ref = Roster.load(os.path.join(ROOT, "data", "2026-11", "roster_final.yaml"))
    same = sum(
        1
        for d in range(1, 31)
        for s in range(3)
        if [m for m in roster.members if roster.slots(d, m)[s].role == "1st"] == [m for m in ref.members if ref.slots(d, m)[s].role == "1st"]
    )
    assert same >= 68
    assert report.blanks == []
    # 当直の人は終日 1st、夜は当直名付き
    assert [s.to_text() for s in roster.slots(12, "仲本")] == ["1st", "1st", "当直/1st"]
    # 岡﨑には当番を付けない
    assert all(s.role is None for d in range(1, 31) for s in roster.slots(d, "岡﨑"))


def test_assign_december_with_january_days():
    from duty_roster.assign import assign
    from duty_roster.parse_plan import load_plan
    from duty_roster.skeleton import load_aliases, merge_next_month

    xlsx = os.path.join(ROOT, "data", "予定一覧_最新.xlsx")
    plan = merge_next_month(load_plan(xlsx, 2026, 12), load_plan(xlsx, 2027, 1), 3)
    aliases = load_aliases(os.path.join(ROOT, "data", "aliases.yaml"))
    skeleton, _ = build_skeleton(plan, aliases, extra_days=3)
    roster, report = assign(plan, skeleton, ["仲本", "佐々木"], aliases)
    assert roster.last_day == 34 and roster.day_label(34) == "1/3"
    assert all(roster.is_holiday(d) for d in (29, 30, 31, 32, 33, 34))
    assert report.blanks == []
    from duty_roster.assign import tally

    t = tally(roster, ["仲本", "佐々木"])
    assert abs(t["仲本"]["weighted"] - t["佐々木"]["weighted"]) <= 4.0
    # 1/1〜1/3 は仲本が休みなので佐々木が 1st
    assert [s.role for s in roster.slots(32, "佐々木")] == ["1st", "1st", "1st"]
    # 12/8: 仲本は外来 (AM/PM) + 小児科当直 → 夜は 小児科/1st
    assert roster.slots(8, "仲本")[2].to_text() == "小児科/1st"
    assert analyze(roster).warnings == []
