import sys, datetime, csv, io, pathlib
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.formatting.rule import FormulaRule
from openpyxl.utils import get_column_letter as L

# --unopened-csv パス: 「未開封・漫画」に流し込む CSV(区分, 品名, 数量, 仕入れ単価, 備考)。実データなのでリポジトリの外のパスだけ受け付ける。
REPO = pathlib.Path(__file__).resolve().parents[2]
def outside_repo(path, what):
    p = pathlib.Path(path).expanduser().resolve()
    if p == REPO or REPO in p.parents: sys.exit(f"{what}はリポジトリの外に置いてください(実データを公開リポジトリに入れないため): {p}")
    return p
def num(v, line, name):
    t = str(v or "").strip().replace(",", "").replace("，", "").replace("円", "").replace("¥", "").replace("￥", "")
    if t == "": return None
    try: f = float(t)
    except ValueError: sys.exit(f"CSV の {line} 行目: {name}が数字ではありません: {v}")
    return int(f) if f == int(f) else f
def read_unopened(path):
    p = outside_repo(path, "未開封・漫画の CSV")
    raw = p.read_bytes()
    try: text = raw.decode("utf-8-sig")
    except UnicodeDecodeError: text = raw.decode("cp932")
    rd = csv.DictReader(io.StringIO(text, newline=""))
    heads = [(h or "").strip() for h in (rd.fieldnames or [])]
    if "品名" not in heads: sys.exit("CSV の 1 行目に見出し(区分, 品名, 数量, 仕入れ単価, 備考)が必要です。")
    out = []
    for line, row in enumerate(rd, 2):
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items() if not isinstance(v, list)}
        if not row.get("品名"): continue
        out.append((row.get("区分", ""), row["品名"], num(row.get("数量"), line, "数量"), num(row.get("仕入れ単価"), line, "仕入れ単価"), row.get("備考", "")))
    return out
UNOPENED = []
if "--unopened-csv" in sys.argv:
    k = sys.argv.index("--unopened-csv")
    if k + 1 >= len(sys.argv): sys.exit("--unopened-csv のあとに CSV のパスを書いてください。")
    UNOPENED = read_unopened(sys.argv[k + 1]); del sys.argv[k:k + 2]
def option(name, what):
    if name not in sys.argv: return None
    k = sys.argv.index(name)
    if k + 1 >= len(sys.argv): sys.exit(f"{name} のあとに{what}を書いてください。")
    v = sys.argv[k + 1]; del sys.argv[k:k + 2]
    return v
# --stocktake-date 2027-12-31: 「棚卸」の基準日(既定は「年」の 12/31)。 --usd-jpy 160: 鑑定費のドル→円のレート(既定は config/pokeca.yaml の usd_jpy)。
STOCKTAKE = option("--stocktake-date", "基準日(例 2027-12-31)")
USD_JPY = option("--usd-jpy", "ドル→円のレート(例 160)")
if len(sys.argv) < 2: sys.exit("使い方: python pokeca/zaiko_excel/build.py 出力.xlsx [担当者] [販売経路] [年] [--unopened-csv パス] [--stocktake-date 年-月-日] [--usd-jpy レート]")

YEAR = int(sys.argv[4]) if len(sys.argv) > 4 else 2027; N = 3000; NP = 200; NU = 500; R0 = 3
NL = 40          # 「設定」の一覧 1 本に入れられる行数(6 行目から)
FEE_YEN = 1000   # 鑑定費は、この額より小さければドル、以上なら円とみなす
if STOCKTAKE is None: STOCKTAKE = datetime.date(YEAR, 12, 31)
else:
    try: STOCKTAKE = datetime.date.fromisoformat(STOCKTAKE.replace("/", "-"))
    except ValueError: sys.exit(f"--stocktake-date は 年-月-日 で書いてください(例 2027-12-31): {STOCKTAKE}")
if USD_JPY is None:
    import yaml
    USD_JPY = (yaml.safe_load((REPO / "config" / "pokeca.yaml").read_text(encoding="utf-8")) or {}).get("usd_jpy")
