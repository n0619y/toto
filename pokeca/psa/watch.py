"""PSA の納期の見張り。

メール 1 通 = 1 イベントの JSON Lines を読み、提出ごとの一覧・実績の所要日数・返却見込み・
延びと異常の知らせを作る。計算は入力だけで決まる（ネットワークも現在時刻も使わない。今日の日付は引数）。
書式と使い方は pokeca/psa/README.md。
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# イベントの種類 → もとになるメール
TYPES = {
    "received": "PSA: We Received Your Package（到着）",
    "order_received": "PSA: Thank you for your PSA order（注文受付）",
    "research_id": "PSA: Research & ID",
    "grades_ready": "PSA: グレード確定",
    "invoice": "PSA: PSA Invoices（請求）",
    "receipt": "PSA / Stripe: 領収（支払いの確認）",
    "shipped": "PSA: 発送（FedEx International Priority）",
    "vault": "PSA: Shipped to Vault",
    "payment_error": "PSA: PSA Credit card payment error",
    "needs_approval": "PSA: Needs Approval",
    "fedex_charge_failed": "FedEx: The transaction for your invoice ... has failed",
    "fedex_duty_notice": "FedEx: 未払い関税およびその他税金",
    "fedex_paid": "FedEx: 支払いの確認（引き落とし失敗・関税通知の解消）",
}
FIELDS = ("at", "type", "submission", "order", "qty", "amount_usd", "tracking", "ref", "parent")

DEFAULTS = {
    "timezone": "Asia/Tokyo",
    "recent_n": 10,
    "min_samples": 3,
    "threshold_days": 7,
    "official_threshold_days": None,     # None なら threshold_days と同じ
    "grade_overdue_days": None,          # None なら 直近 75%点 + grade_overdue_margin_days
    "grade_overdue_margin_days": 14,
    "ship_overdue_days": 14,
    "no_mail_days": 21,                  # 提出の記録の提出日からこの日数、PSA のメールが 1 通も無ければ異常
    "plan_tolerance_usd": 1.0,
    "payout_days_after_return": 0,       # 返却から、売って入金されるまでの日数（資金の見込みに足す）
    "plans_usd": {},
    "official_days": {},
}

ANOMALY_LABELS = {
    "no_mail": "提出の記録はあるのに PSA のメールが 1 通も無い",
    "grade_overdue": "受領から日数がたってもグレードの通知が無い",
    "ship_overdue": "グレード確定のあと発送/Vault の通知が無い",
    "payment_error": "支払いエラーのあと支払いの確認が無い",
    "needs_approval": "Needs Approval のあと動きが無い",
    "fedex_charge_failed": "FedEx の引き落とし失敗のあと解消の確認が無い",
    "fedex_duty_notice": "FedEx の関税通知のあと支払いの確認が無い",
}


def settings(cfg: dict | None) -> dict:
    return {**DEFAULTS, **{k: v for k, v in (cfg or {}).items() if k in DEFAULTS}}


# --- 入力 --------------------------------------------------------------------

def _to_date(at: str, tz: ZoneInfo) -> date:
    """UTC の日時（2026-11-06T14:03:00Z）は設定のタイムゾーンの日付に直す。日付だけならそのまま。"""
    if len(at) == 10:
        return date.fromisoformat(at)
    dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).date()


def parse_events(lines, tz_name: str = "Asia/Tokyo") -> list[dict]:
    """JSON Lines を読む。空行と # で始まる行は飛ばす。同じ内容の行は 1 つにまとめる。"""
    tz = ZoneInfo(tz_name)
    out, seen = [], set()
    for no, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            raw = json.loads(line)
            if raw.get("type") not in TYPES:
                raise ValueError(f"type が不明です: {raw.get('type')!r}（使えるのは {', '.join(TYPES)}）")
            ev = {k: raw.get(k) for k in FIELDS}
            ev["day"] = _to_date(str(raw["at"]), tz)
            for k in ("submission", "order", "tracking", "ref", "parent"):
                ev[k] = str(ev[k]).strip() if ev[k] not in (None, "") else None
            ev["qty"] = int(ev["qty"]) if ev["qty"] not in (None, "") else None
            ev["amount_usd"] = float(ev["amount_usd"]) if ev["amount_usd"] not in (None, "") else None
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"イベントの {no} 行目を読めません: {exc}") from None
        key = tuple(ev[k] for k in FIELDS)
        if key not in seen:
            seen.add(key)
            out.append(ev)
    return sorted(out, key=lambda e: (e["day"], str(e["at"])))


