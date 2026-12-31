"""PSA の納期の見張り。イベントはすべて作り物（提出番号・金額・日付とも実在しない）。"""
import csv
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from pokeca.__main__ import main
from pokeca.psa import watch

ROOT = Path(__file__).resolve().parents[1]
# テストは設定ファイルの値に依存させない
CFG = {"plans_usd": {"Value": 40.0, "Priority": 80.0}, "plan_tolerance_usd": 1.0, "recent_n": 10,
       "min_samples": 3, "threshold_days": 7}
TODAY = date(2030, 6, 1)


def ev(day, type_, sub=None, **kw):
    return json.dumps({"at": day if "T" in day or len(day) == 10 else day, "type": type_, "submission": sub, **kw})


def flow(sub, received, days, qty=10, unit=40.0, order=None):
    """到着 → 注文受付 → グレード確定 → 請求 → 返送 の通常の流れ。"""
    r = date.fromisoformat(received)
    at = lambda n: (r + timedelta(days=n)).isoformat()
    return [ev(at(0), "received", sub), ev(at(2), "order_received", sub, order=order or f"9{sub}", qty=qty),
            ev(at(days - 5), "grades_ready", sub), ev(at(days - 3), "invoice", sub, amount_usd=round(qty * unit, 2)),
            ev(at(days), "shipped", sub, tracking=f"T{sub}")]


def build(lines, cfg=CFG):
    return watch.build_submissions(watch.parse_events(lines), cfg)


def by(rows):
    return {r["submission"]: r for r in rows}


def test_shipped_config_is_valid():
    cfg = yaml.safe_load((ROOT / "config" / "pokeca.yaml").read_text(encoding="utf-8"))["psa_watch"]
    s = watch.settings(cfg)
    assert set(s["plans_usd"]) == {"Bulk", "Value", "Standard", "Priority", "Express"}
    assert s["recent_n"] == 10 and s["threshold_days"] == 7 and s["ship_overdue_days"] == 14
    assert set(cfg) <= set(watch.DEFAULTS)          # 設定の項目名の打ち間違いに気づけるように


def test_normal_flow():
    r = by(build(flow("1001", "2030-01-10", 30, qty=10, unit=40.0)))["1001"]
    assert (r["received"], r["order_received"], r["graded"], r["billed"], r["shipped"]) == (
        date(2030, 1, 10), date(2030, 1, 12), date(2030, 2, 4), date(2030, 2, 6), date(2030, 2, 9))
    assert (r["state"], r["days"], r["qty"], r["amount_usd"], r["unit_usd"], r["plan"]) == (
        "返送済み", 30, 10, 400.0, 40.0, "Value")
    assert r["orders"] == ["91001"] and r["tracking"] == "T1001" and not r["received_substituted"]
    row = watch.submission_rows([r])[0]
    assert row["受領日"] == "2030-01-10" and row["受領→返送の日数"] == 30 and row["プラン(単価からの推定)"] == "Value"


def test_states_follow_the_latest_stage():
    rows = by(build([
        ev("2030-05-01", "order_received", "A", qty=5),                                      # 到着メールなし
        ev("2030-05-01", "received", "B"),
        ev("2030-05-01", "received", "C"), ev("2030-05-05", "research_id", "C"),
        ev("2030-05-01", "received", "D"), ev("2030-05-09", "grades_ready", "D"),
        ev("2030-05-20", "invoice", "E", amount_usd=10),                                     # 請求だけ見つかった
    ]))
    assert [rows[k]["state"] for k in "ABCDE"] == ["処理中", "処理中", "Research & ID", "グレード確定", "受領前"]
    assert rows["E"]["received"] is None and rows["E"]["plan"] == ""


def test_utc_time_becomes_local_date_and_duplicates_collapse():
    line = ev("2030-01-10T16:30:00Z", "received", "1")          # 日本時間では翌日の 1:30
    evs = watch.parse_events([line, line, "", "# コメント"])
    assert len(evs) == 1 and evs[0]["day"] == date(2030, 1, 11)
    assert watch.parse_events([line], "UTC")[0]["day"] == date(2030, 1, 10)
    with pytest.raises(ValueError, match="2 行目"):
        watch.parse_events([line, ev("2030-01-10", "unknown_type", "1")])
    with pytest.raises(ValueError, match="1 行目"):
        watch.parse_events(['{"type": "received"}'])


def test_missing_arrival_mail_uses_order_date_and_stays_out_of_stats():
    lines = flow("1", "2030-01-01", 20) + flow("2", "2030-01-01", 30) + flow("3", "2030-01-01", 40)
    lines += [ev("2030-01-05", "order_received", "4", qty=3), ev("2030-01-15", "shipped", "4")]
    subs = build(lines)
    r = by(subs)["4"]
    assert r["received"] == date(2030, 1, 5) and r["received_substituted"] and r["days"] == 10
    assert "代用" in r["notes"][0] and watch.submission_rows([r])[0]["受領日は代用"] == "代用"
    t = watch.turnaround(subs)
    assert t["total"] == 3 and t["excluded"] == 1 and t["recent"]["min"] == 20      # 10 日の提出は入らない