try: USD_JPY = float(USD_JPY)
except (TypeError, ValueError): sys.exit(f"ドル→円のレートが数字ではありません(--usd-jpy か config/pokeca.yaml の usd_jpy): {USD_JPY}")
if USD_JPY <= 0: sys.exit("ドル→円のレートは 0 より大きい数字にしてください。")
if USD_JPY == int(USD_JPY): USD_JPY = int(USD_JPY)
BUYERS = sys.argv[2].split(",") if len(sys.argv) > 2 else ["担当A", "担当B", "担当C"]
CHANNELS = sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else None
F = "Meiryo UI"
thin = Side(style="thin", color="D0D5DD"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
def fill(c): return PatternFill("solid", fgColor=c)
C_BASE, C_BUY, C_PSA, C_SELL, C_RES = "344054", "1D4ED8", "B45309", "047857", "6D28D9"
T_BUY, T_PSA, T_SELL, T_AUTO = "EFF6FF", "FFF7ED", "ECFDF5", "F2F4F7"

wb = Workbook()
# ---------- 設定 ----------
DEFAULT_CHANNELS = ["メルカリ", "スニダン", "店頭買取", "郵送買取", "PSA Vault", "eBay", "個人売買", "その他"]
st = wb.active; st.title = "設定"
lists = [("仕入れた人", BUYERS + [""] * (8 - len(BUYERS))),
         ("種別", ["中古", "新品", "鑑定品", "パック・BOX"]),
         ("提出先", ["PSA アメリカ", "PSA 日本", "代行業者"]),
         ("プラン", ["バルク", "バリュー", "レギュラー", "Priority", "Express", "Super Express"]),
         ("グレード", ["PSA10", "PSA9", "PSA8", "PSA7以下", "鑑定不可"]),
         ("販売経路", (CHANNELS or DEFAULT_CHANNELS)[:NL]),
         ("区分(未開封・漫画)", ["ボックス", "パック", "セット", "漫画", "その他"])]
st["A1"] = "設定"; st["A1"].font = Font(name=F, bold=True, size=14)
st["A2"] = "年"; st["B2"] = YEAR; st["C2"] = "← 月次の集計に使う年"
st["A3"] = f"下の一覧を書き換えると、各シートのプルダウンの選択肢が変わります。行は足しても構いません({5 + NL}行目まで)。"
for i, (name, vals) in enumerate(lists):
    c = 1 + i * 2
    h = st.cell(5, c, name); h.font = Font(name=F, bold=True, color="FFFFFF"); h.fill = fill(C_BASE)
    for j, v in enumerate(vals): st.cell(6 + j, c, v)
    st.column_dimensions[L(c)].width = 22; st.column_dimensions[L(c + 1)].width = 3
def rng(i): c = L(1 + i * 2); return f"設定!${c}${6}:${c}${5 + NL}"
for row in st.iter_rows():
    for c in row:
        if not c.font.bold: c.font = Font(name=F)

# ---------- 在庫台帳 ----------
ws = wb.create_sheet("在庫台帳", 0)
cols = [("在庫番号", 13, "base"), ("状態", 13, "auto"), ("仕入日", 12, "buy"), ("仕入れた人", 11, "buy"), ("カード名", 30, "buy"),
        ("型番", 12, "buy"), ("種別", 9, "buy"), ("購入金額", 11, "buy"), ("仕入送料", 9, "buy"), ("購入場所", 22, "buy"),
        ("過去の鑑定費", 11, "psa"), ("提出ID", 16, "psa"), ("鑑定料(1枚)", 11, "psa"), ("グレード", 10, "psa"), ("認定番号", 12, "psa"),
        ("売却日", 12, "sell"), ("販売経路", 16, "sell"), ("販売金額", 11, "sell"), ("販売手数料", 10, "sell"), ("売却送料", 9, "sell"),
        ("利益", 11, "auto"), ("メモ", 30, "base")]
grp = {"base": ("", C_BASE, None), "auto": ("自動", C_RES, T_AUTO), "buy": ("① 仕入れ", C_BUY, T_BUY), "psa": ("② PSA", C_PSA, T_PSA), "sell": ("③ 売却", C_SELL, T_SELL)}
for i, (name, w, g) in enumerate(cols, 1):
    t, col, tint = grp[g]
    a = ws.cell(1, i, t); a.fill = fill(col); a.font = Font(name=F, bold=True, color="FFFFFF", size=10); a.alignment = Alignment(horizontal="center")
    b = ws.cell(2, i, name); b.fill = fill(col); b.font = Font(name=F, bold=True, color="FFFFFF"); b.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); b.border = box
    ws.column_dimensions[L(i)].width = w
ws.row_dimensions[2].height = 30
# 列の位置は見出しの名前から引く(列を足しても式がずれないように)。X["購入金額"] → "H"
CI = {name: i for i, (name, w, g) in enumerate(cols, 1)}; X = {name: L(i) for name, i in CI.items()}
def span(g): ii = [i for i, c in enumerate(cols, 1) if c[2] == g]; return f"{L(ii[0])}1:{L(ii[-1])}1"
for g in ("buy", "psa", "sell"): ws.merge_cells(span(g))
last = R0 + N - 1
money = {CI[n] for n in ("購入金額", "仕入送料", "販売金額", "販売手数料", "売却送料", "利益")}; dates = {CI["仕入日"], CI["売却日"]}
xS, xN, xH, xI, xK, xL, xM, xG, xP, xR, xF, xT, xU = (X[n] for n in ("状態", "カード名", "購入金額", "仕入送料", "過去の鑑定費", "提出ID", "鑑定料(1枚)", "グレード", "売却日", "販売金額", "販売手数料", "売却送料", "利益"))
for r in range(R0, last + 1):
    ws.cell(r, 1, f"{YEAR}-{r - R0 + 1:04d}")
    ws.cell(r, CI["状態"], f'=IF({xN}{r}="","",IF({xR}{r}<>"","売却済",IF({xG}{r}<>"","鑑定済",IF({xL}{r}<>"",IF(IFERROR(INDEX(PSA提出!$L$3:$L${R0+NP-1},MATCH({xL}{r},PSA提出!$A$3:$A${R0+NP-1},0))&"","")="","鑑定中","返却済"),"在庫"))))')
    ws.cell(r, CI["鑑定料(1枚)"], f'=IF({xL}{r}="","",IFERROR(INDEX(PSA提出!$K$3:$K${R0+NP-1},MATCH({xL}{r},PSA提出!$A$3:$A${R0+NP-1},0)),""))')
    ws.cell(r, CI["利益"], f'=IF({xR}{r}="","",{xR}{r}-N({xF}{r})-N({xT}{r})-N({xH}{r})-N({xI}{r})-N({xM}{r})-N({xK}{r}))')
    for i, (name, w, g) in enumerate(cols, 1):
        c = ws.cell(r, i); c.font = Font(name=F, size=10, bold=(i in (1, CI["利益"])), color=("667085" if i == 1 else "000000")); c.border = box
        tint = grp[g][2]
        if tint: c.fill = fill(tint)
        if i in money: c.number_format = '#,##0;[Red]-#,##0'
        if i in dates: c.number_format = "yyyy/m/d"
        if name in ("過去の鑑定費", "鑑定料(1枚)"): c.number_format = "#,##0.00"   # ドルで入れることがあるので小数まで見せる
        if name in ("状態", "仕入れた人", "種別", "グレード"): c.alignment = Alignment(horizontal="center")