# --- 提出一覧 ----------------------------------------------------------------

def guess_plan(unit_usd: float | None, plans: dict, tolerance: float) -> str:
    if unit_usd is None or not plans:
        return ""
    name, price = min(plans.items(), key=lambda kv: abs(kv[1] - unit_usd))
    return name if abs(price - unit_usd) <= tolerance else "不明"


def build_submissions(events: list[dict], cfg: dict | None = None) -> list[dict]:
    s = settings(cfg)
    subs: dict[str, dict] = {}
    for ev in events:
        if not ev["submission"]:
            continue
        r = subs.setdefault(ev["submission"], {"events": [], "parent": None})
        r["events"].append(ev)
        r["parent"] = r["parent"] or ev["parent"]

    first = lambda r, t: next((e["day"] for e in r["events"] if e["type"] == t), None)
    rows = []
    for num, r in subs.items():
        evs, notes = r["events"], []
        received, substituted = first(r, "received"), False
        parent = subs.get(r["parent"]) if r["parent"] else None
        if received is None and parent and first(parent, "received"):
            received = first(parent, "received")
            notes.append(f"分割注文。受領日は元の提出 {r['parent']} の到着日")
        elif received is None and first(r, "order_received"):
            received, substituted = first(r, "order_received"), True
            notes.append("到着メールが無いため、受領日は注文受付メールの日で代用（所要日数の実績には入れない）")
        elif r["parent"]:
            notes.append(f"分割注文（元の提出 {r['parent']}）")

        orders = list(dict.fromkeys(e["order"] for e in evs if e["order"]))
        qty_by_order = {}
        for e in evs:                       # 注文番号ごとに最後に分かった枚数。分割注文は足す
            if e["qty"] is not None:
                qty_by_order[e["order"]] = e["qty"]
        if len(qty_by_order) > 1 and None in qty_by_order:
            qty_by_order.pop(None)
        qty = sum(qty_by_order.values()) if qty_by_order else None
        if len(orders) > 1:
            notes.append(f"注文番号が {len(orders)} つ（分割注文）")

        # 請求額: PSA Invoices の合計。無ければ領収の合計（両方あるときに二重に数えない）
        inv = [e for e in evs if e["type"] == "invoice" and e["amount_usd"] is not None]
        bills = inv or [e for e in evs if e["type"] == "receipt" and e["amount_usd"] is not None]
        amount = round(sum(e["amount_usd"] for e in bills), 2) if bills else None
        billed = first(r, "invoice") or first(r, "receipt")
        unit = round(amount / qty, 2) if amount is not None and qty else None

        graded, shipped, vault = first(r, "grades_ready"), first(r, "shipped"), first(r, "vault")
        if shipped:
            state = "返送済み"
        elif vault:
            state = "Vault保管"
        elif graded:
            state = "グレード確定"
        elif first(r, "research_id"):
            state = "Research & ID"
        elif received and not substituted or first(r, "order_received"):
            state = "処理中"
        else:
            state = "受領前"
        days = (shipped - received).days if shipped and received else None
        rows.append({
            "submission": num, "orders": orders, "qty": qty,
            "received": received, "received_substituted": substituted,
            "order_received": first(r, "order_received"), "research_id": first(r, "research_id"),
            "graded": graded, "billed": billed, "amount_usd": amount, "unit_usd": unit,
            "plan": guess_plan(unit, s["plans_usd"], s["plan_tolerance_usd"]),
            "shipped": shipped, "vault": vault, "state": state, "days": days,
            "tracking": next((e["tracking"] for e in evs if e["type"] == "shipped" and e["tracking"]), None),
            "notes": notes, "events": evs,
        })
    return sorted(rows, key=lambda x: (x["received"] or date.max, x["submission"]))