def test_vault_is_separate_from_returned_and_not_forecast():
    lines = [x for i, d in enumerate((20, 30, 40)) for x in flow(str(i), "2030-01-01", d)]
    lines += [ev("2030-05-01", "received", "V"), ev("2030-05-20", "grades_ready", "V"), ev("2030-05-22", "vault", "V"),
              ev("2030-04-01", "received", "W"), ev("2030-04-20", "vault", "W"), ev("2030-04-25", "shipped", "W"),
              ev("2030-05-10", "received", "P")]
    subs = build(lines)
    rows = by(subs)
    assert rows["V"]["state"] == "Vault保管" and rows["V"]["vault"] == date(2030, 5, 22) and rows["V"]["days"] is None
    assert rows["W"]["state"] == "返送済み" and rows["W"]["vault"] == date(2030, 4, 20) and rows["W"]["days"] == 24
    t = watch.turnaround(subs)
    fc = watch.forecast(subs, t["recent"], TODAY)
    assert [f["submission"] for f in fc] == ["P"]                                    # Vault 保管は見込みに出さない
    assert not [a for a in watch.anomalies(subs, watch.parse_events(lines), t["recent"], TODAY, CFG)
                if a["submission"] == "V"]                                           # Vault 入りは「通知なし」ではない


def test_split_orders():
    lines = [
        ev("2030-03-01", "received", "100"),
        ev("2030-03-03", "order_received", "100", order="A1", qty=10),
        ev("2030-03-04", "order_received", "100", order="A2", qty=4),        # 1 つの提出に注文番号が 2 つ
        ev("2030-03-20", "invoice", "100", amount_usd=560.0),
        ev("2030-03-10", "research_id", "101", parent="100"),                # 分かれてできた提出。到着も注文受付も無い
        ev("2030-03-30", "shipped", "101"),
    ]
    rows = by(build(lines))
    a, b = rows["100"], rows["101"]
    assert a["orders"] == ["A1", "A2"] and a["qty"] == 14 and a["unit_usd"] == 40.0 and a["plan"] == "Value"
    assert any("分割注文" in n for n in a["notes"])
    assert b["received"] == date(2030, 3, 1) and not b["received_substituted"] and b["days"] == 29
    assert "100" in b["notes"][0] and b["qty"] is None


def test_plan_guess_and_amounts():
    assert watch.guess_plan(79.99, {"Value": 39.99, "Priority": 79.99}, 1.0) == "Priority"
    assert watch.guess_plan(55.0, {"Value": 39.99, "Priority": 79.99}, 1.0) == "不明"
    assert watch.guess_plan(None, {"Value": 39.99}, 1.0) == ""
    # 請求と領収の両方があっても二重に数えない。請求が 2 通なら足す。領収だけならそれを使う
    rows = by(build([
        ev("2030-01-01", "order_received", "1", qty=2), ev("2030-01-20", "invoice", "1", amount_usd=80),
        ev("2030-01-21", "receipt", "1", amount_usd=80),
        ev("2030-01-01", "order_received", "2", qty=2), ev("2030-01-20", "invoice", "2", amount_usd=80),
        ev("2030-01-25", "invoice", "2", amount_usd=80),
        ev("2030-01-01", "order_received", "3", qty=2), ev("2030-01-22", "receipt", "3", amount_usd=160),
    ]))
    assert [rows[k]["amount_usd"] for k in "123"] == [80.0, 160.0, 160.0]
    assert [rows[k]["plan"] for k in "123"] == ["Value", "Priority", "Priority"]
    assert rows["3"]["billed"] == date(2030, 1, 22)


def test_turnaround_by_month_and_recent_quartiles():
    assert watch.percentile([10, 20, 30, 40], .5) == 25 and watch.percentile([10, 20, 30, 40], .25) == 17.5
    assert watch.percentile([7], .75) == 7
    lines = []
    for i, (rec, d) in enumerate([("2030-01-05", 60), ("2030-01-20", 50), ("2030-01-25", 40),
                                  ("2030-02-10", 30), ("2030-02-15", 20), ("2030-03-01", 10)]):
        lines += flow(str(i), rec, d)
    subs = build(lines)
    t = watch.turnaround(subs, recent_n=10)
    assert t["months"] == [{"month": "2030-01", "n": 3, "median": 50, "min": 40, "max": 60},
                           {"month": "2030-02", "n": 2, "median": 25, "min": 20, "max": 30},
                           {"month": "2030-03", "n": 1, "median": 10, "min": 10, "max": 10}]
    assert (t["recent"]["n"], t["recent"]["median"], t["recent"]["q1"], t["recent"]["q3"]) == (6, 35, 22.5, 47.5)
    # 直近 3 件 = 返送日が新しい 3 件（3/6, 3/7, 3/11 に返送された 40・20・10・50・30 日のうち後ろ 3 つ）
    r3 = watch.turnaround(subs, recent_n=3)["recent"]
    assert (r3["n"], r3["min"], r3["median"], r3["max"]) == (3, 10, 30, 50)
    assert r3["last_shipped"] == date(2030, 3, 12)
    rows = watch.turnaround_rows(t, {"Value": 45})
    assert [r["区分"] for r in rows] == ["受領月"] * 3 + ["直近", "公式の目安(手入力)"]
    assert rows[-1]["対象"] == "Value" and rows[-1]["中央値"] == 45