ws.freeze_panes = "F3"; ws.auto_filter.ref = f"A2:{L(len(cols))}{last}"
def dv(sheet, ref, formula, allow_other=False):
    d = DataValidation(type="list", formula1=formula, allow_blank=True)
    if allow_other: d.showErrorMessage = False
    else: d.errorTitle = "一覧から選んでください"; d.error = "選択肢は「設定」シートで変えられます。"
    sheet.add_data_validation(d); d.add(ref)
def whole_col(name): return f"{X[name]}{R0}:{X[name]}{last}"
dv(ws, whole_col("仕入れた人"), "=" + rng(0)); dv(ws, whole_col("種別"), "=" + rng(1))
dv(ws, whole_col("提出ID"), f"=PSA提出!$A$3:$A${R0+NP-1}"); dv(ws, whole_col("グレード"), "=" + rng(4)); dv(ws, whole_col("販売経路"), "=" + rng(5), True)
d = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True); d.errorTitle = "金額を入れてください"; d.error = "前の提出で払った鑑定費を、数字で入れます(ドルでも円でも可)。"; ws.add_data_validation(d); d.add(whole_col("過去の鑑定費"))
for ref in (whole_col("仕入日"), whole_col("売却日")):
    d = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=True); d.errorTitle = "日付を入れてください"; d.error = "例: 2027/1/5"; ws.add_data_validation(d); d.add(ref)
whole = f"A{R0}:{L(len(cols))}{last}"
for txt, bg, fg in (("売却済", "E4E7EC", "667085"), ("鑑定中", "FFEDD5", "9A3412"), ("返却済", "FEF9C3", "854D0E"), ("鑑定済", "DCFCE7", "166534"), ("在庫", "DBEAFE", "1E40AF")):
    ws.conditional_formatting.add(f"B{R0}:B{last}", FormulaRule(formula=[f'$B{R0}="{txt}"'], fill=fill(bg), font=Font(name=F, bold=True, color=fg)))
ws.conditional_formatting.add(f"C{R0}:{L(len(cols))}{last}", FormulaRule(formula=[f'$B{R0}="売却済"'], font=Font(name=F, color="98A2B3")))
ws.conditional_formatting.add(whole_col("利益"), FormulaRule(formula=[f'AND(ISNUMBER(${xU}{R0}),${xU}{R0}<0)'], font=Font(name=F, bold=True, color="B42318")))

# ---------- 未開封・漫画 ----------
SU = "'未開封・漫画'"
us = wb.create_sheet("未開封・漫画", 1)
ucols = [("区分", 10, "buy"), ("品名", 36, "buy"), ("数量", 8, "buy"), ("仕入れ単価", 11, "buy"), ("仕入れ額", 12, "auto"), ("仕入れ日", 12, "buy"),
         ("仕入れ先", 22, "buy"), ("保管場所", 16, "buy"), ("状態", 10, "auto"), ("売却日", 12, "sell"), ("販売経路", 16, "sell"), ("売却額", 11, "sell"), ("備考", 30, "base")]
for i, (name, w, g) in enumerate(ucols, 1):
    t, col, tint = grp[g]
    a = us.cell(1, i, t); a.fill = fill(col); a.font = Font(name=F, bold=True, color="FFFFFF", size=10); a.alignment = Alignment(horizontal="center")
    b = us.cell(2, i, name); b.fill = fill(col); b.font = Font(name=F, bold=True, color="FFFFFF"); b.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); b.border = box
    us.column_dimensions[L(i)].width = w
