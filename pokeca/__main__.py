"""使い方:
  python -m pokeca prices fetch [--shop シンソク]     買取表を各店のサイトから取得する
  python -m pokeca prices fetch-x [--limit 10]       X の投稿から買取情報を取得する（X_BEARER_TOKEN が必要）
  python -m pokeca prices import 買取表.csv          買取表を CSV から取り込む（列: shop,number,name,grade,price）
  python -m pokeca recommend [--out 推奨.csv]        推奨仕入れ上限の一覧
  python -m pokeca stock add 番号 名前 仕入れ値 [--from 店] [--on 日付]
  python -m pokeca stock list [--status 在庫]
  python -m pokeca stock set ID [--status ..] [--grade PSA10] [--cert ..] [--sold-to 店 --sold-price 円]
  python -m pokeca psa-export [--out 依頼.csv] [--mark 注文番号]   鑑定に出す在庫の一覧
  python -m pokeca sell-plan                         在庫ごとの最高値の買取店
  python -m pokeca stock-lists [--stock 在庫管理.xlsx] [--out 出力フォルダ]
                                                     在庫・入荷予定リスト（社内用・公開用・海外向け）を 1 回で出す
  python -m pokeca photo read 写真.jpg [写真2.jpg ..]  写真からカードを読み取って一覧にする（ANTHROPIC_API_KEY が必要）
  python -m pokeca photo match 写真.jpg [..]           1枚ずつ画像検索にかけて番号を補う（GOOGLE_VISION_API_KEY が必要）
  python -m pokeca photo sales                       読み取ったカードの PSA10 の成約を取得する（SCRYDEX_API_KEY が必要）
  python -m pokeca photo report                      一覧（CSV・HTML）を書き直す
  python -m pokeca psa-watch --events events.jsonl --state state.json --out 出力フォルダ
                                                     PSA の納期の見張り（書式は pokeca/psa/README.md）
  python -m pokeca psa-record --submission 番号 --date 日付 --plan Value --qty 10 [--declared 申告額] [--file 記録のCSV]
  python -m pokeca psa-record --submission 番号 --list "plan=Value; M3 061 x1; M3 045 x2"
                                                     PSA への提出の記録（プラン・枚数・申告額）を 1 件書く
  python -m pokeca psa-import psa_orders_*.json [--out 出力フォルダ]
                                                     PSA の注文一覧の取り込み（capture.js の JSON）を表と PSA10 率に直す
  python -m pokeca shiire-lookup --ledger 仕入れ行.csv --items 品目.txt [--pick high|newest] [--out 出力フォルダ]
                                                     帳簿の仕入れ行から、品名で仕入れ単価を拾って Excel に出す
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from .core import best_offers, per_card_costs, recommend, sell_plan
from .db import DB, STATUSES

ROOT = Path(__file__).resolve().parents[1]


def write_csv(path: str | None, rows: list[dict]) -> None:
    if not rows:
        print("該当なし")
        return
    f = open(path, "w", encoding="utf-8-sig", newline="") if path else sys.stdout
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    if path:
        f.close()
        print(f"{len(rows)}件を {path} に書き出しました")


def photo(args, cfg: dict) -> int:
    from dotenv import load_dotenv

    from .photo import report

    load_dotenv(ROOT / ".env")
    cards_path, sales_path = Path(args.dir) / "cards.json", Path(args.dir) / "sales.json"
    try:
        if args.sub == "read":
            from .photo import reader
            rows, cols = (int(v) for v in args.grid.lower().split("x")) if args.grid else (None, None)
            doc = report.load(cards_path, {"photos": []})
            for path in args.images:
                cards = reader.read_photo(path, rows=rows, cols=cols)
                name = Path(path).name
                doc["photos"] = [p for p in doc["photos"] if p["file"] != name] + [{"file": name, "cards": cards}]
                report.save(cards_path, doc)          # 1枚ごとに保存（途中で失敗しても読めた分は残す）
                print(f"{name}: {len(cards)}枚を読み取りました")
        elif args.sub == "match":
            from .photo import match
            doc = report.load(cards_path, {"photos": []})
            for path in args.images:
                ph = next((p for p in doc["photos"] if p["file"] == Path(path).name), None)
                if not ph:
                    print(f"{Path(path).name}: 先に photo read で読み取ってください")
                    continue
                n = match.match_photo(path, ph, redo=args.redo)
                report.save(cards_path, doc)
                print(f"{ph['file']}: 画像検索で番号を補えたカード {n}枚")
        elif args.sub == "sales":
            from .photo import sales
            doc = report.load(cards_path, {"photos": []})
            known = {} if args.refresh else report.load(sales_path, {})
            report.save(sales_path, sales.fetch(report.flatten(doc), sales.Scrydex(), known, args.limit))
    except RuntimeError as exc:
        print(exc)
        return 1
    doc = report.load(cards_path, {"photos": []})
    if not doc["photos"]:
        print(f"{cards_path} がありません。先に photo read を実行してください")
        return 1
    for p in report.write_all(args.dir, doc, report.load(sales_path, {}), float(cfg["usd_jpy"])):
        print(f"書き出し: {p}")
    return 0


def psa_watch(args, cfg: dict, parser) -> int:
    from datetime import date

    from .psa import watch

    wcfg = dict(cfg.get("psa_watch") or {})
    if args.recent is not None:
        wcfg["recent_n"] = args.recent
    if args.threshold is not None:
        wcfg["threshold_days"] = args.threshold
    official = {}
    for item in args.official:
        plan, _, days = item.partition("=")
        try:
            official[plan.strip()] = float(days)
        except ValueError:
            parser.error(f"--official は プラン=日数 の形で指定してください: {item}")
    today = date.fromisoformat(args.today) if args.today else datetime.now(ZoneInfo("Asia/Tokyo")).date()
    try:
        res = watch.run(args.events, args.state, args.out, today, wcfg, official, save=not args.no_save,
                        records_path=args.records)
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    print(res["text"], end="")
    print(f"提出 {len(res['submissions'])} 件、未返送の見込み {len(res['forecast'])} 件、"
          f"異常 {len(res['anomalies'])} 件。出力: {args.out}")
    if res["cash"]:
        print(watch.cash_summary(res["cash"]) + "。内訳は 資金の見込み.csv")
    return 0


def in_repo(path) -> bool:
    out = Path(path).expanduser().resolve()
    return out == ROOT or ROOT in out.parents


def psa_record(args, cfg: dict) -> int:
    from .psa import records

    if in_repo(args.file):
        print(f"記録の置き場所はリポジトリの外にしてください（提出番号や申告額が入るため）。例: --file {records.DEFAULT_PATH}")
        return 1
    today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
    plan, qty, notes = args.plan, args.qty, []
    try:
        if args.list is not None and args.list_file:
            raise ValueError("--list と --list-file は、どちらか片方にしてください")
        text = args.list
        if args.list_file:
            text = Path(args.list_file).expanduser().read_text(encoding="utf-8-sig")
        if text is not None:
            # 入力補助のリストからプランと枚数を拾う。手で渡した --plan / --qty があれば、そちらを採る。
            parsed = records.parse_list(text)
            print(f"入力リスト: {parsed['kinds']} 種類・合計 {parsed['qty']} 枚 / プラン {parsed['plan'] or '書かれていない'}")
            if qty is None:
                qty = parsed["qty"]
            elif qty != parsed["qty"]:
                notes.append(f"枚数は --qty の {qty} を記録しました（入力リストの合計は {parsed['qty']}）")
            if plan is None:
                plan = parsed["plan"] or None
            elif parsed["plan"] and plan.strip().lower() != parsed["plan"].lower():
                notes.append(f"プランは --plan の {plan} を記録しました（入力リストは {parsed['plan']}）")
        rec, updated = records.add(args.file, args.submission, args.date, plan, qty, args.declared,
                                   args.note, default_day=today)
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    for n in notes:
        print(f"注意: {n}。")
    plans = (cfg.get("psa_watch") or {}).get("plans_usd") or {}
    if rec["plan"] and plans and rec["plan"].lower() not in {p.lower() for p in plans}:
        print(f"注意: プラン {rec['plan']} は設定の単価表に無い名前です（あるのは {', '.join(plans)}）。そのまま記録しました。")
    show = lambda v: "未記入" if v in (None, "") else v
    print(f"{'書き換え' if updated else '記録'}: 提出 {rec['submission']} / 提出日 {rec['date']} / プラン {show(rec['plan'])} / "
          f"枚数 {show(rec['qty'])} / 申告額(USD) {show(rec['declared_usd'])} → {Path(args.file).expanduser()}")
    return 0


def psa_import(args) -> int:
    from .psa import orders

    out = Path(args.out).expanduser().resolve()
    if in_repo(out):
        print("出力先はリポジトリの外にしてください（注文番号や cert 番号が入るため）。例: --out ~/psa-import")
        return 1
    try:
        result = orders.parse(orders.load(args.json))
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    for path in orders.write(result, str(out)):
        print(f"書き出し: {path}")
    print(orders.summary(result))
    return 0


def stock_lists(args, cfg: dict, db, day: str) -> int:
    from . import stock_lists as sl

    out = Path(args.out).expanduser().resolve()
    if in_repo(out):
        print("出力先はリポジトリの外にしてください（在庫と買取価格が入るため）。例: --out ~/pokeca-lists")
        return 1
    scfg = cfg.get("stock_export") or {}
    fx = args.usd_jpy or scfg.get("usd_jpy") or cfg.get("usd_jpy")
    if not fx:
        print("為替（usd_jpy）を config/pokeca.yaml に入れてください")
        return 1
    if args.markup is not None or scfg.get("markup_rate") is not None:
        print("注意: 上乗せ率（--markup / stock_export.markup_rate）は使わなくなりました。値は無視します。"
              "海外向けの価格は、手残りが国内買取の最高値に合う額で出します（stock_export の haircut_rate など）。")

    def rate(arg, key):
        return float(arg if arg is not None else (scfg.get(key) or 0))

    haircut, fee, fixed = rate(args.haircut, "haircut_rate"), rate(args.fee_rate, "fee_rate"), rate(args.fixed_cost, "fixed_cost_jpy")
    try:
        sl.check_rates(haircut, fee, fixed)
    except ValueError as exc:
        print(exc)
        return 1
    try:
        items = sl.read_stock(args.stock) if args.stock else sl.from_db(db.stock())
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    if not items:
        print("在庫の一覧に行がありません")
        return 1
    best = best_offers(db.latest_prices())
    if not best:
        print("注意: 取得済みの買取価格がありません（先に prices fetch か prices import）。価格は空欄で出します。")
    result = sl.build(items, best, float(fx), haircut, fee, fixed, scfg.get("round_usd") or 1)
    for path in sl.write(result, out, day.replace("-", "")):
        print(f"書き出し: {path}")
    c = result["counts"]
    print(f"{c['rows']} 行（価格あり {c['priced']}、未照合 {c['unmatched']}、売却済などで除いた行 {c['skipped']}）。"
          f"型番なしでカード名から照合 {c['by_name']}、候補が複数 {c['ambiguous']}（未照合の内数）。"
          f"為替 {float(fx):g} 円/ドル、国内最高値から引く割合 {haircut:.1%}、率の費用 {fee:.1%}、固定費 {fixed:g} 円/枚")
    return 0


def shiire_lookup(args, cfg: dict) -> int:
    from . import shiire_lookup as sh

    out = Path(args.out).expanduser().resolve()
    if in_repo(out):
        print("出力先はリポジトリの外にしてください（仕入れ値と購入場所が入るため）。例: --out ~/pokeca-lists")
        return 1
    scfg = cfg.get("shiire_lookup") or {}
    columns = {k: v for k, v in {"date": args.col_date, "name": args.col_name, "amount": args.col_amount,
                                 "place": args.col_place, "zaiko": args.col_zaiko, "qty": args.col_qty}.items() if v}
    try:
        ledger = sh.read_ledger(args.ledger, columns, amount_is_total=args.amount_total)
        items = sh.read_items(args.items)
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    if not items:
        print("探したい品目の一覧に行がありません")
        return 1
    result = sh.lookup(ledger, items, pick=args.pick,
                       sold_words=args.sold_word or scfg.get("sold_words"),
                       submitted_words=args.submitted_word or scfg.get("submitted_words"))
    print(f"書き出し: {sh.write(result, out, args.pick)}")
    c = result["counts"]
    print(f"{c['rows']} 行（一致 {c['exact']}、おそらく {c['maybe']}、不明 {c['unknown']}、要確認 {c['check']}）。"
          f"帳簿 {c['ledger']} 行のうち、売却済みで除いた行 {c['sold']}、金額が空で除いた行 {c['no_amount']}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="pokeca")
    p.add_argument("--db", default=str(ROOT / "data" / "pokeca.db"))
    p.add_argument("--config", default=str(ROOT / "config" / "pokeca.yaml"))
    sub = p.add_subparsers(dest="cmd", required=True)

    prs = sub.add_parser("prices").add_subparsers(dest="sub", required=True)
    pr = prs.add_parser("import")
    pr.add_argument("csv")
    pr.add_argument("--day")
    fe = prs.add_parser("fetch")
    fe.add_argument("--shop", action="append", help="店を絞る（省略時は対応している全店）")
    fe.add_argument("--max-pages", type=int, help="動作確認用にページ数を制限する")
    fx = prs.add_parser("fetch-x")
    fx.add_argument("--limit", type=int, default=10, help="1店あたり読む投稿数の上限（課金は読んだ件数ぶん）")
    fx.add_argument("--unresolved", help="照合できなかった行を書き出す CSV")

    rec = sub.add_parser("recommend")
    rec.add_argument("--out")

    st = sub.add_parser("stock").add_subparsers(dest="sub", required=True)
    add = st.add_parser("add")
    for a in ("number", "name"):
        add.add_argument(a)
    add.add_argument("buy_price", type=float)
    add.add_argument("--from", dest="bought_from", default="")
    add.add_argument("--on")
    ls = st.add_parser("list")
    ls.add_argument("--status", choices=STATUSES)
    se = st.add_parser("set")
    se.add_argument("id", type=int)
    se.add_argument("--status", choices=STATUSES)
    for a in ("grade", "cert", "psa-order", "sold-to", "sold-on"):
        se.add_argument(f"--{a}")
    se.add_argument("--sold-price", type=float)

    ex = sub.add_parser("psa-export")
    ex.add_argument("--out")
    ex.add_argument("--mark", metavar="注文番号", help="書き出した在庫を「鑑定中」にし、費用を按分して記録する")

    sub.add_parser("sell-plan")

    sls = sub.add_parser("stock-lists")
    sls.add_argument("--stock", help="在庫の一覧（在庫管理の Excel か、同じ見出しの CSV）。省略時は stock で登録した在庫")
    sls.add_argument("--out", default="~/pokeca-lists", help="出力フォルダ（リポジトリの外に置く。既定は ~/pokeca-lists）")
    sls.add_argument("--usd-jpy", type=float, help="為替（円/ドル）。省略時は設定の値")
    sls.add_argument("--haircut", type=float, help="海外の手残りを、国内買取の最高値からどれだけ引いた額にするか（0.05 = 5%%）。省略時は設定の値")
    sls.add_argument("--fee-rate", type=float, help="受け取り時に率で引かれる費用（0.04 = 4%%）。省略時は設定の値")
    sls.add_argument("--fixed-cost", type=float, help="売り手が負担する 1 枚あたりの固定費（円）。省略時は設定の値")
    sls.add_argument("--markup", type=float, help="使わなくなった（古い上乗せ率）。指定しても無視する")

    ph = sub.add_parser("photo")
    ph.add_argument("--dir", default=str(ROOT / "data" / "pokeca_photo"), help="読み取り結果と一覧を置くフォルダ")
    phs = ph.add_subparsers(dest="sub", required=True)
    rd = phs.add_parser("read")
    rd.add_argument("images", nargs="+")
    rd.add_argument("--grid", metavar="行x列", help="並びが分かっているとき（例 3x8）。省略時は写真から判断する")
    mt = phs.add_parser("match")
    mt.add_argument("images", nargs="+")
    mt.add_argument("--redo", action="store_true", help="検索済みのカードもやり直す")
    sl = phs.add_parser("sales")
    sl.add_argument("--limit", type=int, default=5, help="1枚あたり残す成約の件数")
    sl.add_argument("--refresh", action="store_true", help="取得済みのカードも取り直す")
    phs.add_parser("report")

    pw = sub.add_parser("psa-watch")
    pw.add_argument("--events", nargs="+", required=True, help="メール 1 通 = 1 行の JSON Lines（リポジトリの外に置く）")
    pw.add_argument("--state", required=True, help="前回の基準を保存するファイル（リポジトリの外に置く）")
    pw.add_argument("--out", required=True, help="出力フォルダ（リポジトリの外に置く）")
    pw.add_argument("--today", help="今日の日付（省略時は日本時間の今日）")
    pw.add_argument("--recent", type=int, help="直近の実績に使う件数（既定は設定の recent_n = 10）")
    pw.add_argument("--threshold", type=float, help="延び・縮みを知らせる日数（既定は設定の threshold_days = 7）")
    pw.add_argument("--official", action="append", default=[], metavar="プラン=日数",
                    help="公式の目安日数を手で渡す（例 --official Value=45）。何度でも指定できる")
    pw.add_argument("--records", help="提出の記録の CSV（psa-record で書いたもの。リポジトリの外に置く）")
    pw.add_argument("--no-save", action="store_true", help="state を書き換えない（試しに動かすとき）")
    prc = sub.add_parser("psa-record")
    prc.add_argument("--file", default="~/psa-watch/提出の記録.csv", help="記録の CSV（リポジトリの外に置く）")
    prc.add_argument("--submission", required=True, help="提出番号（Submission #）")
    prc.add_argument("--date", help="提出した日（2030-01-05）。省略時は日本時間の今日")
    prc.add_argument("--plan", help="鑑定プランの名前（Value など）")
    prc.add_argument("--qty", type=int, help="枚数")
    prc.add_argument("--declared", type=float, help="申告額の合計（ドル）")
    prc.add_argument("--note", help="メモ")
    prc.add_argument("--list", help="入力補助のリスト（plan=Priority; M3 061 x1; ...）。プランと枚数をここから拾う")
    prc.add_argument("--list-file", help="入力補助のリストを書いたテキストファイル（リポジトリの外に置く）")
    pi = sub.add_parser("psa-import")
    pi.add_argument("json", nargs="+", help="capture.js が保存した psa_orders_*.json（何個でも）")
    pi.add_argument("--out", default="~/psa-import", help="出力フォルダ（リポジトリの外に置く。既定は ~/psa-import）")
    shl = sub.add_parser("shiire-lookup")
    shl.add_argument("--ledger", required=True, help="仕入れ行の CSV（リポジトリの外に置く）。列: date,name,amount,place,zaiko")
    shl.add_argument("--items", required=True, help="探したい品目の一覧（CSV: 品名,枚数 / テキスト: 1 行 1 品目、行末の ×2 は枚数）")
    shl.add_argument("--pick", choices=("high", "newest"), default="high",
                     help="high = 候補が複数なら高いほう（既定）。newest = 新しい仕入れから 1 枚ずつ当てる")
    shl.add_argument("--out", default="~/pokeca-lists", help="出力フォルダ（リポジトリの外に置く。既定は ~/pokeca-lists）")
    for key, label in (("date", "仕入日"), ("name", "品名"), ("amount", "金額"), ("place", "購入場所"),
                       ("zaiko", "売却・提出のメモ欄"), ("qty", "行の数量（無ければ 1）")):
        shl.add_argument(f"--col-{key}", metavar="列名", help=f"{label}の列名（既定 {key}）")
    shl.add_argument("--amount-total", action="store_true", help="数量の列があるとき、金額を行の合計として数量で割る（既定は単価として読む）")
    shl.add_argument("--sold-word", action="append", metavar="語", help="売却済みと見なすメモの語（何度でも。指定すると既定の語を置き換える）")
    shl.add_argument("--submitted-word", action="append", metavar="語", help="提出済みの印を付けるメモの語（何度でも。指定すると既定の語を置き換える）")
    args = p.parse_args(argv)

    if args.cmd == "psa-import":
        return psa_import(args)
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    if args.cmd == "photo":
        return photo(args, cfg)
    if args.cmd == "psa-watch":
        return psa_watch(args, cfg, p)
    if args.cmd == "psa-record":
        return psa_record(args, cfg)
    if args.cmd == "shiire-lookup":
        return shiire_lookup(args, cfg)
    db = DB(args.db)
    today = datetime.now(ZoneInfo("Asia/Tokyo")).date().isoformat()

    if args.cmd == "prices" and args.sub == "fetch":
        from .shops import fetch_all
        failed = fetch_all(db, today, args.shop, args.max_pages)
        return 1 if failed else 0
    elif args.cmd == "prices" and args.sub == "fetch-x":
        from .shops import fetch_x
        try:
            unresolved = fetch_x(db, cfg, today, args.limit)
        except RuntimeError as exc:
            print(exc)
            return 1
        if unresolved:
            write_csv(args.unresolved, [{"店": u["shop"], "投稿のカード名": u["name"], "グレード": u["grade"],
                                         "価格": u["price"], "候補の番号": " ".join(u["candidates"])} for u in unresolved])
    elif args.cmd == "prices":
        print(f"{db.import_prices(args.csv, args.day or today)}行を取り込みました")
    elif args.cmd == "recommend":
        best = best_offers(db.latest_prices())
        rows = [r for r in (recommend(c, best, cfg) for c in sorted({k[0] for k in best})) if r]
        # 「推奨上限 − 未鑑定の買取価格」が大きい順（未鑑定の買取が無いカードは後ろ）。
        # 買取店が未鑑定で買う値段より推奨上限が高いカードほど、仕入れて鑑定に出す余地がある。
        gap = lambda r: r["max_buy"] - r["raw_price"] if r["raw_price"] else None
        rows.sort(key=lambda r: (gap(r) is None, -(gap(r) or 0), -r["max_buy"]))
        yen = lambda v: round(v) if v else ""
        write_csv(args.out, [{
            "カード名": r["name"], "番号": r["card_key"].split("|")[0],
            "PSA10買取": yen(r["psa10_price"]), "PSA10最高値の店": r["psa10_shop"],
            "PSA9の見込み": yen(r["psa9_value"]), "未鑑定買取": yen(r["raw_price"]),
            "期待売値": yen(r["expected_sale"]), "1枚の費用": yen(r["costs"]),
            "推奨仕入れ上限": yen(r["max_buy"]), "上限−未鑑定買取": yen(gap(r)) if gap(r) is not None else "",
            "PSA10なら利益(仕入れ前)": yen(r["profit_if_psa10"]),
            "鑑定する価値": {True: "あり", False: "なし", None: "未鑑定価格なし"}[r["worth_grading"]],
        } for r in rows])
    elif args.cmd == "stock" and args.sub == "add":
        i = db.add_stock(args.number, args.name, args.buy_price, args.on or today, args.bought_from)
        print(f"在庫ID {i} で登録しました")
    elif args.cmd == "stock" and args.sub == "list":
        write_csv(None, db.stock(args.status))
    elif args.cmd == "stock" and args.sub == "set":
        fields = {k: v for k, v in {
            "status": args.status, "grade": args.grade, "cert": args.cert, "psa_order": args.psa_order,
            "sold_to": args.sold_to, "sold_on": args.sold_on, "sold_price": args.sold_price}.items() if v is not None}
        if not fields:
            p.error("変更する項目を指定してください")
        db.update_stock(args.id, **fields)
        print(f"在庫ID {args.id} を更新しました")
    elif args.cmd == "psa-export":
        best = best_offers(db.latest_prices())
        items = [s for s in db.stock("在庫") if s["grade"] == "RAW"]
        rows = [{
            "stock_id": s["id"], "card_key": s["card_key"], "name": s["name"],
            # 申告価額の目安: PSA10 の最高買取（無ければ仕入れ値）をドル換算
            "declared_value_usd": round(best.get((s["card_key"], "PSA10"), {}).get("price", s["buy_price"]) / float(cfg["usd_jpy"])),
        } for s in items]
        write_csv(args.out, rows)
        if args.mark:
            cost = per_card_costs(cfg).total
            for s in items:
                db.update_stock(s["id"], status="鑑定中", psa_order=args.mark, extra_cost=s["extra_cost"] + cost)
            print(f"{len(items)}件を鑑定中（注文 {args.mark}）にしました")
    elif args.cmd == "stock-lists":
        return stock_lists(args, cfg, db, today)
    elif args.cmd == "sell-plan":
        best = best_offers(db.latest_prices())
        items = [s for s in db.stock() if s["status"] in ("在庫", "返却済")]
        plan = sell_plan(items, best)
        write_csv(None, [{k: r[k] for k in ("id", "name", "grade", "cost_basis", "shop", "price", "profit")} for r in plan])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