def history(days=(20, 30, 40), start="2030-01-01"):
    return [x for i, d in enumerate(days) for x in flow(f"H{i}", start, d)]


def test_forecast_uses_quartiles_of_recent_results():
    lines = history() + [ev("2030-05-10", "received", "P"), ev("2030-03-01", "received", "Q")]
    subs = build(lines)
    recent = watch.turnaround(subs)["recent"]
    assert (recent["q1"], recent["median"], recent["q3"]) == (25, 30, 35)
    fc = by(watch.forecast(subs, recent, TODAY))
    p = fc["P"]
    assert (p["early"], p["standard"], p["late"]) == (date(2030, 6, 4), date(2030, 6, 9), date(2030, 6, 14))
    assert p["elapsed"] == 22 and not p["overdue"] and fc["Q"]["overdue"]
    assert watch.forecast(subs, recent, TODAY, min_samples=4) == []                 # 実績が足りなければ出さない


def run(tmp_path, lines, today=TODAY, cfg=CFG, **kw):
    f = tmp_path / "events.jsonl"
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return watch.run([str(f)], str(tmp_path / "state.json"), str(tmp_path / "out"), today, cfg, **kw)


def test_delay_detection_against_saved_baseline(tmp_path):
    pending = [ev("2030-05-10", "received", "P")]
    first = run(tmp_path, history() + pending)
    assert "初回" in first["notices"][0] and first["state"]["baseline"]["median"] == 30
    assert first["state"]["forecasts"] == {"P": "2030-06-09"}

    same = run(tmp_path, history() + pending, today=TODAY + timedelta(days=1))
    assert same["notices"] == [] and same["text"].startswith("変化なし") and same["text"].count("\n") == 1

    # 少しだけ延びた（中央値 30 → 34）: しきい値 7 日に届かないので知らせない。基準は置き直さない
    small = run(tmp_path, history() + flow("H3", "2030-03-01", 38) + pending, today=TODAY + timedelta(days=2))
    assert small["turnaround"]["recent"]["median"] == 34 and small["notices"] == []
    assert small["state"]["baseline"]["median"] == 30 and small["forecast"][0]["shift"] == 4
    assert small["state"]["forecasts"] == {"P": "2030-06-09"}

    # さらに延びた: 基準 30 からの合計で 7 日以上になったら知らせる（少しずつの延びも見逃さない）
    more = history() + flow("H3", "2030-03-01", 38) + flow("H4", "2030-03-01", 44) + pending
    late = run(tmp_path, more, today=TODAY + timedelta(days=3))
    assert late["turnaround"]["recent"]["median"] == 38
    assert any("30 日 → 38 日 に延びました" in n and "+8 日" in n for n in late["notices"])
    assert any("提出 P" in n and "2030-06-09 → 2030-06-17" in n and "+8 日" in n for n in late["notices"])
    assert late["state"]["baseline"]["median"] == 38 and late["state"]["forecasts"] == {"P": "2030-06-17"}
    assert run(tmp_path, more, today=TODAY + timedelta(days=4))["notices"] == []

    # 縮んだときも知らせる
    fast = [x for i in range(10) for x in flow(f"F{i}", "2030-04-01", 15)]
    short = run(tmp_path, more + fast, today=TODAY + timedelta(days=5))
    assert any("38 日 → 15 日 に縮みました" in n for n in short["notices"])


def test_official_days_change(tmp_path):
    lines = history()
    run(tmp_path, lines, official={"Value": 45})
    assert run(tmp_path, lines, official={"Value": 48})["notices"] == []             # 3 日: しきい値未満
    out = run(tmp_path, lines, official={"Value": 52, "Priority": 20})               # 保存した 45 から +7
    assert any("公式の目安日数（Value）が 45 → 52 に延びました" in n for n in out["notices"])
    assert out["state"]["official_days"] == {"Value": 52, "Priority": 20}
    out = run(tmp_path, lines, official={"Value": 40}, cfg={**CFG, "official_threshold_days": 1})
    assert any("52 → 40 に縮みました" in n for n in out["notices"])
    assert run(tmp_path, lines, cfg={**CFG, "official_days": {"Value": 40}})["notices"] == []   # 設定から渡す