us.row_dimensions[2].height = 30
for ref in ("A1:D1", "F1:H1", "J1:L1"): us.merge_cells(ref)
ul = R0 + NU - 1
if len(UNOPENED) > NU: sys.exit(f"CSV の行が多すぎます({len(UNOPENED)} 行。上限 {NU} 行)。")
for r in range(R0, ul + 1):
    us.cell(r, 5, f'=IF(OR(C{r}="",D{r}=""),"",C{r}*D{r})')
    us.cell(r, 9, f'=IF(B{r}="","",IF(L{r}<>"","売却済","在庫"))')
    for i, (name, w, g) in enumerate(ucols, 1):
        c = us.cell(r, i); c.font = Font(name=F, size=10, bold=(i == 5)); c.border = box
        tint = grp[g][2]
        if tint: c.fill = fill(tint)
        if i in (3, 4, 5, 12): c.number_format = '#,##0;[Red]-#,##0'
        if i in (6, 10): c.number_format = "yyyy/m/d"
        if i in (1, 9): c.alignment = Alignment(horizontal="center")
for k, (kind, name, qty, price, memo) in enumerate(UNOPENED):
    for i, v in ((1, kind), (2, name), (3, qty), (4, price), (13, memo)):
        if v not in (None, ""): us.cell(R0 + k, i, v)
us.freeze_panes = "C3"; us.auto_filter.ref = f"A2:{L(len(ucols))}{ul}"
dv(us, f"A{R0}:A{ul}", "=" + rng(6)); dv(us, f"K{R0}:K{ul}", "=" + rng(5), True)
for ref in (f"F{R0}:F{ul}", f"J{R0}:J{ul}"):
    d = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=True); d.errorTitle = "日付を入れてください"; d.error = "例: 2027/1/5"; us.add_data_validation(d); d.add(ref)
for txt, bg, fg in (("売却済", "E4E7EC", "667085"), ("在庫", "DBEAFE", "1E40AF")):
    us.conditional_formatting.add(f"I{R0}:I{ul}", FormulaRule(formula=[f'$I{R0}="{txt}"'], fill=fill(bg), font=Font(name=F, bold=True, color=fg)))
us.conditional_formatting.add(f"A{R0}:M{ul}", FormulaRule(formula=[f'$I{R0}="売却済"'], font=Font(name=F, color="98A2B3")))

# ---------- PSA提出 ----------
ps = wb.create_sheet("PSA提出", 2)
pc = [("提出ID", 18, "in"), ("提出日", 11, "in"), ("提出先", 13, "in"), ("プラン", 13, "in"), ("注文番号", 13, "in"), ("鑑定料", 11, "in"), ("送料", 10, "in"), ("関税・その他", 12, "in"),
      ("費用の合計", 12, "auto"), ("枚数", 7, "auto"), ("1枚あたり", 10, "auto"), ("返却日", 11, "in"), ("状態", 10, "auto"), ("PSA10", 8, "auto"), ("PSA10率", 9, "auto"), ("メモ", 30, "in")]
ps["A1"] = "提出を1行で登録 →「在庫台帳」の提出IDで選ぶと、鑑定料が枚数で割られて各カードに入ります。提出IDは自由な名前で構いません(例: 0105レギュラー)。"
ps["A1"].font = Font(name=F, size=10, color="475467")
for i, (name, w, g) in enumerate(pc, 1):
    b = ps.cell(2, i, name); b.fill = fill(C_PSA if g == "in" else C_RES); b.font = Font(name=F, bold=True, color="FFFFFF"); b.alignment = Alignment(horizontal="center", vertical="center"); b.border = box
    ps.column_dimensions[L(i)].width = w
pl = R0 + NP - 1
for r in range(R0, pl + 1):
    ps.cell(r, 9, f'=IF(A{r}="","",N(F{r})+N(G{r})+N(H{r}))')
    ps.cell(r, 10, f'=IF(A{r}="","",COUNTIF(在庫台帳!${xL}${R0}:${xL}${last},A{r}))')
    ps.cell(r, 11, f'=IF(OR(A{r}="",N(J{r})=0),"",ROUND(I{r}/J{r},0))')
    ps.cell(r, 13, f'=IF(A{r}="","",IF(L{r}<>"","返却済","鑑定中"))')
    ps.cell(r, 14, f'=IF(A{r}="","",COUNTIFS(在庫台帳!${xL}${R0}:${xL}${last},A{r},在庫台帳!${xG}${R0}:${xG}${last},"PSA10"))')
    ps.cell(r, 15, f'=IF(OR(A{r}="",N(J{r})=0,L{r}=""),"",N{r}/J{r})')
    for i, (name, w, g) in enumerate(pc, 1):
        c = ps.cell(r, i); c.font = Font(name=F, size=10); c.border = box; c.fill = fill(T_PSA if g == "in" else T_AUTO)
        if i in (6, 7, 8, 9, 11): c.number_format = "#,##0"
        if i in (2, 12): c.number_format = "yyyy/m/d"
        if i == 15: c.number_format = "0%"
ps.freeze_panes = "B3"
dv(ps, f"C{R0}:C{pl}", "=" + rng(2), True); dv(ps, f"D{R0}:D{pl}", "=" + rng(3), True)
ps.conditional_formatting.add(f"M{R0}:M{pl}", FormulaRule(formula=[f'$M{R0}="鑑定中"'], fill=fill("FFEDD5"), font=Font(name=F, bold=True, color="9A3412")))