def apply_records(subs: list[dict], records: list[dict] | None) -> list[dict]:
    """提出の記録（records.load の結果）を一覧に重ねる。

    プランは記録を優先する（単価からの推定は残す）。メールが 1 通も無い提出は、状態「メール未着」の行として足す。
    """
    by_num = {r["submission"]: r for r in subs}
    for rec in records or []:
        r = by_num.get(rec["submission"])
        if r is None:
            r = by_num[rec["submission"]] = {
                "submission": rec["submission"], "orders": [], "qty": rec["qty"], "received": None,
                "received_substituted": False, "order_received": None, "research_id": None, "graded": None,
                "billed": None, "amount_usd": None, "unit_usd": None, "plan": "", "shipped": None, "vault": None,
                "state": "メール未着", "days": None, "tracking": None, "notes": [], "events": []}
        elif rec["qty"] is not None and r["qty"] is not None and rec["qty"] != r["qty"]:
            r["notes"].append(f"枚数が記録（{rec['qty']}）とメール（{r['qty']}）で違う")
        elif r["qty"] is None:
            r["qty"] = rec["qty"]
        if rec["plan"] and r["plan"] not in ("", "不明") and r["plan"].lower() != rec["plan"].lower():
            r["notes"].append(f"プランが記録（{rec['plan']}）と単価からの推定（{r['plan']}）で違う")
        r.update(submitted=rec["date"], recorded_plan=rec["plan"], recorded_qty=rec["qty"],
                 declared_usd=rec["declared_usd"])
        if rec["note"]:
            r["notes"].append(f"記録のメモ: {rec['note']}")
    return sorted(by_num.values(), key=lambda x: (x["received"] or x.get("submitted") or date.max, x["submission"]))


# --- 実績の所要日数 ----------------------------------------------------------