def test_anomaly_detection():
    lines = history() + [                                     # 直近の 75%点は 35 日 → 49 日を超えたら異常
        ev("2030-04-01", "received", "SLOW"),                                        # 61 日たってもグレード通知なし
        ev("2030-04-20", "received", "OK"),                                          # 42 日: まだ範囲内
        ev("2030-05-01", "received", "G1"), ev("2030-05-18", "grades_ready", "G1"),  # 確定から 14 日、発送なし
        ev("2030-05-01", "received", "G2"), ev("2030-05-19", "grades_ready", "G2"),  # 13 日: まだ
        ev("2030-05-01", "received", "E1"), ev("2030-05-20", "payment_error", "E1"),
        ev("2030-05-01", "received", "E2"), ev("2030-05-20", "payment_error", "E2"),
        ev("2030-05-21", "receipt", "E2", amount_usd=100),                           # 支払いの確認あり
        ev("2030-05-01", "received", "N1"), ev("2030-05-25", "needs_approval", "N1"),
        ev("2030-05-01", "received", "N2"), ev("2030-05-25", "needs_approval", "N2"),
        ev("2030-05-27", "research_id", "N2"),
        ev("2030-05-10", "fedex_charge_failed", ref="INV-1"), ev("2030-05-12", "fedex_charge_failed", ref="INV-1"),
        ev("2030-05-10", "fedex_charge_failed", ref="INV-2"), ev("2030-05-15", "fedex_paid", ref="INV-2"),
        ev("2030-05-11", "fedex_duty_notice", tracking="TRK-1"),
        ev("2030-05-11", "fedex_duty_notice", tracking="TRK-2"), ev("2030-05-13", "fedex_paid", tracking="TRK-2"),
    ]
    events = watch.parse_events(lines)
    subs = watch.build_submissions(events, CFG)
    found = watch.anomalies(subs, events, watch.turnaround(subs)["recent"], TODAY, CFG)
    assert sorted(a["key"] for a in found) == [
        "fedex_charge_failed:INV-1", "fedex_duty_notice:TRK-1", "grade_overdue:SLOW",
        "needs_approval:N1", "payment_error:E1", "ship_overdue:G1"]
    k = {a["key"]: a for a in found}
    assert k["grade_overdue:SLOW"]["days"] == 61 and "目安 49 日" in k["grade_overdue:SLOW"]["text"]
    assert k["ship_overdue:G1"]["days"] == 14 and k["fedex_charge_failed:INV-1"]["since"] == date(2030, 5, 12)
    assert len(watch.anomaly_rows(found)) == 6
    # 日数を手で決めることもできる。実績が無く日数の指定も無いときは、グレード待ちの判定をしない
    fixed = watch.anomalies(subs, events, {"n": 0}, TODAY, {**CFG, "grade_overdue_days": 40})
    assert {a["submission"] for a in fixed if a["kind"] == "grade_overdue"} == {"SLOW", "OK"}
    assert not [a for a in watch.anomalies(subs, events, {"n": 0}, TODAY, CFG) if a["kind"] == "grade_overdue"]


def test_anomalies_are_reported_once_then_as_resolved(tmp_path):
    base = history() + [ev("2030-05-01", "received", "E1"), ev("2030-05-20", "payment_error", "E1")]
    first = run(tmp_path, base)
    assert any(n.startswith("【確認】提出 E1") for n in first["notices"])
    again = run(tmp_path, base, today=TODAY + timedelta(days=1))
    assert again["notices"] == [] and "続いている異常 1 件" in again["text"]
    fixed = run(tmp_path, base + [ev("2030-06-02", "receipt", "E1", amount_usd=50)], today=TODAY + timedelta(days=2))
    assert any("解消した異常" in n and "E1" in n for n in fixed["notices"]) and fixed["anomalies"] == []


def test_command_writes_outputs_and_state(tmp_path, capsys):
    events = tmp_path / "events.jsonl"
    events.write_text("\n".join(history() + [ev("2030-05-10", "received", "P")]) + "\n", encoding="utf-8")
    state, out = tmp_path / "state.json", tmp_path / "out"
    args = ["psa-watch", "--events", str(events), "--state", str(state), "--out", str(out), "--today", "2030-06-01"]
    assert main(args + ["--no-save"]) == 0 and not state.exists()
    assert main(args + ["--official", "Value=45"]) == 0
    assert "初回" in capsys.readouterr().out
    assert {p.name for p in out.iterdir()} == {"提出一覧.csv", "所要日数.csv", "返却見込み.csv", "異常.csv", "資金の見込み.csv",
                                            "知らせ.md", "知らせ履歴.md"}
    read = lambda name: list(csv.DictReader(open(out / name, encoding="utf-8-sig")))
    assert len(read("提出一覧.csv")) == 4 and read("返却見込み.csv")[0]["見込み(標準・中央値)"] == "2030-06-09"
    assert read("所要日数.csv")[0] == {"区分": "受領月", "対象": "2030-01", "件数": "3", "中央値": "30", "最短": "20",
                                    "最長": "40", "25%点": "", "75%点": ""}
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["baseline"]["median"] == 30 and saved["official_days"] == {"Value": 45.0}
    assert main(args + ["--official", "Value=45"]) == 0
    assert (out / "知らせ.md").read_text(encoding="utf-8") == "変化なし（2030-06-01）\n"
    assert "初回" in (out / "知らせ履歴.md").read_text(encoding="utf-8")            # 前の知らせは履歴に残る
    assert main(["psa-watch", "--events", str(tmp_path / "none.jsonl"), "--state", str(state), "--out", str(out)]) == 1