# ---------- 月次 ----------
ms = wb.create_sheet("月次", 3)
ms["A1"] = '=設定!B2&"年 月次のまとめ"'; ms["A1"].font = Font(name=F, bold=True, size=14)
ms["A2"] = "仕入れは仕入日、鑑定費は提出日、売上と利益は売却日の月に入ります。すべて自動です(入力しません)。"; ms["A2"].font = Font(name=F, size=10, color="475467")
hd = ["月", "仕入れ合計", "仕入れ枚数"] + [None] * 8 + ["鑑定費(提出分)", "売上合計", "販売手数料", "売却送料", "利益(売却分)", "売却枚数"]
T = lambda col: f"在庫台帳!${col}${R0}:${col}${last}"
for i, h in enumerate(hd, 1):
    c = ms.cell(4, i)
    if 4 <= i <= 11: c.value = f'=IF(設定!$A${6 + i - 4}="","",設定!$A${6 + i - 4}&" 仕入れ")'
    else: c.value = h
    c.fill = fill(C_BUY if i <= 11 else C_PSA if i == 12 else C_SELL); c.font = Font(name=F, bold=True, color="FFFFFF", size=10); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = box
    ms.column_dimensions[L(i)].width = 7 if i == 1 else 13
ms.row_dimensions[4].height = 32
for m in range(1, 13):
    r = 4 + m; a = f'">="&DATE(設定!$B$2,{m},1)'; b = f'"<"&DATE(設定!$B$2,{m + 1},1)'
    ms.cell(r, 1, f"{m}月")
    ms.cell(r, 2, f'=SUMIFS({T("H")},{T("C")},{a},{T("C")},{b})+SUMIFS({T("I")},{T("C")},{a},{T("C")},{b})')
    ms.cell(r, 3, f'=COUNTIFS({T("C")},{a},{T("C")},{b})')
    for k in range(8):
        ms.cell(r, 4 + k, f'=IF(設定!$A${6 + k}="","",SUMIFS({T("H")},{T("C")},{a},{T("C")},{b},{T("D")},設定!$A${6 + k})+SUMIFS({T("I")},{T("C")},{a},{T("C")},{b},{T("D")},設定!$A${6 + k}))')
    P = lambda col: f"PSA提出!${col}${R0}:${col}${pl}"
    ms.cell(r, 12, f'=SUMIFS({P("I")},{P("B")},{a},{P("B")},{b})')
    for k, col in enumerate((xR, xF, xT, xU)): ms.cell(r, 13 + k, f'=SUMIFS({T(col)},{T(xP)},{a},{T(xP)},{b})')
    ms.cell(r, 17, f'=COUNTIFS({T(xP)},{a},{T(xP)},{b},{T(xR)},"<>")')
ms.cell(17, 1, "合計")
for i in range(2, 18): ms.cell(17, i, f'=IF(COUNT({L(i)}5:{L(i)}16)=0,"",SUM({L(i)}5:{L(i)}16))')
for r in range(5, 18):
    for i in range(1, 18):
        c = ms.cell(r, i); c.font = Font(name=F, size=10, bold=(r == 17 or i in (1, 16))); c.border = box; c.number_format = '#,##0;[Red]-#,##0'
        if r == 17: c.fill = fill("F2F4F7")
ms.freeze_panes = "B5"

# ---------- 在庫まとめ(棚卸し) ----------
ss = wb.create_sheet("在庫まとめ", 4)
ss["A1"] = "在庫まとめ(棚卸し)"; ss["A1"].font = Font(name=F, bold=True, size=14)
ss["A2"] = "いま手元や PSA にあるカードの枚数と原価です。原価 = 購入金額 + 仕入送料 + 鑑定料(過去の鑑定費を含む。ドルで入れた分は「棚卸」シートのレートで円に直す)。すべて自動です。"; ss["A2"].font = Font(name=F, size=10, color="475467")
for i, h in enumerate(["状態", "枚数", "購入金額+送料", "鑑定料", "原価の合計"], 1):
    c = ss.cell(4, i, h); c.fill = fill(C_BASE); c.font = Font(name=F, bold=True, color="FFFFFF"); c.alignment = Alignment(horizontal="center"); c.border = box
sts = ["在庫", "鑑定中", "返却済", "鑑定済"]
RATE = "棚卸!$B$4"
def fee_yen(cond):
    """過去の鑑定費と鑑定料(1枚)の合計を円で。FEE_YEN 未満の値はドルとみなしてレートを掛け、以上は円のまま足す。"""
    usd = "+".join(f'SUMIFS({T(c)},{cond},{T(c)},"<{FEE_YEN}")' for c in (xK, xM))
    yen = "+".join(f'SUMIFS({T(c)},{cond},{T(c)},">={FEE_YEN}")' for c in (xK, xM))
    return f"ROUND(({usd})*{RATE}+{yen},0)"
for k, s in enumerate(sts):
    r = 5 + k; ss.cell(r, 1, s)
    ss.cell(r, 2, f'=COUNTIF({T("B")},A{r})'); ss.cell(r, 3, f'=SUMIFS({T("H")},{T("B")},A{r})+SUMIFS({T("I")},{T("B")},A{r})')
    ss.cell(r, 4, "=" + fee_yen(f'{T("B")},A{r}')); ss.cell(r, 5, f"=C{r}+D{r}")