def percentile(values: list[float], p: float) -> float:
    """線形補間の分位点（p は 0〜1）。"""
    v = sorted(values)
    pos = (len(v) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _num(x: float):
    x = round(x, 1)
    return int(x) if x == int(x) else x


def turnaround(subs: list[dict], recent_n: int = 10) -> dict:
    """受領→返送の日数。到着メールで受領日が分かっている提出だけを数える。"""
    done = [r for r in subs if r["days"] is not None and not r["received_substituted"]]
    by_month: dict[str, list[int]] = {}
    for r in done:
        by_month.setdefault(r["received"].strftime("%Y-%m"), []).append(r["days"])
    months = [{"month": m, "n": len(v), "median": _num(percentile(v, .5)), "min": min(v), "max": max(v)}
              for m, v in sorted(by_month.items())]
    last = sorted(done, key=lambda r: (r["shipped"], r["submission"]))[-recent_n:] if recent_n > 0 else []
    v = [r["days"] for r in last]
    recent = {"n": len(v)}
    if v:
        recent.update(q1=_num(percentile(v, .25)), median=_num(percentile(v, .5)), q3=_num(percentile(v, .75)),
                      min=min(v), max=max(v), first_shipped=last[0]["shipped"], last_shipped=last[-1]["shipped"])
    return {"months": months, "recent": recent, "total": len(done),
            "excluded": sum(1 for r in subs if r["days"] is not None and r["received_substituted"])}


# --- 返却見込み --------------------------------------------------------------

def _plus(d: date, days: float) -> date:
    return d + timedelta(days=int(days + 0.5))


def forecast(subs: list[dict], recent: dict, today: date, min_samples: int = 3) -> list[dict]:
    """まだ返送されていない提出の見込み日。Vault 保管は対象外（提出一覧に状態として出る）。"""
    if recent.get("n", 0) < min_samples:
        return []
    out = []
    for r in subs:
        if r["shipped"] or r["vault"] or not r["received"]:
            continue
        late = _plus(r["received"], recent["q3"])
        out.append({"submission": r["submission"], "qty": r["qty"], "state": r["state"],
                    "received": r["received"], "received_substituted": r["received_substituted"],
                    "elapsed": (today - r["received"]).days,
                    "early": _plus(r["received"], recent["q1"]), "standard": _plus(r["received"], recent["median"]),
                    "late": late, "overdue": today > late})
    return out


# --- 資金の見込み（鑑定料の引き落としと、返却後の入金） ----------------------

def billing_lag(subs: list[dict], recent_n: int = 10) -> dict:
    """受領→請求（引き落とし）の日数の実績。到着メールで受領日が分かっていて、請求か領収のある提出だけ。"""
    done = [r for r in subs if r["received"] and r["billed"] and not r["received_substituted"]
            and r["billed"] >= r["received"]]
    last = sorted(done, key=lambda r: (r["billed"], r["submission"]))[-recent_n:] if recent_n > 0 else []
    v = [(r["billed"] - r["received"]).days for r in last]
    out = {"n": len(v)}
    if v:
        out.update(q1=_num(percentile(v, .25)), median=_num(percentile(v, .5)), q3=_num(percentile(v, .75)))
    return out


def cash_forecast(subs: list[dict], fc: list[dict], lag: dict, today: date, cfg: dict | None = None) -> list[dict]:
    """まだ返ってきていない提出ごとに、鑑定料の引き落としと、返却後の入金の見込みを出す。

    鑑定料の額は、請求が来ていればその額。来ていなければ、提出の記録のプランの単価 × 枚数（送料や追加料金は入らない）。
    引き落としの日は、受領日 + 受領→請求の実績（25%点・中央値・75%点）。請求済みで領収が無ければ、請求日。
    入金の日は、返却見込み + payout_days_after_return。入金の額は分からないので出さない（申告額を参考に並べる）。
    """
    s = settings(cfg)
    plans = {str(k).lower(): float(v) for k, v in (s["plans_usd"] or {}).items()}
    fc_by = {f["submission"]: f for f in fc}
    wait = int(s["payout_days_after_return"] or 0)
    has_lag = lag.get("n", 0) >= s["min_samples"]
    out = []
    for r in subs:
        if r["shipped"] or r["vault"]:
            continue
        notes = []
        types = {e["type"] for e in r["events"]}
        early = standard = late = None
        if "receipt" in types:
            status = "支払い済み"
        elif "invoice" in types:
            status, early = "請求済み・領収なし", r["billed"]
            standard = late = early
        else:
            status = "これから"
            if not r["received"]:
                notes.append("受領日が分からないため、引き落としの日は出せない")
            elif not has_lag:
                notes.append("受領→請求の実績が足りないため、引き落としの日は出せない")
            else:
                early, standard, late = (_plus(r["received"], lag[k]) for k in ("q1", "median", "q3"))
                if today > late:
                    notes.append("引き落としの遅い見込みを過ぎた")
        if any(e["type"] == "payment_error" for e in r["events"]) and status != "支払い済み":
            notes.append("支払いエラーの通知あり")

        plan = r.get("recorded_plan") or (r["plan"] if r["plan"] != "不明" else "")
        if r["amount_usd"] is not None:
            fee, source = r["amount_usd"], "請求額"
        elif plan.lower() in plans and r["qty"]:
            fee, source = round(plans[plan.lower()] * r["qty"], 2), "記録のプランの単価 × 枚数"
        else:
            fee, source = None, ""
            notes.append("プランか枚数が分からないため、鑑定料は出せない" if not (plan and r["qty"])
                         else f"プラン {plan} が単価表に無いため、鑑定料は出せない")
        f = fc_by.get(r["submission"])
        if not f:
            notes.append("返却見込みが無いため、入金の日は出せない")
        back = lambda k: f[k] + timedelta(days=wait) if f else None
        out.append({"submission": r["submission"], "state": r["state"], "plan": plan, "qty": r["qty"],
                    "fee_usd": fee, "fee_source": source, "fee_status": status,
                    "charge_early": early, "charge_standard": standard, "charge_late": late,
                    "return_standard": f["standard"] if f else None,
                    "payout_early": back("early"), "payout_standard": back("standard"), "payout_late": back("late"),
                    "declared_usd": r.get("declared_usd"), "notes": notes})
    return out


def cash_summary(cash: list[dict]) -> str:
    """まだ払っていない鑑定料の見込みを 1 行にまとめる。"""
    due = [c for c in cash if c["fee_status"] != "支払い済み"]
    known = [c["fee_usd"] for c in due if c["fee_usd"] is not None]
    text = f"これから引き落とされる鑑定料の見込み: {len(due)} 件"
    if known:
        text += f"、合計 {_num(round(sum(known), 2))} ドル"
    if len(known) < len(due):
        text += f"（うち {len(due) - len(known)} 件は額が出せない）"
    return text


# --- 異常 --------------------------------------------------------------------

def anomalies(subs: list[dict], events: list[dict], recent: dict, today: date, cfg: dict | None = None) -> list[dict]:
    s = settings(cfg)
    out = []
    add = lambda kind, key, sub, since, text: out.append(
        {"key": f"{kind}:{key}", "kind": kind, "submission": sub, "since": since,
         "days": (today - since).days, "text": text})

    limit = s["grade_overdue_days"]
    if limit is None and recent.get("n", 0) >= s["min_samples"]:
        limit = recent["q3"] + s["grade_overdue_margin_days"]
    for r in subs:
        num, evs = r["submission"], r["events"]
        if not evs and r.get("submitted"):
            n = (today - r["submitted"]).days
            if n >= s["no_mail_days"]:
                add("no_mail", num, num, r["submitted"],
                    f"提出 {num}: 提出の記録（{r['submitted']}）から {n} 日たっても PSA のメールが 1 通もありません。"
                    "メールの取りこぼしか、荷物が届いていないかを確認を。")
        if limit is not None and r["received"] and not (r["graded"] or r["shipped"] or r["vault"]):
            n = (today - r["received"]).days
            if n > limit:
                add("grade_overdue", num, num, r["received"],
                    f"提出 {num}: 受領から {n} 日たってもグレードの通知がありません（目安 {_num(limit)} 日）。")
        if r["graded"] and not (r["shipped"] or r["vault"]):
            n = (today - r["graded"]).days
            if n >= s["ship_overdue_days"]:
                add("ship_overdue", num, num, r["graded"],
                    f"提出 {num}: グレード確定から {n} 日たっても発送/Vault の通知がありません。")
        errs = [e for e in evs if e["type"] == "payment_error"]
        if errs and not any(e["type"] == "receipt" and e["day"] >= errs[-1]["day"] for e in evs):
            moved = any(e["type"] in ("shipped", "vault") and e["day"] >= errs[-1]["day"] for e in evs)
            add("payment_error", num, num, errs[-1]["day"],
                f"提出 {num}: {errs[-1]['day']} の支払いエラーのあと、支払いの確認（領収）がありません。"
                + ("そのあと発送/Vault の通知は来ています。" if moved else ""))
        appr = [e for e in evs if e["type"] == "needs_approval"]
        if appr and appr[-1] is evs[-1]:      # あとに何か通知が来ていれば、動いたとみなす
            add("needs_approval", num, num, appr[-1]["day"],
                f"提出 {num}: {appr[-1]['day']} の Needs Approval のあと動きがありません。PSA の画面で承認が要るか確認を。")

    label = {"fedex_charge_failed": "引き落とし失敗", "fedex_duty_notice": "未払い関税の通知"}
    paid = [e for e in events if e["type"] == "fedex_paid"]
    open_: dict[str, dict] = {}
    for e in events:
        if e["type"] not in label:
            continue
        ident = e["ref"] or e["tracking"] or e["submission"] or str(e["day"])
        same = lambda p: ((e["ref"] and p["ref"] == e["ref"]) or (e["tracking"] and p["tracking"] == e["tracking"])
                          or (not e["ref"] and not e["tracking"] and e["submission"] and p["submission"] == e["submission"]))
        if not any(p["day"] >= e["day"] and same(p) for p in paid):
            open_[f"{e['type']}:{ident}"] = e          # 同じ請求の通知が何通来ても 1 件。日付は最新
    for key, e in open_.items():
        kind, ident = key.split(":", 1)
        add(kind, ident, e["submission"], e["day"],
            f"FedEx {label[kind]}（{ident}）: {e['day']} の通知のあと、解消の確認がありません。")
    return sorted(out, key=lambda a: (a["kind"], a["since"], a["key"]))


# --- 前回との比較 ------------------------------------------------------------

def compare(prev: dict | None, recent: dict, fc: list[dict], anoms: list[dict], official: dict,
            today: date, cfg: dict | None = None) -> tuple[dict, list[str]]:
    """前回の state と比べ、(新しい state, 知らせの行) を返す。fc の各行に shift（日）を書き込む。

    基準（直近の中央値・公式の目安・各提出の見込み日）は、知らせを出したときだけ置き直す。
    毎回置き直すと、少しずつの延びが積み重なってもしきい値を超えないため。
    """
    s = settings(cfg)
    thr = s["threshold_days"]
    off_thr = thr if s["official_threshold_days"] is None else s["official_threshold_days"]
    prev = prev or {}
    notices: list[str] = []
    state = {"version": 1, "updated": today.isoformat(), "baseline": prev.get("baseline"),
             "official_days": dict(prev.get("official_days") or {}),
             "forecasts": {}, "anomalies": sorted(a["key"] for a in anoms)}
    word = lambda d: "延びました" if d > 0 else "縮みました"
    has = recent.get("n", 0) >= s["min_samples"]
    snap = {"set_on": today.isoformat(), **{k: recent.get(k) for k in ("n", "q1", "median", "q3")}} if has else None

    rebase = False
    base = prev.get("baseline")
    if not prev:
        notices.append("初回の実行です。基準を保存しました（"
                       + (f"直近 {recent['n']} 件の中央値 {recent['median']} 日、25%点 {recent['q1']} 日、75%点 {recent['q3']} 日"
                          if has else "返送済みの実績が足りず、見込みはまだ出せません") + "）。")
        state["baseline"], rebase = snap, True
    elif has and not base:
        notices.append(f"実績がたまり、見込みを出せるようになりました（直近 {recent['n']} 件の中央値 {recent['median']} 日）。")
        state["baseline"], rebase = snap, True
    elif has and abs(recent["median"] - base["median"]) >= thr:
        d = recent["median"] - base["median"]
        notices.append(f"実績の所要日数（受領→返送、直近 {recent['n']} 件の中央値）が {_num(base['median'])} 日 → "
                       f"{recent['median']} 日 に{word(d)}（{d:+g} 日。基準は {base['set_on']} のもの）。")
        state["baseline"], rebase = snap, True

    for plan, days in (official or {}).items():
        if days is None:
            continue
        old = state["official_days"].get(plan)
        if old is None:
            state["official_days"][plan] = days
        elif abs(days - old) >= off_thr and days != old:
            notices.append(f"公式の目安日数（{plan}）が {_num(old)} → {_num(days)} に{word(days - old)}（{days - old:+g}）。")
            state["official_days"][plan] = days

    old_fc = prev.get("forecasts") or {}
    shifted = []
    for f in fc:
        before = old_fc.get(f["submission"])
        f["shift"] = (f["standard"] - date.fromisoformat(before)).days if before else None
        if f["shift"]:
            shifted.append(f"  - 提出 {f['submission']}: 標準の見込み {before} → {f['standard']}（{f['shift']:+d} 日）")
        state["forecasts"][f["submission"]] = f["standard"].isoformat() if rebase or not before else before
    if rebase and shifted:
        notices.append("未返送の提出の見込み日のずれ:\n" + "\n".join(shifted))

    known = set(prev.get("anomalies") or [])
    for a in anoms:
        if a["key"] not in known:
            notices.append("【確認】" + a["text"])
    gone = sorted(known - {a["key"] for a in anoms})
    if gone:
        notices.append("解消した異常: " + "、".join(
            f"{ANOMALY_LABELS.get(k.split(':', 1)[0], k.split(':', 1)[0])}（{k.split(':', 1)[1]}）" for k in gone))
    return state, notices


# --- 出力 --------------------------------------------------------------------

_d = lambda v: "" if v is None else (v.isoformat() if isinstance(v, date) else v)


def submission_rows(subs: list[dict]) -> list[dict]:
    return [{
        "提出番号": r["submission"], "注文番号": " ".join(r["orders"]), "枚数": _d(r["qty"]),
        "受領日": _d(r["received"]), "受領日は代用": "代用" if r["received_substituted"] else "",
        "注文受付日": _d(r["order_received"]), "グレード確定日": _d(r["graded"]),
        "請求日": _d(r["billed"]), "請求額(USD)": _d(r["amount_usd"]), "1枚あたり(USD)": _d(r["unit_usd"]),
        "プラン(単価からの推定)": r["plan"], "プラン(記録)": r.get("recorded_plan", ""),
        "提出日(記録)": _d(r.get("submitted")), "枚数(記録)": _d(r.get("recorded_qty")),
        "申告額(USD・記録)": _d(r.get("declared_usd")), "返送日": _d(r["shipped"]), "Vault入り日": _d(r["vault"]),
        "状態": r["state"], "受領→返送の日数": _d(r["days"]), "追跡番号": _d(r["tracking"]),
        "備考": "; ".join(r["notes"]),
    } for r in subs]


def turnaround_rows(t: dict, official: dict | None = None) -> list[dict]:
    row = lambda kind, target, x: {"区分": kind, "対象": target, "件数": x.get("n", ""), "中央値": x.get("median", ""),
                                   "最短": x.get("min", ""), "最長": x.get("max", ""),
                                   "25%点": x.get("q1", ""), "75%点": x.get("q3", "")}
    rows = [row("受領月", m["month"], m) for m in t["months"]]
    r = t["recent"]
    if r.get("n"):
        rows.append(row("直近", f"返送日が新しい {r['n']} 件（{r['first_shipped']}〜{r['last_shipped']}）", r))
    for plan, days in (official or {}).items():
        if days is not None:
            rows.append(row("公式の目安(手入力)", plan, {"median": days}))
    return rows


def forecast_rows(fc: list[dict]) -> list[dict]:
    return [{
        "提出番号": f["submission"], "枚数": _d(f["qty"]), "状態": f["state"], "受領日": _d(f["received"]),
        "受領日は代用": "代用" if f["received_substituted"] else "", "受領からの日数": f["elapsed"],
        "見込み(早い・25%点)": _d(f["early"]), "見込み(標準・中央値)": _d(f["standard"]), "見込み(遅い・75%点)": _d(f["late"]),
        "遅い見込みを過ぎた": "過ぎた" if f["overdue"] else "", "前回の基準からのずれ(日)": _d(f.get("shift")),
    } for f in fc]


def cash_rows(cash: list[dict]) -> list[dict]:
    return [{
        "提出番号": c["submission"], "状態": c["state"], "プラン": c["plan"], "枚数": _d(c["qty"]),
        "鑑定料の見込み(USD)": _d(c["fee_usd"]), "鑑定料の出どころ": c["fee_source"], "鑑定料の支払い": c["fee_status"],
        "引き落とし(早い)": _d(c["charge_early"]), "引き落とし(標準)": _d(c["charge_standard"]),
        "引き落とし(遅い)": _d(c["charge_late"]), "返却見込み(標準)": _d(c["return_standard"]),
        "入金(早い)": _d(c["payout_early"]), "入金(標準)": _d(c["payout_standard"]), "入金(遅い)": _d(c["payout_late"]),
        "申告額(USD・記録・参考)": _d(c["declared_usd"]), "備考": "; ".join(c["notes"]),
    } for c in cash]


def anomaly_rows(anoms: list[dict]) -> list[dict]:
    return [{"種類": ANOMALY_LABELS[a["kind"]], "提出番号": _d(a["submission"]), "いつから": _d(a["since"]),
             "経過日数": a["days"], "内容": a["text"]} for a in anoms]


def notice_text(notices: list[str], today: date, ongoing: int) -> str:
    if not notices:
        return f"変化なし（{today}）" + (f"。続いている異常 {ongoing} 件は 異常.csv。" if ongoing else "") + "\n"
    return f"# PSA の納期の見張り（{today}）\n\n" + "\n".join(f"- {n}" for n in notices) + "\n"


def _write(path: Path, rows: list[dict], header: list[str]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else header)
        w.writeheader()
        w.writerows(rows)


def run(event_paths: list[str], state_path: str, out_dir: str, today: date, cfg: dict | None = None,
        official: dict | None = None, save: bool = True, records_path: str | None = None) -> dict:
    """ファイルを読み、出力（CSV 5 つと知らせ）と state を書く。戻り値は計算結果（テストと確認用）。"""
    s = settings(cfg)
    lines: list[str] = []
    for p in event_paths:
        lines += Path(p).read_text(encoding="utf-8-sig").splitlines()
    events = parse_events(lines, s["timezone"])
    subs = build_submissions(events, s)
    if records_path:
        from . import records
        subs = apply_records(subs, records.load(records_path))
    t = turnaround(subs, s["recent_n"])
    fc = forecast(subs, t["recent"], today, s["min_samples"])
    anoms = anomalies(subs, events, t["recent"], today, s)
    cash = cash_forecast(subs, fc, billing_lag(subs, s["recent_n"]), today, s)
    sp = Path(state_path)
    prev = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None
    official = {**(s["official_days"] or {}), **(official or {})}
    state, notices = compare(prev, t["recent"], fc, anoms, official, today, s)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    _write(out / "提出一覧.csv", submission_rows(subs), ["提出番号"])
    _write(out / "所要日数.csv", turnaround_rows(t, official), ["区分"])
    _write(out / "返却見込み.csv", forecast_rows(fc), ["提出番号"])
    _write(out / "異常.csv", anomaly_rows(anoms), ["種類"])
    _write(out / "資金の見込み.csv", cash_rows(cash), ["提出番号"])
    text = notice_text(notices, today, len(anoms))
    (out / "知らせ.md").write_text(text, encoding="utf-8")
    if save:
        if notices:                       # 同じ日に 2 回実行して「変化なし」で上書きされても、知らせが残るように
            with open(out / "知らせ履歴.md", "a", encoding="utf-8") as f:
                f.write(text + "\n")
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"submissions": subs, "turnaround": t, "forecast": fc, "anomalies": anoms, "cash": cash,
            "notices": notices, "state": state, "text": text}