def test_command_does_not_open_the_database(tmp_path):
    events = tmp_path / "e.jsonl"
    events.write_text(ev("2030-05-10", "received", "P") + "\n", encoding="utf-8")
    db = tmp_path / "x.db"
    assert main(["--db", str(db), "psa-watch", "--events", str(events), "--state", str(tmp_path / "s.json"),
                 "--out", str(tmp_path / "o"), "--today", "2030-06-01"]) == 0
    assert not db.exists()


# --- 提出の記録（psa-record と psa-watch --records）。番号・金額は作り物 ---------------

def test_record_command_writes_and_updates(tmp_path, capsys):
    from pokeca.psa import records
    f = tmp_path / "psa-watch" / "提出の記録.csv"
    base = ["psa-record", "--file", str(f), "--submission", "R1"]
    assert main(base + ["--date", "2030-05-01", "--plan", "Value", "--qty", "10", "--declared", "1500"]) == 0
    assert main(["psa-record", "--file", str(f), "--submission", "R0", "--date", "2030/4/2", "--qty", "3"]) == 0
    assert "記録: 提出 R1" in capsys.readouterr().out
    rows = list(csv.DictReader(open(f, encoding="utf-8-sig")))
    assert [r["提出番号"] for r in rows] == ["R0", "R1"]                    # 提出日の順
    assert rows[1] == {"提出番号": "R1", "提出日": "2030-05-01", "プラン": "Value", "枚数": "10",
                       "申告額(USD)": "1500", "メモ": ""}
    # 同じ番号は書き換え。渡さなかった項目（提出日・プラン・申告額）は元のまま
    assert main(base + ["--qty", "12", "--note", "2 枚足した"]) == 0
    assert "書き換え: 提出 R1" in capsys.readouterr().out
    r1 = {r["submission"]: r for r in records.load(f)}["R1"]
    assert r1 == {"submission": "R1", "date": date(2030, 5, 1), "plan": "Value", "qty": 12,
                  "declared_usd": 1500.0, "note": "2 枚足した"}
    assert len(records.load(f)) == 2


def test_record_command_rejects_bad_input_and_repo_path(tmp_path, capsys):
    f = tmp_path / "r.csv"
    assert main(["psa-record", "--file", str(ROOT / "data" / "r.csv"), "--submission", "R1"]) == 1
    assert "リポジトリの外" in capsys.readouterr().out and not (ROOT / "data" / "r.csv").exists()
    assert main(["psa-record", "--file", str(f), "--submission", "R1", "--date", "5月1日"]) == 1
    assert main(["psa-record", "--file", str(f), "--submission", "R1", "--date", "2030-05-01", "--qty", "0"]) == 1
    assert main(["psa-record", "--file", str(f), "--submission", " ", "--date", "2030-05-01"]) == 1
    assert not f.exists()
    assert main(["psa-record", "--file", str(f), "--submission", "R1", "--date", "2030-05-01", "--plan", "Valeu"]) == 0
    assert "単価表に無い名前" in capsys.readouterr().out                    # 打ち間違いに気づけるように（記録はする）


def test_parse_list_reads_plan_and_quantities_like_the_bookmarklet():
    from pokeca.psa import records
    got = records.parse_list("plan=Priority; M3 061 x1; M3 045 x2\nSV2a 201 ×3\r\n M1L 092 ;; sv9 100x 4 ")
    assert got["plan"] == "Priority" and got["qty"] == 11 and got["kinds"] == 5
    assert got["items"] == [("M3 061", 1), ("M3 045", 2), ("SV2a 201", 3), ("M1L 092", 1), ("sv9 100", 4)]
    # plan= が無ければ空。2 つあれば後ろ（ブックマークレットと同じ）。大文字の X と PLAN も読む
    assert records.parse_list("M3 061\nM3 045 X2") == {"plan": "", "qty": 3, "kinds": 2,
                                                         "items": [("M3 061", 1), ("M3 045", 2)]}
    assert records.parse_list("plan=Value; PLAN = Super Express ; M3 061")["plan"] == "Super Express"
    for bad in ("", "plan=Value", " ; \n", "M3 061 x0", "x2", None):
        with pytest.raises(ValueError):
            records.parse_list(bad)
    # ブックマークレットの読み方が変わったら、ここも合わせる（同じリストで違う枚数にならないように）
    js = (ROOT / "pokeca" / "psa" / "autofill.js").read_text(encoding="utf-8")
    assert "raw.split(/[;\\n]+/)" in js and "/^plan\\s*=\\s*(.+)$/i" in js
    assert "/^(.*?)(?:\\s*[x×]\\s*(\\d+))?$/i" in js and "Number(m[2] || 1)" in js