ss.cell(9, 1, "未売却の合計(期末在庫)")
for i in range(2, 6): ss.cell(9, i, f"=SUM({L(i)}5:{L(i)}8)")
ss.cell(10, 1, "売却済(参考)"); ss.cell(10, 2, f'=COUNTIF({T("B")},"売却済")')
ss.cell(12, 1, "仕入れた人ごとの未売却"); ss.cell(12, 1).font = Font(name=F, bold=True)
for i, h in enumerate(["仕入れた人", "枚数", "購入金額+送料", "鑑定料", "原価の合計"], 1):
    c = ss.cell(13, i, h); c.fill = fill(C_BUY); c.font = Font(name=F, bold=True, color="FFFFFF"); c.alignment = Alignment(horizontal="center"); c.border = box
for k in range(8):
    r = 14 + k; ss.cell(r, 1, f'=IF(設定!$A${6 + k}="","",設定!$A${6 + k})')
    ne = f'{T("B")},"<>売却済",{T("E")},"<>"'
    ss.cell(r, 2, f'=IF(A{r}="","",COUNTIFS({T("D")},A{r},{ne}))')
    ss.cell(r, 3, f'=IF(A{r}="","",SUMIFS({T("H")},{T("D")},A{r},{ne})+SUMIFS({T("I")},{T("D")},A{r},{ne}))')
    cond = T("D") + f",A{r}," + ne
    ss.cell(r, 4, f'=IF(A{r}="","",{fee_yen(cond)})'); ss.cell(r, 5, f'=IF(A{r}="","",C{r}+D{r})')
for r in list(range(5, 11)) + list(range(14, 22)):
    for i in range(1, 6):
        c = ss.cell(r, i); c.font = Font(name=F, size=10, bold=(r == 9)); c.border = box; c.number_format = "#,##0"
        if r == 9: c.fill = fill("FEF9C3")
# 未開封・漫画(在庫の行だけ)。上のカードの集計とは別に数える。
U = lambda col: f"{SU}!${col}${R0}:${col}${ul}"
ss.cell(23, 1, "未開封・漫画(在庫の行だけ。カードの集計とは別)"); ss.cell(23, 1).font = Font(name=F, bold=True)
for i, h in enumerate(["区分", "品目数", "数量", "仕入れ額"], 1):
    c = ss.cell(24, i, h); c.fill = fill(C_BUY); c.font = Font(name=F, bold=True, color="FFFFFF"); c.alignment = Alignment(horizontal="center"); c.border = box
for k in range(10):
    r = 25 + k; ss.cell(r, 1, f'=IF(設定!$M${6 + k}="","",設定!$M${6 + k})')
    ss.cell(r, 2, f'=IF(A{r}="","",COUNTIFS({U("A")},A{r},{U("I")},"在庫"))')
    ss.cell(r, 3, f'=IF(A{r}="","",SUMIFS({U("C")},{U("A")},A{r},{U("I")},"在庫"))')
    ss.cell(r, 4, f'=IF(A{r}="","",SUMIFS({U("E")},{U("A")},A{r},{U("I")},"在庫"))')
ss.cell(35, 1, "合計(区分が空・一覧に無い行も含む)")
ss.cell(35, 2, f'=COUNTIF({U("I")},"在庫")'); ss.cell(35, 3, f'=SUMIFS({U("C")},{U("I")},"在庫")'); ss.cell(35, 4, f'=SUMIFS({U("E")},{U("I")},"在庫")')
ss.cell(36, 1, "売却済(参考)"); ss.cell(36, 2, f'=COUNTIF({U("I")},"売却済")')
for r in range(25, 37):
    for i in range(1, 5):
        c = ss.cell(r, i); c.font = Font(name=F, size=10, bold=(r == 35)); c.border = box; c.number_format = "#,##0"
        if r == 35: c.fill = fill("FEF9C3")
ss.column_dimensions["A"].width = 34
for col in "BCDE": ss.column_dimensions[col].width = 15

# ---------- 棚卸 ----------
# 棚卸額 = 仕入れ値(購入金額) + すでに払った鑑定費。鑑定中のカードの今回の鑑定料は、まだ払っていないので足さない。
tn = wb.create_sheet("棚卸", 5)
TD0 = 17; TDL = TD0 + N - 1; OFF = TD0 - R0          # 明細は 17 行目から。在庫台帳の r 行目 → 棚卸の r + OFF 行目
tn["A1"] = "棚卸"; tn["A1"].font = Font(name=F, bold=True, size=14)
tn["A3"] = "基準日"; tn["B3"] = STOCKTAKE; tn["B3"].number_format = "yyyy/m/d"; tn["C3"] = "← この日の時点で持っているものを数える(書き換えられます)"
tn["A4"] = "ドル→円のレート"; tn["B4"] = USD_JPY; tn["C4"] = f"← 鑑定費が {FEE_YEN:,} 未満ならドルとみなし、このレートで円に直す。{FEE_YEN:,} 以上は円としてそのまま足す"
for ref in ("B3", "B4"): tn[ref].fill = fill("FEF9C3"); tn[ref].border = box; tn[ref].font = Font(name=F, bold=True)
tn["A5"] = "棚卸額 = 仕入れ値(購入金額) + すでに払った鑑定費。すでに払った鑑定費 =「過去の鑑定費」+ 返ってきたカードの「鑑定料(1枚)」。鑑定中(提出中)のカードの今回の鑑定料は、まだ払っていないので足しません。"
tn["A6"] = "数えるのは、カード名があり、売却日が空か基準日より後の行です(売却日を入れていない行は、まだ持っているものとして数えます)。黄色の 2 つのセル以外は自動です(入力しません)。"
thd = ["区分", "点数", "仕入れ値", "鑑定費(円)", "棚卸額"]
for i, h in enumerate(thd, 1):
    c = tn.cell(8, i, h); c.fill = fill(C_BASE); c.font = Font(name=F, bold=True, color="FFFFFF"); c.alignment = Alignment(horizontal="center"); c.border = box
D = lambda col: f"${col}${TD0}:${col}${TDL}"
for r, kubun in ((9, "手元"), (10, "提出中")):
    tn.cell(r, 1, f"カード({kubun})"); tn.cell(r, 2, f'=COUNTIF({D("B")},"{kubun}")')
    tn.cell(r, 3, f'=SUMIFS({D("G")},{D("B")},"{kubun}")'); tn.cell(r, 4, f'=SUMIFS({D("I")},{D("B")},"{kubun}")'); tn.cell(r, 5, f"=C{r}+D{r}")
tn.cell(11, 1, "カードの合計")
for i in range(2, 6): tn.cell(11, i, f"=SUM({L(i)}9:{L(i)}10)")
# 未開封品など: 品名があり、売却日が空か基準日より後の行の、数量と仕入れ額
UA = lambda col: f"{SU}!${col}${R0}:${col}${R0 + NU - 1}"
held = lambda col: f'SUMIFS({UA(col)},{UA("B")},"<>")-SUMIFS({UA(col)},{UA("B")},"<>",{UA("J")},"<="&$B$3)'
tn.cell(12, 1, "未開封品など(「未開封・漫画」の数量と仕入れ額)"); tn.cell(12, 2, "=" + held("C")); tn.cell(12, 3, "=" + held("E")); tn.cell(12, 4, 0); tn.cell(12, 5, "=C12+D12")
tn.cell(13, 1, "総合計")
for i in range(2, 6): tn.cell(13, i, f"={L(i)}11+{L(i)}12")
for r in range(9, 14):
    for i in range(1, 6):
        c = tn.cell(r, i); c.font = Font(name=F, size=10, bold=(r in (11, 13))); c.border = box; c.number_format = "#,##0"
        if r == 13: c.fill = fill("FEF9C3")
        elif r == 11: c.fill = fill("F2F4F7")
tn["A15"] = "明細(在庫台帳と同じ並び。数えない行は空欄)"; tn["A15"].font = Font(name=F, bold=True)
tcols = [("在庫番号", 13), ("区分", 9), ("カード名", 30), ("型番", 12), ("グレード", 10), ("提出ID", 16), ("仕入れ値", 11), ("払った鑑定費(入力値)", 13), ("鑑定費(円)", 11), ("棚卸額", 12)]
for i, (h, w) in enumerate(tcols, 1):
    c = tn.cell(TD0 - 1, i, h); c.fill = fill(C_RES); c.font = Font(name=F, bold=True, color="FFFFFF"); c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True); c.border = box
    tn.column_dimensions[L(i)].width = w
tn.column_dimensions["A"].width = 40; tn.row_dimensions[TD0 - 1].height = 30
Z = lambda name, q: f"在庫台帳!{X[name]}{q}"
yen = lambda v: f"IF({v}<{FEE_YEN},{v}*$B$4,{v})"
for r in range(TD0, TDL + 1):
    q = r - OFF; pk, pm = f'N({Z("過去の鑑定費", q)})', f'N({Z("鑑定料(1枚)", q)})'
    tn.cell(r, 2, f'=IF(OR({Z("カード名", q)}="",AND(ISNUMBER({Z("売却日", q)}),{Z("売却日", q)}<=$B$3)),"",IF({Z("状態", q)}="鑑定中","提出中","手元"))')
    tn.cell(r, 1, f'=IF(B{r}="","",{Z("在庫番号", q)})'); tn.cell(r, 3, f'=IF(B{r}="","",{Z("カード名", q)})')
    for i, name in ((4, "型番"), (5, "グレード"), (6, "提出ID")): tn.cell(r, i, f'=IF(B{r}="","",{Z(name, q)}&"")')
    tn.cell(r, 7, f'=IF(B{r}="","",N({Z("購入金額", q)}))')
    tn.cell(r, 8, f'=IF(B{r}="","",{pk}+IF(B{r}="提出中",0,{pm}))')
    tn.cell(r, 9, f'=IF(B{r}="","",ROUND({yen(pk)}+IF(B{r}="提出中",0,{yen(pm)}),0))')
    tn.cell(r, 10, f'=IF(B{r}="","",G{r}+I{r})')
    for i in range(1, 11):
        c = tn.cell(r, i); c.font = Font(name=F, size=10, bold=(i == 10)); c.border = box; c.fill = fill(T_AUTO)
        if i in (7, 9, 10): c.number_format = "#,##0"
        if i == 8: c.number_format = "#,##0.00"
        if i == 2: c.alignment = Alignment(horizontal="center")