def test_record_command_takes_plan_and_qty_from_the_list(tmp_path, capsys):
    from pokeca.psa import records
    f = tmp_path / "提出の記録.csv"
    base = ["psa-record", "--file", str(f), "--date", "2030-05-01"]
    assert main(base + ["--submission", "L1", "--list", "plan=Value; M3 061 x1; M3 045 x2"]) == 0
    out = capsys.readouterr().out
    assert "入力リスト: 2 種類・合計 3 枚 / プラン Value" in out and "注意" not in out
    # ファイルからも読める（BOM つきでも）。プランが書かれていなければ、プランは空のまま
    lst = tmp_path / "list.txt"
    lst.write_text("M3 061\nM3 045 x4\n", encoding="utf-8-sig")
    assert main(base + ["--submission", "L2", "--list-file", str(lst), "--declared", "300"]) == 0
    assert "プラン 書かれていない" in capsys.readouterr().out
    # 手で渡した値が優先。食い違いは知らせる
    assert main(base + ["--submission", "L3", "--list", "plan=Value; M3 061 x2", "--qty", "5", "--plan", "Priority"]) == 0
    out = capsys.readouterr().out
    assert "枚数は --qty の 5 を記録しました（入力リストの合計は 2）" in out
    assert "プランは --plan の Priority を記録しました（入力リストは Value）" in out
    got = {r["submission"]: (r["plan"], r["qty"], r["declared_usd"]) for r in records.load(f)}
    assert got == {"L1": ("Value", 3, None), "L2": ("", 5, 300.0), "L3": ("Priority", 5, None)}
    # 書き換え: リストにプランが無ければ、元のプランを消さない
    assert main(["psa-record", "--file", str(f), "--submission", "L1", "--list", "M3 061 x7"]) == 0
    l1 = {r["submission"]: r for r in records.load(f)}["L1"]
    assert (l1["plan"], l1["qty"], l1["date"]) == ("Value", 7, date(2030, 5, 1))
    # 単価表に無いプラン名は、リストから来たものでも注意を出す
    assert main(base + ["--submission", "L4", "--list", "plan=Valeu; M3 061"]) == 0
    assert "単価表に無い名前" in capsys.readouterr().out


def test_record_command_rejects_bad_lists(tmp_path, capsys):
    f = tmp_path / "r.csv"
    base = ["psa-record", "--file", str(f), "--submission", "L1", "--date", "2030-05-01"]
    assert main(base + ["--list", "plan=Value"]) == 1
    assert "カードがありません" in capsys.readouterr().out
    assert main(base + ["--list", "M3 061 x0"]) == 1
    assert main(base + ["--list-file", str(tmp_path / "無い.txt")]) == 1
    assert main(base + ["--list", "M3 061", "--list-file", str(tmp_path / "無い.txt")]) == 1
    assert "どちらか片方" in capsys.readouterr().out
    assert not f.exists()