for ref in ("A3", "A4", "C3", "C4", "A5", "A6"): tn[ref].font = Font(name=F, size=10, color=("000000" if ref in ("A3", "A4") else "475467"), bold=ref in ("A3", "A4"))
tn.freeze_panes = f"A{TD0}"; tn.auto_filter.ref = f"A{TD0 - 1}:{L(len(tcols))}{TDL}"
d = DataValidation(type="date", operator="greaterThan", formula1="DATE(2000,1,1)", allow_blank=False); d.errorTitle = "日付を入れてください"; d.error = "例: 2027/12/31"; tn.add_data_validation(d); d.add("B3")
d = DataValidation(type="decimal", operator="greaterThan", formula1="0", allow_blank=False); d.errorTitle = "レートを入れてください"; d.error = "例: 160"; tn.add_data_validation(d); d.add("B4")

# ---------- 使い方 ----------
hs = wb.create_sheet("使い方", 0)
lines = [("ポケカ在庫管理", 16, True), ("カード1枚を「在庫台帳」の1行で管理します。仕入れ → PSA → 売却と、同じ行を右へ埋めていくだけです。", 11, False), ("", 11, False),
 ("① 仕入れたとき", 12, True), ("「在庫台帳」の空いている行に、仕入日・仕入れた人・カード名・購入金額を入れます。在庫番号は最初から振ってあるので、その番号をスリーブに書きます。", 11, False),
 ("人ごと・仕入れ元ごとに表を分ける必要はありません。「仕入れた人」の列で絞り込めます(見出しの▼)。", 11, False), ("", 11, False),
 ("② PSA に出すとき", 12, True), ("「PSA提出」に1行足します(提出ID・提出日・プラン・鑑定料など)。次に「在庫台帳」で、出すカードの「提出ID」をプルダウンから選びます。", 11, False),
 ("鑑定料は、提出の合計を枚数で割った額が自動で各カードに入ります。状態は自動で「鑑定中」になります。", 11, False),
 ("返ってきたら「PSA提出」の返却日を入れ、「在庫台帳」でグレードと認定番号を入れます。", 11, False),
 ("もう一度出し直すカードは、前の提出ですでに払った鑑定費を「過去の鑑定費」に入れます(カードごと。ドルでも円でも可)。利益と棚卸の計算に入ります。", 11, False), ("", 11, False),
 ("③ 売れたとき", 12, True), ("そのカードの行に、売却日・販売経路・販売金額・手数料・送料を入れます。利益が自動で出て、状態が「売却済」になります。", 11, False),
 ("別の表に写す必要はありません。在庫番号を探して書き写す作業はなくなります。", 11, False), ("", 11, False),
 ("未開封の箱・パック・漫画", 12, True), ("カード以外は「未開封・漫画」に、1品目を1行で入れます(区分・品名・数量・仕入れ単価)。仕入れ額は自動です。売れたら売却額を入れると、状態が「売却済」になります。", 11, False),
 ("一部だけ売ったときは、行を2つに分けて(売った数と残りの数)、売ったほうに売却額を入れます。区分ごとの合計は「在庫まとめ」の下にあります。", 11, False), ("", 11, False),
 ("見るところ", 12, True), ("「月次」… 月ごとの仕入れ(人別)・鑑定費・売上・利益。  「在庫まとめ」… 未売却の枚数と原価。どちらも自動です。", 11, False),
 ("「棚卸」… 基準日(既定は年末)に持っているものの棚卸額。棚卸額 = 仕入れ値 + すでに払った鑑定費(鑑定中のカードの今回の鑑定料は、まだ払っていないので入りません)。", 11, False),
 (f"鑑定費は {FEE_YEN:,} 未満ならドルとみなし、「棚卸」シートのレートで円に直して集計します({FEE_YEN:,} 以上は円のまま)。レートと基準日は「棚卸」シートの黄色のセルで変えられます。", 11, False), ("", 11, False),
 ("気をつけること", 12, True), ("・灰色の列(状態・利益)と鑑定料(1枚)は自動です。鑑定料だけは、個別に違う額にしたいときに上書きして構いません。", 11, False),
 ("・行を削除しないでください(在庫番号が欠けます)。間違えた行は中身を消して、メモに「欠番」と書きます。", 11, False),
 ("・並べ替えより、見出しの▼の絞り込みを使ってください(例: 状態 = 在庫 だけを表示)。", 11, False),
 ("・1行は1枚です。同じカードを3枚買ったら3行にします(1枚ずつグレードも売値も違うため)。", 11, False),
 ("・選択肢(仕入れた人・販売経路など)は「設定」シートで変えられます。", 11, False)]
for i, (t, sz, bold) in enumerate(lines, 1):
    c = hs.cell(i, 1, t); c.font = Font(name=F, size=sz, bold=bold, color=("1D4ED8" if bold and sz == 12 else "000000")); c.alignment = Alignment(wrap_text=True, vertical="top")
hs.column_dimensions["A"].width = 120
wb.active = 1
wb.save(sys.argv[1])