def test_records_file_errors_name_the_line(tmp_path):
    from pokeca.psa import records
    f = tmp_path / "r.csv"
    assert records.load(f) == []
    f.write_text("提出番号,提出日,プラン,枚数\nR1,2030-05-01,Value,10\n,,,\nR2,2030-05-02,Value,たくさん\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="3 行目|4 行目"):
        records.load(f)
    f.write_text("番号,日付\nR1,2030-05-01\n", encoding="utf-8")
    with pytest.raises(ValueError, match="列がありません"):
        records.load(f)


def test_records_are_merged_into_the_list():
    from pokeca.psa import records
    rec = lambda *a, **k: records._clean(*a, **k)
    subs = build(flow("1001", "2030-01-10", 30, qty=10, unit=40.0) + [ev("2030-05-20", "received", "1002")])
    rows = by(watch.apply_records(subs, [
        rec("1001", "2030-01-03", "Priority", 9, 2000),          # メールでは 10 枚・単価は Value
        rec("1002", "2030-05-12", "Value", 5, 800, "箱 A"),       # メールに枚数が無い → 記録の枚数を使う
        rec("1003", "2030-05-25", "Value", 20),                  # メールが 1 通も無い
    ]))
    assert rows["1001"]["plan"] == "Value" and rows["1001"]["recorded_plan"] == "Priority"
    assert any("プランが記録" in n for n in rows["1001"]["notes"]) and any("枚数が記録" in n for n in rows["1001"]["notes"])
    assert rows["1001"]["qty"] == 10 and rows["1001"]["declared_usd"] == 2000
    assert rows["1002"]["qty"] == 5 and rows["1002"]["submitted"] == date(2030, 5, 12)
    assert rows["1002"]["notes"] == ["記録のメモ: 箱 A"]
    assert rows["1003"]["state"] == "メール未着" and rows["1003"]["qty"] == 20 and rows["1003"]["events"] == []
    out = {r["提出番号"]: r for r in watch.submission_rows(list(rows.values()))}
    assert out["1003"]["プラン(記録)"] == "Value" and out["1003"]["提出日(記録)"] == "2030-05-25"
    assert out["1002"]["申告額(USD・記録)"] == 800 and out["1003"]["申告額(USD・記録)"] == ""


def test_record_without_any_mail_is_an_anomaly_after_the_limit():
    from pokeca.psa import records
    recs = [records._clean("N1", "2030-05-01", "Value", 10), records._clean("N2", "2030-05-20", "Value", 10),
            records._clean("N3", "2030-05-01", "Value", 10)]
    subs = watch.apply_records(build([ev("2030-05-09", "received", "N3")]), recs)
    found = watch.anomalies(subs, [], {"n": 0}, TODAY, {**CFG, "no_mail_days": 21})
    assert [(a["kind"], a["submission"], a["days"]) for a in found] == [("no_mail", "N1", 31)]
    assert "メールが 1 通もありません" in found[0]["text"]
    assert watch.anomalies(subs, [], {"n": 0}, TODAY, {**CFG, "no_mail_days": 40}) == []
    # 記録だけの提出は、実績にも見込みにも入らない
    assert watch.turnaround(subs)["total"] == 0
    assert watch.forecast(subs, {"n": 3, "q1": 20, "median": 30, "q3": 40}, TODAY) [0]["submission"] == "N3"


def test_watch_command_with_records(tmp_path, capsys):
    events, rec = tmp_path / "events.jsonl", tmp_path / "提出の記録.csv"
    events.write_text("\n".join(history() + [ev("2030-05-10", "received", "P")]) + "\n", encoding="utf-8")
    assert main(["psa-record", "--file", str(rec), "--submission", "P", "--date", "2030-05-02", "--plan", "Value", "--qty", "8"]) == 0
    assert main(["psa-record", "--file", str(rec), "--submission", "Q", "--date", "2030-05-03", "--plan", "Value", "--qty", "4"]) == 0
    state, out = tmp_path / "state.json", tmp_path / "out"
    args = ["psa-watch", "--events", str(events), "--state", str(state), "--out", str(out), "--records", str(rec)]
    assert main(args + ["--today", "2030-06-01"]) == 0
    text = capsys.readouterr().out
    assert "【確認】提出 Q" in text and "提出 5 件" in text
    read = lambda name: list(csv.DictReader(open(out / name, encoding="utf-8-sig")))
    rows = {r["提出番号"]: r for r in read("提出一覧.csv")}
    assert rows["Q"]["状態"] == "メール未着" and rows["Q"]["枚数"] == "4" and rows["P"]["プラン(記録)"] == "Value"
    assert rows["P"]["枚数"] == "8" and rows["P"]["提出日(記録)"] == "2030-05-02"
    assert [r["提出番号"] for r in read("異常.csv")] == ["Q"]
    assert "Q" not in {r["提出番号"] for r in read("返却見込み.csv")}
    # メールが届いたら、次の回に「解消した」と知らせる
    events.write_text(events.read_text(encoding="utf-8") + ev("2030-06-02", "received", "Q") + "\n", encoding="utf-8")
    assert main(args + ["--today", "2030-06-03"]) == 0
    assert "解消した異常" in capsys.readouterr().out and read("異常.csv") == []
    # 記録のファイルが壊れていたら、何も書き換えずに止まる
    rec.write_text("提出番号\nQ\n", encoding="utf-8")
    assert main(args + ["--today", "2030-06-04"]) == 1
    assert json.loads(state.read_text(encoding="utf-8"))["updated"] == "2030-06-03"


# --- 資金の見込み（鑑定料の引き落としと、返却後の入金）。番号・金額は作り物 -------------

def test_billing_lag_uses_arrival_to_invoice_days():
    subs = build(history() + [ev("2030-02-01", "order_received", "S", qty=1), ev("2030-02-20", "invoice", "S", amount_usd=40)])
    lag = watch.billing_lag(subs)
    assert lag == {"n": 3, "q1": 22, "median": 27, "q3": 32}          # 返送の 3 日前に請求（17・27・37 日）。代用の S は数えない
    assert watch.billing_lag(subs, recent_n=0) == {"n": 0}


def test_cash_forecast_fee_charge_and_payout():
    from pokeca.psa import records
    lines = history() + [
        ev("2030-05-10", "received", "A"),                                         # 記録あり。これから請求
        ev("2030-05-01", "received", "B"), ev("2030-05-03", "order_received", "B", qty=5),
        ev("2030-05-28", "invoice", "B", amount_usd=230.5),                        # 請求済み・領収なし
        ev("2030-05-02", "received", "C"), ev("2030-05-20", "invoice", "C", amount_usd=80),
        ev("2030-05-21", "receipt", "C", amount_usd=80),                           # 支払い済み
        ev("2030-03-01", "received", "D"),                                         # 記録なし。遅い見込みを過ぎた
        ev("2030-05-05", "received", "V"), ev("2030-05-30", "vault", "V"),         # Vault は対象外
    ]
    subs = watch.apply_records(build(lines), [
        records._clean("A", "2030-05-02", "value", 8, 1200),
        records._clean("E", "2030-05-25", "Priority", 3),                          # メール未着
        records._clean("F", "2030-05-26", "Walkthrough", 2),                       # 単価表に無いプラン
    ])
    recent = watch.turnaround(subs)["recent"]
    fc = watch.forecast(subs, recent, TODAY)
    cash = by(watch.cash_forecast(subs, fc, watch.billing_lag(subs), TODAY, {**CFG, "payout_days_after_return": 10}))
    assert set(cash) == {"A", "B", "C", "D", "E", "F"}                             # 返送済みと Vault は出さない
    a = cash["A"]
    assert (a["fee_usd"], a["fee_source"], a["fee_status"]) == (320.0, "記録のプランの単価 × 枚数", "これから")
    # 受領→請求の実績は H0〜H2・B・C（17・27・37・27・18 日）→ 25%点 18、中央値 27、75%点 27
    assert (a["charge_early"], a["charge_standard"], a["charge_late"]) == (date(2030, 5, 28), date(2030, 6, 6), date(2030, 6, 6))
    assert (a["payout_early"], a["payout_standard"], a["payout_late"]) == (date(2030, 6, 14), date(2030, 6, 19), date(2030, 6, 24))
    assert a["return_standard"] == date(2030, 6, 9) and a["declared_usd"] == 1200 and a["notes"] == []
    b = cash["B"]
    assert (b["fee_usd"], b["fee_source"], b["fee_status"]) == (230.5, "請求額", "請求済み・領収なし")
    assert b["charge_early"] == b["charge_late"] == date(2030, 5, 28)
    assert cash["C"]["fee_status"] == "支払い済み" and cash["C"]["charge_standard"] is None
    assert cash["C"]["payout_standard"] == date(2030, 6, 11)                       # 支払い済みでも、返却後の入金は出す
    d = cash["D"]
    assert d["fee_usd"] is None and any("鑑定料は出せない" in n for n in d["notes"])
    assert any("遅い見込みを過ぎた" in n for n in d["notes"])
    e = cash["E"]
    assert e["fee_usd"] == 240.0 and e["charge_standard"] is None and e["payout_standard"] is None
    assert any("受領日が分からない" in n for n in e["notes"]) and any("返却見込みが無い" in n for n in e["notes"])
    assert cash["F"]["fee_usd"] is None and any("単価表に無い" in n for n in cash["F"]["notes"])
    assert watch.cash_summary(list(cash.values())) == "これから引き落とされる鑑定料の見込み: 5 件、合計 790.5 ドル（うち 2 件は額が出せない）"
    rows = {r["提出番号"]: r for r in watch.cash_rows(list(cash.values()))}
    assert rows["A"]["引き落とし(標準)"] == "2030-06-06" and rows["A"]["入金(遅い)"] == "2030-06-24"
    assert rows["E"]["引き落とし(標準)"] == "" and rows["E"]["鑑定料の見込み(USD)"] == 240.0


def test_cash_forecast_without_history_gives_amounts_only():
    subs = build([ev("2030-05-10", "received", "A"), ev("2030-05-12", "order_received", "A", qty=2),
                  ev("2030-05-20", "payment_error", "A")])
    cash = watch.cash_forecast(subs, [], watch.billing_lag(subs), TODAY, CFG)
    assert len(cash) == 1 and cash[0]["charge_standard"] is None and cash[0]["payout_standard"] is None
    assert any("実績が足りない" in n for n in cash[0]["notes"]) and "支払いエラーの通知あり" in cash[0]["notes"]
    assert watch.cash_forecast([], [], {"n": 0}, TODAY, CFG) == []


def test_watch_command_writes_the_cash_forecast(tmp_path, capsys):
    events, rec = tmp_path / "events.jsonl", tmp_path / "提出の記録.csv"
    events.write_text("\n".join(history() + [ev("2030-05-10", "received", "P")]) + "\n", encoding="utf-8")
    assert main(["psa-record", "--file", str(rec), "--submission", "P", "--date", "2030-05-02", "--plan", "Value", "--qty", "8"]) == 0
    out = tmp_path / "out"
    assert main(["psa-watch", "--events", str(events), "--state", str(tmp_path / "s.json"), "--out", str(out),
                 "--records", str(rec), "--today", "2030-06-01"]) == 0
    assert "これから引き落とされる鑑定料の見込み: 1 件、合計" in capsys.readouterr().out
    rows = list(csv.DictReader(open(out / "資金の見込み.csv", encoding="utf-8-sig")))
    assert [r["提出番号"] for r in rows] == ["P"] and rows[0]["鑑定料の支払い"] == "これから"
    assert rows[0]["引き落とし(標準)"] == "2030-06-06" and rows[0]["入金(標準)"] == "2030-06-09"
    assert float(rows[0]["鑑定料の見込み(USD)"]) > 0 and rows[0]["鑑定料の出どころ"] == "記録のプランの単価 × 枚数"
