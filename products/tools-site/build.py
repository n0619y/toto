"""静的サイトを public/ に生成する。  使い方: python build.py

site.json を書き換えて再実行すると、サイト名・URL・広告IDが全ページに反映される。
url にパスがあれば（例: https://n0619y.github.io/toto）、内部リンクとファイルの参照はその階層（/toto）つきで出す。
python build.py --check は、公開前に直すべき項目を一覧表示する（生成はしない。警告だけで、エラーでは止めない）。
"""

import html
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import kaitori  # noqa: E402  （同じディレクトリの kaitori.py。買取価格の比較ページのデータと選別）

SITE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
OUT = ROOT / "public"
BASE = str(SITE["url"]).strip().rstrip("/")   # 公開URL。canonical・og:url・sitemap・構造化データはすべてここから作る
# 置き場所の階層（ベースパス）。url のパス部分から決める: https://n0619y.github.io/toto → "/toto"、https://example.com → ""（ドメイン直下）。
# HTML の中では内部リンクや CSS・JS・画像を href="/..." / src="/..." と書いておき、page() が最後にまとめてベースパスを前に付ける（with_base_path）。
BASE_PATH = urlsplit(BASE).path.rstrip("/")
DEFAULT_URL = "https://example.com"           # site.json の初期値。このままなら --check が警告する
DEFAULT_OPERATOR = "くらしの計算機 運営"
OG_IMAGE = str(SITE.get("og_image", "")).strip()   # SNS で共有されたときの画像。https:// のURLか、src/ に置いたファイル名。空なら og:image を出さない
OG_IMAGE_URL = OG_IMAGE if OG_IMAGE.startswith(("https://", "http://")) else (f"{BASE}/{OG_IMAGE.lstrip('/')}" if OG_IMAGE else "")
# theme-color と favicon の色は style.css の変数から取る（1つ目がライト、2つ目がダーク）
_CSS = (ROOT / "src" / "style.css").read_text(encoding="utf-8")
THEME_LIGHT, THEME_DARK = re.findall(r"--bg:(#[0-9a-fA-F]{3,8})", _CSS)[:2]
ACCENT = re.search(r"--acc:(#[0-9a-fA-F]{3,8})", _CSS).group(1)

ERA_OPTS = "".join(f"<option>{e}</option>" for e in ("令和", "平成", "昭和", "大正", "明治"))

def _n(id_, label, value="", mode="decimal", lo=' min="0"'):
    """数値入力欄。負の数を許す欄は lo="" を渡す。"""
    v = f' value="{value}"' if value != "" else ""
    return f'<label>{label}<input id="{id_}" type="number" inputmode="{mode}"{lo} step="any"{v}></label>'


# PSA系ツールの初期値（一例）。解説記事の計算例もこの数字から作るので、ツールと記事がずれない。
DEF = {"feeUsd": 79.99, "fx": 155, "shipOut": 7700, "shipBack": 69.99, "cards": 20, "duty": 30, "taxRate": 10, "misc": 150,
       "p10": 50, "p9": 40, "pLow": 10, "target": 20}
# 「フリマと買取の手取り比較」の初期値（一例）。解説記事の計算例もこの数字から作る。
FK_DEF = {"fee": 10, "fship": 210, "rate": 93}

PSA_SALE = f"""<p class="lead">鑑定後の売値と、そのグレードになる確率（合計100%）</p>
<div class="row">{_n("v10", "PSA10の売値（円）")}{_n("p10", "PSA10の確率（%）", DEF["p10"])}</div>
<div class="row">{_n("v9", "PSA9の売値（円）")}{_n("p9", "PSA9の確率（%）", DEF["p9"])}</div>
<div class="row">{_n("vLow", "それ以下の売値（円）")}{_n("pLow", "それ以下の確率（%）", DEF["pLow"])}</div>"""
PSA_COST = f"""<p class="lead">鑑定にかかる費用（初期値は一例です。実際の料金は各自でご確認ください）</p>
<div class="row">{_n("feeUsd", "鑑定料（USD/枚）", DEF["feeUsd"])}{_n("fx", "為替（円/ドル）", DEF["fx"])}</div>
<div class="row">{_n("shipOut", "往路送料（円/箱）", DEF["shipOut"])}{_n("shipBack", "復路送料（USD/箱）", DEF["shipBack"])}</div>
<div class="row">{_n("cards", "1箱の枚数", DEF["cards"], "numeric")}{_n("duty", "米国関税（USD/箱）", DEF["duty"])}</div>
<div class="row">{_n("taxRate", "輸入時の税率（%）", DEF["taxRate"])}{_n("misc", "諸経費（円/枚）", DEF["misc"])}</div>"""
PSA_NOTE = ("費用は1枚あたりに直して合計します。鑑定料＝鑑定料(USD)×為替、往路送料＝往路送料÷1箱の枚数、復路送料＝復路送料(USD)×為替÷1箱の枚数、"
            "輸入時の税＝(鑑定料＋復路送料)×税率、米国関税＝関税(USD)×為替÷1箱の枚数、これに諸経費（スリーブ・梱包材・国内の発送費など）を足します。\n"
            "期待売値は「各グレードの売値×そのグレードになる確率」の合計です。売値には、販売手数料や送料を引いたあとの手取り額、または買取店の買取価格を入れてください。\n"
            "初期値は一例です。鑑定料・送料・関税・税率はプランや時期、申込方法（直接か代行か）で変わるため、必ずご自身で最新の料金を確認して書き換えてください。"
            "グレードの確率はカードの状態で大きく変わり、このツールが予測するものではありません。\n"
            "結果は入力した数字をそのまま計算した参考値で、利益を保証するものではありません。入力内容は外部に送信されません。")

CARD_TOOLS = [
    ("psa-profit", "PSA鑑定 損益シミュレーター", "トレカをPSA鑑定に出したときの1枚あたりの費用・期待利益・利益率・損益分岐の仕入れ値を計算します。PSA10・PSA9になった場合の損益も表示。",
     f"""{_n("buy", "仕入れ値（円）", "", "numeric")}
{PSA_SALE}
{PSA_COST}""",
     "仕入れたカードをPSA鑑定に出して売ると、期待値でいくら残るかを計算します。期待利益＝期待売値−費用の合計−仕入れ値です。"
     "利益率は「仕入れ値に対して」と「仕入れ値＋費用に対して」の2通りを表示します。損益分岐の仕入れ値は、期待利益がちょうど0円になる仕入れ値です。\n"
     "「PSA10だった場合」「PSA9だった場合」「それ以下だった場合」は、そのグレードの売値から費用の合計と仕入れ値を引いた額です。期待値がプラスでも、PSA9以下では赤字になることがよくあります。\n"
     + PSA_NOTE),
    ("psa-max-buy", "PSA鑑定 仕入れ上限 逆算", "PSA鑑定の費用と目標利益率から「この値段までなら仕入れてよい」上限額を逆算します。",
     f"""{_n("target", "目標利益率（%・仕入れ値に対して）", DEF["target"])}
{PSA_SALE}
{PSA_COST}""",
     "仕入れ上限＝(期待売値−費用の合計)÷(1＋目標利益率)です。この金額で仕入れると、期待利益が仕入れ値のちょうど目標利益率ぶんになります。"
     "表示は100円単位に切り下げた額と、切り下げ前の額（1円未満切り捨て）の両方です。目標利益率を0%にすると損益分岐の仕入れ値になります。\n"
     + PSA_NOTE),
    ("grading-fee", "鑑定料の円換算", "ドル建ての鑑定料を、枚数・為替・送料から1枚あたりと合計の円額に換算します。",
     f"""<div class="row">{_n("count", "枚数", DEF["cards"], "numeric")}{_n("unitUsd", "鑑定料の単価（USD/枚）", DEF["feeUsd"])}</div>
{_n("fx", "為替（円/ドル）", DEF["fx"])}
<div class="row">{_n("shipOut", "往路送料の合計（円）", 0)}{_n("shipBack", "復路送料の合計（USD）", 0)}</div>""",
     "合計＝枚数×単価(USD)×為替＋往路送料(円)＋復路送料(USD)×為替。送料は枚数で均等に割って1枚あたりに按分します。\n"
     "初期値は一例です。鑑定料はプランや申告価格で変わり、為替も日々動きます。実際の料金と、カード会社などが適用する換算レートはご自身で確認してください。"
     "関税や輸入時の税は含めていません。それらも含めた損益は「PSA鑑定 損益シミュレーター」で計算できます。"),
    ("card-roi", "トレカ売買の利益率計算", "仕入れ値・売値・販売手数料率・送料から、利益・利益率・損益分岐の売値を計算します。フリマやオークションでの転売に。",
     f"""<div class="row">{_n("buy", "仕入れ値（円）", "", "numeric")}{_n("sell", "売値（円）", "", "numeric")}</div>
<div class="row">{_n("fee", "販売手数料率（%）", 10)}{_n("ship", "送料（円）", 0, "numeric")}</div>""",
     "利益＝売値−販売手数料−送料−仕入れ値、販売手数料＝売値×手数料率です。利益率は「売値に対して」と「仕入れ値に対して」の2通りを表示します。"
     "損益分岐の売値は、利益が0円以上になる最低の売値（(仕入れ値＋送料)÷(1−手数料率)を1円単位に切り上げ）です。\n"
     "手数料率の初期値10%は一例です。手数料率や1円未満の端数処理は販売先によって異なるため、実際の額と数円ずれることがあります。振込手数料などは送料の欄に足して計算してください。"),
    ("furima-vs-kaitori", "フリマと買取の手取り比較", "同じカードをフリマで売った場合と買取に出した場合の手取りを比べ、差額と、手取りが同じになる買取率を計算します。",
     f"""{_n("price", "相場価格（円）", "", "numeric")}
<p class="lead">フリマで売る場合（初期値は一例です）</p>
<div class="row">{_n("fee", "販売手数料率（%）", FK_DEF["fee"])}{_n("fship", "送料（円）", FK_DEF["fship"], "numeric")}</div>
<p class="lead">買取に出す場合（初期値は一例です）</p>
{_n("rate", "買取率（%・相場に対して）", FK_DEF["rate"])}
<div class="row">{_n("kship", "売り手負担の送料（円）", 0, "numeric")}{_n("kfee", "売り手負担の振込手数料（円）", 0, "numeric")}</div>""",
     "フリマの手取り＝相場価格−販売手数料−送料、買取の手取り＝買取額−売り手が負担する送料−売り手が負担する振込手数料です。"
     "販売手数料＝相場価格×手数料率、買取額＝相場価格×買取率で、どちらも1円未満を切り捨てます。差額は「買取の手取り−フリマの手取り」で、プラスなら買取のほうが多くなります。\n"
     "手取りが同じになる買取率＝(フリマの手取り＋売り手が負担する送料＋振込手数料)÷相場価格です（端数処理前の値を小数第2位で四捨五入）。買取率がこれより高ければ、買取のほうが手取りが多くなります。\n"
     "手数料率・送料・買取率・振込手数料は、サービスや発送方法、店によって違います。初期値は一例なので、必ずご自身の条件に書き換えてください。1円未満の端数処理もサービスによって異なり、実際の額と数円ずれることがあります。\n"
     "フリマでは相場価格どおりに売れるものとして計算しています。売れるまでの日数、値下げ、梱包材の費用、売上金を引き出すときの手数料、査定で減額される場合は含めていません。"
     "このツールは入力した数字を比べるだけで、特定のサービスや店を勧めるものではありません。金額は円の整数で、率は小数第4位まで入力できます。入力内容は外部に送信されません。"),
]

LIFE_TOOLS = [    ("wareki", "和暦・西暦 変換", "西暦から和暦、和暦から西暦へすぐ変換。改元のあった年や干支も表示します。",
     f"""<label>西暦<input id="seireki" type="number" inputmode="numeric"></label>
<p class="lead">または和暦から</p>
<div class="row"><label>元号<select id="era">{ERA_OPTS}</select></label>
<label>年<input id="eraYear" type="number" inputmode="numeric" min="1" placeholder="例: 8"></label></div>""",
     "明治は太陽暦が採用された1873年（明治6年）以降に対応しています。改元のあった年は、改元前後の両方の元号を表示します。"),
    ("age", "年齢計算", "生年月日から満年齢・数え年・干支・生まれてからの日数を計算します。",
     """<label>生年月日<input id="birth" type="date"></label>
<label>基準日<input id="on" type="date"></label>""",
     "満年齢は誕生日を迎えた回数、数え年は生まれた年を1歳として元日に1歳加える数え方です。"),
    ("school", "入学・卒業年 早見", "生年月日から小学校〜大学の入学年・卒業年を一覧にします。履歴書の作成に。",
     """<label>生年月日<input id="birth" type="date"></label>""",
     "4月2日から翌年4月1日生まれが同じ学年になります。浪人・留年・休学がない場合の年です。大学は4年制で計算しています。"),
    ("days", "日数計算", "2つの日付の間の日数や、◯日後の日付と曜日を計算します。",
     """<label>開始日<input id="from" type="date"></label>
<label>終了日<input id="to" type="date"></label>
<label>または 開始日から◯日後<input id="n" type="number" inputmode="numeric" placeholder="例: 100"></label>""",
     "「初日を含む」は開始日を1日目として数える方法です。終了日が開始日より前のときは「◯日前」と表示し、週への換算は日数の絶対値で行います。「◯日後」にマイナスの整数を入れると◯日前の日付を計算できます。"),
    ("count", "文字数カウント", "入力した文章の文字数・空白を除いた文字数・行数・原稿用紙換算をその場で数えます。",
     """<label>文章<textarea id="text" placeholder="ここに入力または貼り付け"></textarea></label>""",
     "入力した文章は外部に送信されず、お使いのブラウザの中だけで数えます。絵文字なども1文字として数えます。"),
    ("warikan", "割り勘計算", "合計金額と人数から1人あたりの金額を計算。100円・500円単位の切り上げにも対応。",
     """<label>合計金額（円）<input id="total" type="number" inputmode="numeric" min="0"></label>
<div class="row"><label>人数<input id="people" type="number" inputmode="numeric" value="2" min="1"></label>
<label>切り上げ単位<select id="unit"><option value="1">1円</option><option value="10">10円</option><option value="100" selected>100円</option><option value="500">500円</option><option value="1000">1000円</option></select></label></div>""",
     "指定した単位で切り上げるため、集めた金額が合計を上回ります。その差額を「おつり」として表示します。"),
    ("tax", "消費税計算", "税抜から税込、税込から税抜を計算。8%・10%と端数処理を選べます。",
     """<label>金額（円）<input id="price" type="number" inputmode="numeric" min="0"></label>
<div class="row"><label>入力額<select id="dir"><option value="net">税抜</option><option value="gross">税込</option></select></label>
<label>税率<select id="rate"><option value="10">10%</option><option value="8">8%（軽減税率）</option></select></label>
<label>端数<select id="mode"><option value="floor">切り捨て</option><option value="round">四捨五入</option><option value="ceil">切り上げ</option></select></label></div>""",
     "消費税の1円未満の端数処理は事業者が決められます。多くの店舗では切り捨てです。"),
    ("discount", "割引・ポイント還元 計算", "◯%オフの支払額と、ポイント還元を含めた実質価格を計算します。",
     """<label>元の価格（円）<input id="price" type="number" inputmode="numeric" min="0"></label>
<div class="row"><label>割引率（%）<input id="off" type="number" inputmode="decimal" value="0" min="0" max="100" step="any"></label>
<label>ポイント還元率（%）<input id="point" type="number" inputmode="decimal" value="0" min="0" max="100" step="any"></label></div>""",
     "ポイントは割引後の支払額に対して付く前提で、1円未満・1ポイント未満は切り捨てています。"),
    ("unit", "単位変換", "坪と平方メートル、インチとセンチ、合とミリリットルなど、暮らしでよく使う単位を変換します。",
     """<label>種類<select id="group"></select></label>
<label>数値<input id="value" type="number" inputmode="decimal" value="1"></label>
<div class="row"><label>変換前<select id="from"></select></label><label>変換後<select id="to"></select></label></div>""",
     "1坪は400/121㎡（約3.3058㎡）です。畳の大きさは地域や建物で異なるため目安です。"),
    ("zenhan", "全角・半角 変換", "英数字と記号の全角・半角を一括で変換します。",
     """<label>変換したい文章<textarea id="text"></textarea></label>
<div class="row"><button id="toHalf">半角にする</button><button id="toFull">全角にする</button></div>
<label>結果<textarea id="out" readonly></textarea></label><button id="copy">結果をコピー</button>""",
     "変換するのは英数字・記号・スペースです。カタカナは変換しません。文章は外部に送信されません。"),
    ("password", "パスワード生成", "安全なランダムパスワードをブラウザ内で生成します。長さと文字の種類を選べます。",
     """<label>長さ<input id="len" type="number" inputmode="numeric" value="16" min="4" max="64"></label>
<label><input id="lower" type="checkbox" checked>英小文字</label><label><input id="upper" type="checkbox" checked>英大文字</label>
<label><input id="digit" type="checkbox" checked>数字</label><label><input id="symbol" type="checkbox">記号</label>
<div class="row"><button id="gen">生成する</button><button id="copy">コピー</button></div>""",
     "パスワードはお使いのブラウザの中で生成され、外部には送信・保存されません。見間違えやすい文字（0とO、1とlなど）は除いています。"),
    ("percent", "割合（パーセント）計算", "AはBの何%か、AのB%はいくつか、AからBへの増減率を一度に計算します。",
     f"""<div class="row">{_n("a", "A", "", "decimal", "")}{_n("b", "B", "", "decimal", "")}</div>""",
     "「AはBの何%」＝A÷B×100、「AのB%」＝A×B÷100、「AからBへの増減率」＝(B−A)÷Aの絶対値×100 です。小数点以下は6桁までで四捨五入して表示します。"),
    ("time-calc", "時間の足し算・引き算", "「1:30」のような時間の合計と、開始〜終了の時間差を計算します。日付をまたぐ勤務や休憩の差し引きにも対応。",
     """<label>足したい時間（1行に1つ。引くときは先頭に - ）<textarea id="list" placeholder="1:30&#10;2:45&#10;-0:15"></textarea></label>
<p class="lead">または開始〜終了の時間差</p>
<div class="row"><label>開始<input id="start" type="time"></label><label>終了<input id="end" type="time"></label></div>
<label>休憩（分・任意）<input id="brk" type="number" inputmode="numeric" min="0" placeholder="例: 60"></label>""",
     "時間は「時:分」で入力します（分は00〜59。「100:30」のように24時間を超えてもかまいません）。終了が開始より前の時刻のときは、翌日の終了として計算します。開始と終了が同じ時刻のときは0分です。"),
    ("hourly-wage", "時給・日給・月給・年収 換算", "時給・日給・月給・年収のどれか1つから、残りを換算します。1日の労働時間と月の勤務日数を指定できます。",
     f"""<div class="row">{_n("amount", "金額（円）", "", "numeric")}
<label>金額の種類<select id="kind"><option value="hour">時給</option><option value="day">日給</option><option value="month">月給</option><option value="year">年収</option></select></label></div>
<div class="row">{_n("hours", "1日の労働時間", 8)}{_n("days", "月の勤務日数", 20)}</div>""",
     "日給＝時給×1日の労働時間、月給＝日給×月の勤務日数、年収＝月給×12 として換算した額面の目安です。税金・社会保険料・残業の割増・賞与・交通費は計算に含めていません。1円未満は四捨五入して表示します。"),
    ("random", "乱数・抽選", "指定した範囲から重複なしで数字を選んだり、名前のリストから当選者を選んだりできます。",
     f"""<div class="row">{_n("min", "最小", 1, "numeric", "")}{_n("max", "最大", 100, "numeric", "")}{_n("n", "個数", 1, "numeric")}</div>
<label><input id="sort" type="checkbox">小さい順に並べる</label>
<button id="draw">数字を選ぶ</button>
<p class="lead">またはリストから選ぶ</p>
<label>リスト（1行に1件）<textarea id="list" placeholder="佐藤&#10;鈴木&#10;高橋"></textarea></label>
<label>選ぶ数<input id="k" type="number" inputmode="numeric" value="1" min="1"></label>
<button id="pick">リストから選ぶ</button>""",
     "ブラウザの暗号用乱数（crypto.getRandomValues）を使い、どの数字・どの行も同じ確率で選ばれます。同じものが2回選ばれることはありません。結果は引いた順に表示します。"
     "リストに同じ名前が2行あるときは別々の候補として扱います。入力内容と結果は外部に送信・保存されないため、ページを閉じると消えます。"),
    ("base-convert", "2進数・8進数・10進数・16進数 変換", "2進・8進・10進・16進の数を相互に変換します。桁数の多い大きな整数にも対応。",
     """<label>数値<input id="value" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="例: 255"></label>
<label>入力した数の種類<select id="from"><option value="10">10進数</option><option value="2">2進数</option><option value="8">8進数</option><option value="16">16進数</option></select></label>""",
     "整数だけに対応しています（小数は変換できません）。先頭に - を付けると負の数として、符号を付けたまま変換します（2の補数表現ではありません）。"
     "0x・0b・0o の接頭辞、桁区切りの空白や _ は無視します。4,096桁まで入力できます。"),
    ("kana", "ひらがな・カタカナ 変換", "ひらがなをカタカナに、カタカナをひらがなに一括で変換します。",
     """<label>変換したい文章<textarea id="text"></textarea></label>
<div class="row"><button id="toKata">カタカナにする</button><button id="toHira">ひらがなにする</button></div>
<label>結果<textarea id="out" readonly></textarea></label><button id="copy">結果をコピー</button>""",
     "漢字・英数字・記号・長音（ー）はそのまま残します。半角カタカナは変換しません。ヷ・ヸ・ヹ・ヺ は対応するひらがなが無いためそのままです。文章は外部に送信されません。"),
    ("aspect", "アスペクト比 計算", "幅と高さから 16:9 などの比率を求め、同じ比率のまま幅や高さを変えたときのサイズを計算します。",
     f"""<div class="row">{_n("w", "幅", 1920)}{_n("h", "高さ", 1080)}</div>
<p class="lead">同じ比率でサイズを変える（どちらか、または両方）</p>
<div class="row">{_n("newW", "新しい幅")}{_n("newH", "新しい高さ")}</div>""",
     "幅と高さがどちらも整数のとき、最大公約数で割った比率（例: 1920×1080 → 16:9）を表示します。小数を含むときは「幅÷高さ:1」の形で表示します。"
     "幅と高さの欄に 16 と 9 のように比率そのものを入れて、新しい幅から高さを求めることもできます。割り切れないときは小数第2位までと、四捨五入した整数を表示します。"),
]

TOOLS = CARD_TOOLS + LIFE_TOOLS
GROUPS = [("トレカ・PSA鑑定", CARD_TOOLS), ("くらし・仕事", LIFE_TOOLS)]

e = html.escape
# Google Search Console の所有権確認（site.json の google_site_verification に content の値を入れる）
_GSV = str(SITE.get("google_site_verification", "")).strip()
GSV_HEAD = f'<meta name="google-site-verification" content="{e(_GSV)}">\n' if _GSV else ""
AD_HEAD = (f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={e(SITE["adsense_client"])}" '
           'crossorigin="anonymous"></script>') if SITE["adsense_client"] else ""
AD_SLOT = ('<div class="ad"><ins class="adsbygoogle" style="display:block" data-ad-format="auto" '
           f'data-ad-client="{e(SITE["adsense_client"])}" data-full-width-responsive="true"></ins>'
           '<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></div>') if SITE["adsense_client"] else ""

# ---- トレカ鑑定の収支管理: 解説記事と商品紹介ページ -------------------------------
# 記事は「計算の考え方」だけを書く。料金・関税・税率の実際の額や制度は書かない（変わるうえ、確認していないため）。
# 記事内の数字はすべて DEF（ツールの初期値）と EX（仮の売値）から計算する。

SHEET_NAME = "PSA鑑定 収支管理シート"
SHEET_DESC = ("トレカをPSA鑑定に出して売る個人向けの、Excel / Googleスプレッドシート用の収支管理シートの紹介です。"
              "在庫台帳・注文別集計・月次集計・仕入れ前シミュレーターが1ファイルに入っています。")
SHEET_IMAGES = ROOT.parent / "psa-sheet" / "dist" / "images"   # 読むだけ。PNG があれば縮小して public/sheet/ に出力する
SHEET_IMAGE_WIDTH = 1200   # 表示幅は最大約650px。高解像度の画面でも文字が読めるよう、その約2倍にする
SHEET_IMAGE_QUALITY = 90   # WebP の品質。80 でも読めるが、細い文字の周りのにじみが少ない 90 にしている
PRODUCT_URL = str(SITE.get("product_url", "")).strip()
PRODUCT_PRICE = str(SITE.get("product_price", "")).strip()
PRODUCT_VERIFIED = str(SITE.get("product_verified", "")).strip()
if PRODUCT_URL and not PRODUCT_URL.startswith(("https://", "http://")):
    raise SystemExit("site.json の product_url は https:// から始まるURLにしてください（販売前は空にします）")

EX = {"buy": 8000, "v10": 60000, "v9": 15000, "vLow": 5000}   # 計算例のための仮の数字（相場ではない）
TOOL_TITLE = {s: t for s, t, *_ in TOOLS}


def yen(x):
    """四捨五入して円表示。app.js の yenR（Math.round）と同じ丸め方にする（round() は .5 を偶数側に丸めるため使わない）。"""
    return f"{int((x + 0.5) // 1):,}円"


def psa_costs(d):
    """1枚あたりの費用。src/lib.js の psaCosts、pokeca/core.py の per_card_costs と同じ式。"""
    grading = d["feeUsd"] * d["fx"]
    back = d["shipBack"] * d["fx"] / d["cards"]
    c = {"grading": grading, "shipOut": d["shipOut"] / d["cards"], "shipBack": back,
         "importTax": (grading + back) * d["taxRate"] / 100, "usDuty": d["duty"] * d["fx"] / d["cards"], "misc": d["misc"]}
    c["total"] = sum(c.values())
    return c


def tool_link(slug):
    return f'<a href="/{slug}/">{e(TOOL_TITLE[slug])}</a>'


def _table(pairs):
    return "<table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in pairs) + "</table>"


def _cols(head, rows):
    """見出し行つきの表（3列以上の計算例に使う）。"""
    return ('<table class="grid"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join(f"<tr><th>{r[0]}</th>" + "".join(f"<td>{c}</td>" for c in r[1:]) + "</tr>" for r in rows) + "</table>")


def furima_kaitori(price, fee, fship, rate, kship=0, kfee=0):
    """フリマと買取の手取り。src/lib.js の furimaVsKaitori と同じ式・同じ端数処理（金額は円の整数）。"""
    part = lambda pct: price * round(pct * 10000) // 1000000   # 相場 × 率 の1円未満切り捨て
    furima, gaku = price - part(fee) - fship, part(rate)
    need = furima + kship + kfee
    return {"fee": part(fee), "furima": furima, "gaku": gaku, "kaitori": gaku - kship - kfee, "diff": gaku - kship - kfee - furima,
            "even": (need * 2000 + price) // (2 * price) / 10}


_C = psa_costs(DEF)
_FK_PRICE, _FK_KSHIP, _FK_KFEE = 10000, 800, 200   # 計算例のための仮の数字（相場や実際の送料ではない）
_FK_PRICES = (1000, 3000, 10000, 50000)
_FK = furima_kaitori(_FK_PRICE, **FK_DEF)
_FK2 = furima_kaitori(_FK_PRICE, **FK_DEF, kship=_FK_KSHIP, kfee=_FK_KFEE)
_C_HALF = psa_costs({**DEF, "cards": DEF["cards"] // 2})
_EXPECTED = (EX["v10"] * DEF["p10"] + EX["v9"] * DEF["p9"] + EX["vLow"] * DEF["pLow"]) / 100
_BREAKEVEN = _EXPECTED - _C["total"]
_MAX_EXACT = _BREAKEVEN / (1 + DEF["target"] / 100)
_MAX_BUY = max(0, _MAX_EXACT // 100 * 100)
_SPEND = EX["buy"] + _C["total"]
# シートのシミュレーターは仕入れ上限を2行で出す（費用を1円に四捨五入してから計算。販売手数料率は初期値の0%）
_SHEET_MAX_BUY = max(0, (_EXPECTED * (1 - DEF["target"] / 100) - round(_C["total"])) // 100 * 100)   # 売却額に対する利益率（利益÷売却額）
_SHEET_MAX_ON_BUY = max(0, (_EXPECTED - round(_C["total"])) / (1 + DEF["target"] / 100) // 100 * 100)  # 仕入れ値に対する利益率（ツールと同じ定義）
_EX_NOTE = "ツールの初期値と同じ数字を使った一例です。実際の料金や税率を示すものではありません。"
NO_ADVICE = "この記事は計算の考え方を説明するもので、税務・法律の助言ではありません。税や関税の扱いは、税理士・税務署・税関などにご確認ください。"

CARD_GUIDES = [
    ("grading-cost", "鑑定に出すときの1枚あたり費用の数え方",
     "鑑定料・往復送料・輸入時にかかる費用・諸経費を、1枚あたりに直して足す考え方を、計算例つきで説明します。",
     f"""<p>鑑定に出したカードがいくらで売れれば元が取れるかを考えるには、まず「1枚にいくらかかったか」を決める必要があります。
鑑定料だけを見ていると、送料などの箱単位の費用が抜けて、原価を低く見積もってしまいます。ここでは、費用を1枚あたりに直して足す考え方をまとめます。</p>
<h2>1枚ごとの費用と、箱ごとの費用を分ける</h2>
<p>鑑定にかかる費用は、かかり方で2種類に分かれます。</p>
<ul><li><b>1枚ごとにかかるもの</b>: 鑑定料、スリーブや梱包材などの諸経費</li>
<li><b>箱（1回の発送）ごとにかかるもの</b>: 行きの送料、返送の送料、通関でかかる費用</li></ul>
<p>箱ごとの費用は、その箱に入れた枚数で割って1枚あたりに直します（按分）。1枚あたりの費用は、この2種類を足したものです。</p>
<h2>ドル建ての費用は円に直してから足す</h2>
<p>鑑定料や返送の送料がドル建てのときは、為替を掛けて円に直します。試算に使う為替と、実際の請求に使われる換算レートは一致しないので、
試算では少し不利な側の数字を置き、請求額が確定したら実額に置き換えるのが安全です。</p>
<h2>輸入時にかかる費用</h2>
<p>返送されたカードを受け取るときに税がかかる場合があります。このサイトのツールでは、試算のために「（鑑定料＋返送の送料）× 税率」という形で置いています。
これは計算上の置き方で、実際に何に対してどの率でかかるのか、そもそもかかるのかは、制度・時期・申込方法（直接か代行か）によって変わります。
当サイトでは確認していないため、必ずご自身で確かめた数字を入れてください。発送先の国でかかる費用も、箱単位なら同じように枚数で割ります。かからなければ0です。</p>
<h2>一例で足してみる</h2>
<p>{_EX_NOTE}為替{DEF["fx"]}円、鑑定料{DEF["feeUsd"]}ドル/枚、行きの送料{DEF["shipOut"]:,}円/箱、返送の送料{DEF["shipBack"]}ドル/箱、
1箱{DEF["cards"]}枚、発送先の国でかかる費用{DEF["duty"]}ドル/箱、輸入時の税率{DEF["taxRate"]}%、諸経費{DEF["misc"]}円/枚の場合です。</p>
<div class="card note">{_table([
    ("鑑定料", yen(_C["grading"])), ("行きの送料（÷枚数）", yen(_C["shipOut"])), ("返送の送料（×為替÷枚数）", yen(_C["shipBack"])),
    ("輸入時の税", yen(_C["importTax"])), ("発送先の国でかかる費用（×為替÷枚数）", yen(_C["usDuty"])), ("諸経費", yen(_C["misc"])),
    ("1枚あたりの合計", yen(_C["total"]))])}</div>
<p>同じ条件で数字を変えて試すには {tool_link("psa-profit")} を、鑑定料と送料だけを円に直すには {tool_link("grading-fee")} を使えます。</p>
<h2>判断が分かれるところ</h2>
<ul><li><b>1箱の枚数</b>: 枚数が少ないほど、箱ごとの費用が1枚に重く乗ります。上の例で1箱を{DEF["cards"] // 2}枚にすると、1枚あたりの合計は{yen(_C_HALF["total"])}になります。</li>
<li><b>按分のしかた</b>: ここでは枚数で均等に割っています。高いカードに多く配分する考え方もありますが、どちらにしても、決めた方法を全部のカードで通すことが大事です。</li>
<li><b>諸経費に何を入れるか</b>: 国内の発送費や売るときの梱包材を入れるかどうかは自分で決めます。売値を「手数料を引いた手取り額」で考えるなら、同じ手数料を費用にも入れると二重になります。</li>
<li><b>代行を使う場合</b>: 代行の手数料は鑑定料か諸経費に含め、料金の仕組みが違う部分は項目を読み替えます。</li></ul>
<p>{NO_ADVICE}</p>""",
     ["psa-profit", "grading-fee"]),
    ("break-even", "損益分岐の仕入れ値と、グレードが下振れしたときの損益の見方",
     "期待売値から費用を引いて損益分岐の仕入れ値を出す考え方と、PSA9以下だった場合の損益の見方、期待値で考える意味と限界を説明します。",
     f"""<p>未鑑定のカードを「いくらまでなら仕入れてよいか」は、鑑定後の売値・費用・グレードの出方の3つで決まります。
ここでは損益分岐の仕入れ値の出し方と、その数字だけでは見えない下振れの見方を説明します。</p>
<h2>期待売値を出す</h2>
<p>鑑定結果は出してみるまで分からないので、グレードごとに「その場合の売値」と「そうなる確率」を置き、掛けて足します。これが期待売値です。
売値には、販売手数料や送料を引いたあとの手取り額を入れます。</p>
<p>仮の数字で、PSA10なら{EX["v10"]:,}円・PSA9なら{EX["v9"]:,}円・それ以下なら{EX["vLow"]:,}円、確率は{DEF["p10"]}%・{DEF["p9"]}%・{DEF["pLow"]}%（ツールの初期値）とすると、
期待売値は{yen(_EXPECTED)}です。売値は説明のために置いた一例で、相場ではありません。</p>
<h2>損益分岐の仕入れ値</h2>
<div class="card note"><p>損益分岐の仕入れ値 ＝ 期待売値 − 1枚あたりの費用</p></div>
<p>1枚あたりの費用が{yen(_C["total"])}（ツールの初期値で計算した一例。数え方は <a href="/guide/grading-cost/">1枚あたり費用の数え方</a>）なら、
損益分岐は{yen(_BREAKEVEN)}です。これより安く仕入れると、期待値のうえでは利益が残ります。</p>
<p>利益の目標があるときは、仕入れ上限 ＝（期待売値 − 費用）÷（1 ＋ 目標利益率）で逆算します。目標を仕入れ値に対して{DEF["target"]}%とすると、
上の例では{yen(_MAX_BUY)}（100円単位に切り下げ）です。利益率を「仕入れ値に対して」と「売値に対して」のどちらで考えるかで上限は変わるので、どちらかに決めて揃えます。
計算は {tool_link("psa-max-buy")} でできます。</p>
<h2>グレードが下振れしたときの損益</h2>
<p>期待値は平均の話なので、1枚ごとの結果は別に見ます。上の例のカードを{EX["buy"]:,}円で仕入れた場合です。</p>
<div class="card note">{_table([
    ("期待利益", yen(_EXPECTED - _SPEND)), ("PSA10だった場合", yen(EX["v10"] - _SPEND)),
    ("PSA9だった場合", yen(EX["v9"] - _SPEND)), ("それ以下だった場合", yen(EX["vLow"] - _SPEND))])}</div>
<p>期待利益はプラスですが、この置き方では{DEF["p9"] + DEF["pLow"]}%の確率で1枚あたり赤字になります。期待値のプラスは、PSA10の利益がそれ以外の赤字を埋めることで成り立っています。
グレード別の損益は {tool_link("psa-profit")} に表示されます。</p>
<h2>期待値で考える意味と限界</h2>
<p>似た条件の仕入れを何度も繰り返すと、平均の結果は期待値に近づいていきます。1枚ごとの当たり外れに左右されない仕入れの基準を持てるのが、期待値で考える意味です。一方で、次の限界があります。</p>
<ul><li><b>枚数が少ないうちは大きくぶれる</b>: 数枚では、全部が下のグレードになることも普通に起こります。その場合の赤字の合計に資金が耐えられるかを、期待値とは別に確かめます。</li>
<li><b>確率は自分で置いた仮定</b>: 式が予測してくれるわけではありません。カードの状態の見立てが外れれば、期待値そのものが変わります。自分の実績の割合も、枚数が少ないうちは当てになりません。</li>
<li><b>売値は動く</b>: 鑑定から返ってくるまでのあいだに相場が変わることがあります。</li>
<li><b>時間と資金の拘束は入っていない</b>: 売れるまでの期間や、そのあいだ資金が動かせないことは、この式には出てきません。</li></ul>
<p>確率や売値を悪い側にずらしても成り立つかどうかを見てから、仕入れ値を決めるのが堅実です。</p>
<p>{NO_ADVICE}</p>""",
     ["psa-profit", "psa-max-buy"]),
    ("records", "鑑定転売の記録の付け方（1枚ごとに何を残すか）",
     "カード1枚を1行で記録するときに、どの項目を残しておくと注文別・月別・グレード別に後で集計できるかを説明します。",
     """<p>鑑定に出して売るまでには数か月かかることがあり、そのあいだに仕入れ・発送・返却・売却がばらばらに起こります。
あとから「結局いくら残ったのか」を出せるかどうかは、最初にどう記録したかで決まります。ここでは、1枚ごとに残す項目と、その意味を説明します。</p>
<h2>カード1枚を1行にする</h2>
<p>鑑定結果も売値も1枚ごとに違います。まとめて買った分を1行にしてしまうと、あとで利益をカードごとに分けられません。
同じカードを複数枚持っていても、1枚ずつ別の行にします。</p>
<h2>残しておく項目</h2>
<ul><li><b>管理番号</b>: 自分で振る通し番号です。同じカードが何枚あっても区別でき、現物のスリーブなどに同じ番号を書いておけば行と結びつきます。</li>
<li><b>状態</b>: 在庫・鑑定中・返却済・売却済のように、いまどの段階にあるかを表します。売れていない分を数えるときに使います。</li>
<li><b>カード名・番号</b>: 何のカードかを表します。表記を揃えておくと、あとで探しやすくなります。</li>
<li><b>仕入日・仕入先・仕入値</b>: まとめ買いのときは、合計を1枚ずつの値段に分けます。分け方は自分で決め、同じ方法を続けます。</li>
<li><b>鑑定の注文番号</b>: どの注文（どの箱）で出したかを表します。注文ごとの収支をまとめるときの目印です。</li>
<li><b>認定番号</b>: 返ってきたケースに付く番号です。現物と行を1対1で結びます。</li>
<li><b>グレード</b>: 鑑定結果です。グレード別の枚数と割合のもとになります。</li>
<li><b>売却日・売却先・売却額</b>: 売却日は月ごとの集計の目印です。「3月ごろ」のような文字ではなく、日付として入れておきます。</li></ul>
<h2>そこから計算できるもの</h2>
<p>上の項目に1枚あたりの鑑定費用（数え方は <a href="/guide/grading-cost/">1枚あたり費用の数え方</a>）を足すと、次の数字が行ごとに出せます。</p>
<div class="card note"><p>原価合計 ＝ 仕入値 ＋ 鑑定費用<br>利益 ＝ 売却額 − 販売手数料 − 原価合計</p></div>
<p>これを注文番号でまとめれば注文ごとの収支と、まだ売れていない分の原価が分かります。売却日でまとめれば月ごとの売上・原価・利益になります。
グレードで数えれば、自分が出したカードのグレード別の割合が出ます。この割合は次の仕入れを試算するときの確率の参考になりますが、枚数が少ないうちは大きくぶれます。</p>
<h2>判断が分かれるところ</h2>
<ul><li><b>鑑定費用を試算で置くか、実額で置くか</b>: 出す前は試算の額しか分かりません。請求が確定したら実額に置き換えると、あとで為替や料金の前提を変えても過去の行が動きません。</li>
<li><b>売るときの送料の扱い</b>: 売却額から引いて入れるか、別の列に分けるかです。どちらでもかまいませんが、途中で変えると月ごとの比較ができなくなります。</li>
<li><b>利益率の分母</b>: 売却額に対する割合か、仕入値に対する割合かで数字が変わります。1件の売買の2通りの利益率は __CARD_ROI__ で比べられます。</li>
<li><b>売れていない在庫</b>: 利益には入りませんが、資金はすでに出ています。利益とは別に、未売却分の原価の合計を見ておきます。</li></ul>
<p>記録をどう申告に使うかは、この記事では扱いません。__NO_ADVICE__</p>""".replace("__CARD_ROI__", tool_link("card-roi")).replace("__NO_ADVICE__", NO_ADVICE),
     ["card-roi", "psa-profit"]),
    ("net-proceeds", "フリマと買取、どちらが手取りが多いかの比べ方",
     "同じカードをフリマで売る場合と買取に出す場合を、手数料と送料を引いた手取りで比べる考え方と、手取りが同じになる買取率の出し方を、計算例つきで説明します。",
     f"""<p>同じカードでも、フリマで売るか買取に出すかで、手元に残る金額は変わります。売値や買取額そのものを比べると、手数料や送料の分だけ見誤ります。
ここでは、どちらも「手取り」に直してから比べる考え方をまとめます。</p>
<h2>手取りに直す</h2>
<div class="card note"><p>フリマの手取り ＝ 相場価格 − 販売手数料 − 送料<br>買取の手取り ＝ 買取額 − 自分が負担する送料 − 自分が負担する振込手数料</p></div>
<p>販売手数料は「相場価格 × 手数料率」、買取額は「相場価格 × 買取率」です。買取率は、相場価格に対して買取額が何%にあたるかを表します。
送料や振込手数料を店が負担する場合は、その項目を0円にします。</p>
<h2>一例で比べてみる</h2>
<p>相場価格{_FK_PRICE:,}円のカードを、販売手数料率{FK_DEF["fee"]}%・送料{FK_DEF["fship"]}円・買取率{FK_DEF["rate"]}%で比べた場合です。
手数料率・送料・買取率はツールの初期値と同じ一例で、実際のサービスや店の数字ではありません。</p>
<div class="card note">{_table([
    ("販売手数料", yen(_FK["fee"])), ("フリマの手取り", yen(_FK["furima"])), ("買取額", yen(_FK["gaku"])), ("買取の手取り", yen(_FK["kaitori"])),
    ("差額（買取 − フリマ）", f'{_FK["diff"]:+,}円')])}</div>
<p>この条件では買取のほうが{yen(_FK["diff"])}多くなります。同じカードで、買取に送るための送料{_FK_KSHIP}円と振込手数料{_FK_KFEE}円を自分が負担するとします。
買取の手取りは{yen(_FK2["kaitori"])}になり、フリマの手取りより{yen(-_FK2["diff"])}少なく、今度はフリマのほうが多くなります。買取率が同じでも、誰が送料を持つかで結果が入れ替わります。</p>
<h2>手取りが同じになる買取率</h2>
<div class="card note"><p>手取りが同じになる買取率 ＝（フリマの手取り ＋ 自分が負担する送料 ＋ 振込手数料）÷ 相場価格</p></div>
<p>買取率がこれより高ければ買取のほうが、低ければフリマのほうが手取りが多くなります。最初の例では{_FK["even"]}%、送料と振込手数料を負担する例では{_FK2["even"]}%です。
店の買取率をこの数字と比べれば、1枚ごとに手取りを計算し直さなくても判断できます。</p>
<h2>安いカードほど送料が重くなる</h2>
<p>販売手数料は価格に比例しますが、送料は価格に関係なく同じ額がかかります。そのため、手取りが同じになる買取率は相場価格で変わります。
販売手数料率{FK_DEF["fee"]}%・送料{FK_DEF["fship"]}円で、買取側の負担が0円の場合です。</p>
<div class="card note">{_cols(["相場価格", "フリマの手取り", "手取りが同じになる買取率"],
    [(f"{p:,}円", yen(furima_kaitori(p, **FK_DEF)["furima"]), f'{furima_kaitori(p, **FK_DEF)["even"]}%') for p in _FK_PRICES])}</div>
<p>安いカードでは送料の割合が大きくなり、低い買取率でも買取のほうが手取りが多くなることがあります。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("furima-vs-kaitori")} を開き、相場価格を入れます。</li>
<li>販売手数料率と送料を、自分が使う売り方の条件に書き換えます。</li>
<li>買取率を入れます。買取額が分かっているときは、買取額 ÷ 相場価格 × 100 が買取率です。</li>
<li>買取側で自分が負担する送料と振込手数料があれば入れます。</li></ol>
<p>両方の手取り、差額、手取りが同じになる買取率が表示されます。仕入れ値も含めた利益と利益率は {tool_link("card-roi")} で計算できます。</p>
<h2>この比べ方に入っていないもの</h2>
<ul><li><b>売れるまでの時間と値下げ</b>: フリマでは相場価格どおりに売れるものとして計算しています。値下げして売った場合は、その価格を相場価格の欄に入れて計算し直します。</li>
<li><b>手間と梱包材</b>: 出品・やりとり・梱包・発送の手間や、梱包材の費用は入っていません。梱包材の費用は送料に足して入れられます。</li>
<li><b>査定での減額</b>: 買取では、状態によって提示された額から下がることがあります。その場合は下がったあとの額で買取率を出します。</li>
<li><b>端数処理</b>: ツールは手数料と買取額の1円未満を切り捨てています。端数の扱いはサービスによって違うので、実際の額と数円ずれることがあります。</li></ul>
<p>手数料率・送料・買取率は、サービス・発送方法・店・時期によって変わります。最新の条件は、それぞれの公式の案内で確認してください。
この記事は計算の考え方を説明するもので、特定のサービスや店を勧めるものではありません。</p>""",
     ["furima-vs-kaitori", "card-roi"]),
]

# ---- くらし・仕事のツールの解説記事 -------------------------------------------------
# 書くのは数え方と計算式だけ。ポイントの付き方や書類の書式など、店や提出先で違うものは「確認してください」と書く。
# 計算例の数字は下の関数（src/lib.js と同じ式）で出す。同じ期待値を src/test.mjs の「解説記事の計算例」でも確かめている。


def age_ex(b, on):
    """(満年齢, 数え年)。src/lib.js の age と、src/app.js の数え年の式と同じ。"""
    return on[0] - b[0] - (on[1:] < b[1:]), on[0] - b[0] + 1


def school_ex(y, m, d):
    """入学・卒業年。src/lib.js の schoolYears と同じ。"""
    es = y + (6 if (m, d) <= (4, 1) else 7)
    return [("小学校", es, es + 6), ("中学校", es + 6, es + 9), ("高校", es + 9, es + 12), ("大学（4年制）", es + 12, es + 16)]


def discount_ex(price, off, point=0):
    """割引とポイント還元。src/lib.js の discount と同じ（1円未満・1ポイント未満は切り捨て）。率は整数で渡す。"""
    pay = price * (100 - off) // 100
    points = pay * point // 100
    return {"pay": pay, "points": points, "effective": pay - points}


def _ymd(d):
    return f"{d[0]}年{d[1]}月{d[2]}日"


def _wa(y):
    """3月・4月時点の和暦つきの年（平成2年〜の例に使う。2019年は4月30日まで平成31年）。"""
    assert y >= 1990
    return f"{y}年（{'平成' + str(y - 1988) if y <= 2019 else '令和' + str(y - 2018)}年）"


_AGE_B = (1990, 5, 15)
_AGE_ON = [(2026, 3, 1), (2026, 6, 1)]
_SC_A, _SC_B = (2000, 7, 10), (2001, 3, 3)   # 同じ学年になる2人（遅生まれと早生まれ）
_SC = school_ex(*_SC_A)
assert _SC == school_ex(*_SC_B)
_DC_PRICE = 10000
_DC_OFF, _DC_POINT, _DC_BOTH = discount_ex(_DC_PRICE, 20), discount_ex(_DC_PRICE, 0, 20), discount_ex(_DC_PRICE, 20, 10)

LIFE_GUIDES = [
    ("age-count", "満年齢と数え年の違いと、計算のしかた",
     "満年齢と数え年の数え方の違い、生まれ年と基準日から計算する式、誕生日の前後で2つの差が1歳か2歳に変わる理由を、計算例つきで説明します。",
     f"""<p>年齢の数え方には、満年齢と数え年の2つがあります。ふだん使うのは満年齢ですが、行事などで数え年が出てきて、何歳にあたるのか迷うことがあります。
ここでは、2つの数え方の違いと計算のしかたをまとめます。</p>
<h2>満年齢の数え方</h2>
<p>生まれた日を0歳とし、誕生日が来るたびに1歳を加えます。</p>
<div class="card note"><p>満年齢 ＝ 基準日の年 − 生まれ年（その年の誕生日がまだ来ていなければ、さらに1を引く）</p></div>
<h2>数え年の数え方</h2>
<p>生まれた年を1歳とし、元日（1月1日）が来るたびに1歳を加えます。誕生日は関係しません。同じ年に生まれた人は、年のあいだずっと同じ数え年です。</p>
<div class="card note"><p>数え年 ＝ 基準日の年 − 生まれ年 ＋ 1</p></div>
<h2>計算例</h2>
<p>{_ymd(_AGE_B)}生まれの人を、誕生日の前と後の2つの基準日で計算した例です。</p>
<div class="card note">{_cols(["基準日", "満年齢", "数え年"],
    [(_ymd(on), f"{age_ex(_AGE_B, on)[0]}歳", f"{age_ex(_AGE_B, on)[1]}歳") for on in _AGE_ON])}</div>
<p>満年齢は誕生日を境に1歳増えますが、数え年は同じ年のあいだ変わりません。</p>
<h2>差は1歳か2歳</h2>
<p>2つの式を比べると、数え年と満年齢の差は時期で決まります。</p>
<ul><li><b>その年の誕生日を迎えたあと</b>: 数え年 ＝ 満年齢 ＋ 1</li>
<li><b>元日から誕生日の前日まで</b>: 数え年 ＝ 満年齢 ＋ 2</li></ul>
<p>「数え年は満年齢に1を足す」とだけ覚えていると、誕生日の前は1歳ずれます。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("age")} を開き、生年月日を入れます。</li>
<li>基準日は今日の日付が入っています。別の日の年齢を知りたいときは、その日付に変えます。</li></ol>
<p>満年齢・数え年・生まれ年の和暦と干支・生まれてからの日数が表示されます。生まれ年だけから年ごとの年齢を一覧で見たいときは、
<a href="/born/">生まれ年の早見表</a> が使えます。和暦で書かれた生まれ年は {tool_link("wareki")} で西暦に直せます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>2月29日生まれ</b>: うるう年でない年には2月29日がありません。このサイトのツールは、その年は3月1日に満年齢を1歳加えています。</li>
<li><b>手続きで年齢が条件になるとき</b>: 制度によっては、いつの時点で満年齢に達したとみなすかが決められています（誕生日の前日とする扱いなど）。
日付が境目に近いときは、手続き先の案内で確認してください。</li>
<li><b>どちらで数えるか</b>: 長寿の祝いなどの行事は、数え年で数える場合も満年齢で数える場合もあります。地域や家の習慣によって違います。</li></ul>
<p>この記事は数え方と計算式を説明するものです。計算結果は参考値で、手続きに使う年齢は提出先の案内でご確認ください。</p>""",
     ["age", "wareki"]),
    ("resume-years", "履歴書の入学・卒業年の数え方（早生まれ・和暦と西暦）",
     "生年月日から小学校〜大学の入学年・卒業年を出す数え方を、早生まれの扱い、和暦と西暦のそろえ方、改元のあった年の書き方とあわせて、計算例つきで説明します。",
     f"""<p>履歴書の学歴欄を書くときに、入学や卒業が何年だったかを思い出せないことがあります。
浪人・留年・休学がなければ、入学年と卒業年は生年月日から計算できます。ここでは、その数え方をまとめます。</p>
<h2>同じ学年になるのは、4月2日から翌年4月1日生まれ</h2>
<p>学年は4月1日に始まり、翌年の3月31日に終わります。同じ学年になるのは、4月2日から翌年の4月1日までに生まれた人です。
1月1日から4月1日までに生まれた人は「早生まれ」と呼ばれ、前の年の4月2日以降に生まれた人と同じ学年になります。</p>
<p>4月1日生まれが早生まれに入るのは、年齢が誕生日の前日に1歳加わるものとして数えられ、4月1日生まれの人は3月31日に満6歳になる扱いのためです。</p>
<h2>生まれ年に足す数</h2>
<p>入学は4月、卒業は3月です。生まれ年に次の数を足すと、その年が出ます。</p>
<div class="card note">{_cols(["", "4月2日〜12月31日生まれ", "1月1日〜4月1日生まれ"], [
    ("小学校 入学", "＋7", "＋6"), ("小学校 卒業・中学校 入学", "＋13", "＋12"), ("中学校 卒業・高校 入学", "＋16", "＋15"),
    ("高校 卒業・大学 入学", "＋19", "＋18"), ("大学（4年制）卒業", "＋23", "＋22")])}</div>
<h2>計算例</h2>
<p>{_ymd(_SC_A)}生まれの人と、{_ymd(_SC_B)}生まれ（早生まれ）の人は同じ学年です。入学年と卒業年はどちらも次のようになります。</p>
<div class="card note">{_cols(["", "入学（4月）", "卒業（3月）"], [(n, _wa(a), _wa(b)) for n, a, b in _SC])}</div>
<h2>和暦と西暦</h2>
<p>年は、西暦と和暦のどちらかに書類の中でそろえると読みやすくなります。提出先から指定があるときは、それに従います。</p>
<p>改元のあった年は、月日で元号が変わります。2019年は4月30日までが平成31年、5月1日からが令和元年です。
上の例の高校卒業（2019年3月）と大学入学（2019年4月）は、和暦ではどちらも平成31年です。
西暦と和暦の対応は {tool_link("wareki")} で確かめられます。年ごとの対応は <a href="/era/">和暦の年の早見</a> にもあります。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("school")} を開き、生年月日を入れます。</li>
<li>小学校から大学までの入学年と卒業年が、西暦と和暦の両方で表示されます。</li></ol>
<p>生まれ年ごとの一覧は <a href="/born/">生まれ年の早見表</a> にもあります（例: <a href="/born/{_SC_A[0]}/">{_SC_A[0]}年生まれ</a>）。</p>
<h2>年がずれる場合</h2>
<ul><li><b>浪人・留年・休学・転入や編入</b>: その年数だけ、あとの年がずれます。</li>
<li><b>修業年限が4年でない学校</b>: 短期大学、専門学校、高等専門学校、6年制の学部などは、卒業までの年数が違います。入学年に、その学校の年数を足します。</li>
<li><b>海外の学校や、入学・卒業の月が違う学校</b>: この数え方は当てはまりません。</li></ul>
<p>計算で出した年は目安です。記憶と合わないときは、卒業証書や卒業証明書の日付で確かめるのが確実です。
履歴書の書式や、どこまでの学歴を書くかは、提出先の指定を確認してください。</p>""",
     ["school", "wareki"]),
    ("discount-vs-points", "「◯%オフ」と「◯%ポイント還元」の違いと、実質価格の計算",
     "同じ率でも、値引きとポイント還元では支払う額と得になる割合が違います。支払額・もらえるポイント・実質価格の出し方と、割引と還元が重なるときの計算を、例つきで説明します。",
     f"""<p>「20%オフ」と「20%ポイント還元」は、同じ20%でも中身が違います。値引きはその場の支払額が減り、ポイント還元は支払ったあとで次に使えるポイントが付きます。
ここでは、2つを同じものさしで比べる計算のしかたをまとめます。</p>
<h2>計算式</h2>
<div class="card note"><p>割引後の支払額 ＝ 元の価格 ×（100 − 割引率）÷ 100<br>もらえるポイント ＝ 支払額 × 還元率 ÷ 100<br>実質価格 ＝ 支払額 − もらえるポイント</p></div>
<p>実質価格は、1ポイントを1円として使い切る前提の数字です。</p>
<h2>同じ20%で比べてみる</h2>
<p>元の価格が{_DC_PRICE:,}円の場合です。</p>
<div class="card note">{_cols(["", "20%オフ", "20%ポイント還元"], [
    ("支払額", yen(_DC_OFF["pay"]), yen(_DC_POINT["pay"])), ("もらえるポイント", f'{_DC_OFF["points"]:,}pt', f'{_DC_POINT["points"]:,}pt'),
    ("実質価格", yen(_DC_OFF["effective"]), yen(_DC_POINT["effective"]))])}</div>
<p>実質価格は同じですが、手元から出ていくお金は{yen(_DC_POINT["pay"] - _DC_OFF["pay"])}違います。ポイントは、あとで使って初めて得になります。</p>
<h2>還元率を値引き率に直す</h2>
<p>20%還元では、{yen(_DC_POINT["pay"])}を払って、{yen(_DC_POINT["pay"])}の商品と{_DC_POINT["points"]:,}円分のポイントを受け取ります。
合わせて{yen(_DC_POINT["pay"] + _DC_POINT["points"])}分を{yen(_DC_POINT["pay"])}で買ったことになるので、値引きに直すと20%より小さくなります。</p>
<div class="card note"><p>値引きに直した率 ＝ 還元率 ÷（100 ＋ 還元率）× 100</p></div>
<div class="card note">{_cols(["還元率", "値引きに直した率"], [(f"{r}%", f"約{r / (100 + r) * 100:.2f}%") for r in (1, 5, 10, 20, 50)])}</div>
<p>還元率が高いほど、値引きとの差が大きくなります。これは、ポイントで支払った分にはポイントが付かない場合の計算です。</p>
<h2>割引と還元が重なるとき</h2>
<p>20%オフのうえに10%のポイント還元が付く場合、ポイントは割引後の支払額に対して計算します。</p>
<div class="card note">{_table([("割引後の支払額", yen(_DC_BOTH["pay"])), ("もらえるポイント", f'{_DC_BOTH["points"]:,}pt'), ("実質価格", yen(_DC_BOTH["effective"]))])}</div>
<p>実質価格は元の価格の{100 - _DC_BOTH["effective"] * 100 // _DC_PRICE}%引きにあたります。20%と10%を足した30%引きにはなりません。
「20%オフから、さらに10%オフ」のように割引が2回重なるときも同じで、率は足し算ではなく掛け算で決まります（0.8 × 0.9 ＝ 0.72）。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("discount")} を開き、元の価格を入れます。</li>
<li>割引率とポイント還元率を入れます。片方だけのときは、もう片方を0のままにします。</li></ol>
<p>割引後の支払額・値引き額・もらえるポイント・実質価格が表示されます。値引き額が元の価格の何%にあたるかを確かめるには {tool_link("percent")} が使えます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>ポイントが付く対象</b>: 税抜価格に付くか税込価格に付くか、割引後の額に付くか、送料に付くかは、店やサービスによって違います。ツールは、割引後の支払額に対して付く前提で計算しています。</li>
<li><b>端数処理</b>: ツールは1円未満と1ポイント未満を切り捨てています。実際の扱いは店によって違います。</li>
<li><b>上限・期限・使える場所</b>: 付与されるポイントに上限がある場合や、有効期限・使える店が限られる場合があります。使い切れなかった分は得になりません。</li></ul>
<p>還元の条件は店・サービス・時期によって変わります。最新の条件は、それぞれの公式の案内で確認してください。</p>""",
     ["discount", "percent"]),
    ("percent-basics", "割合（パーセント）の計算: 何%か・◯%はいくつか・増減率の出し方",
     "「AはBの何%か」「AのB%はいくつか」「AからBへ何%増えたか」の3つの式と、増減率で間違えやすい点（元にする数、%とポイントの違い）を、計算例つきで説明します。",
     f"""<p>割合の計算は、大きく3つに分かれます。「AはBの何%か」「AのB%はいくつか」「AからBへ何%増えたか（減ったか）」です。
式は短いのですが、どの数で割るかを取り違えると答えが変わります。ここでは3つの式と、間違えやすい点をまとめます。</p>
<h2>3つの式</h2>
<div class="card note">{_cols(["知りたいこと", "式", "例"], [
    ("AはBの何%か", "A ÷ B × 100", f"30は120の{30 / 120 * 100:g}%"),
    ("AのB%はいくつか", "A × B ÷ 100", f"120の30%は{120 * 30 / 100:g}"),
    ("AからBへの増減率", "（B − A）÷ A × 100", f"80から100へは{(100 - 80) / 80 * 100:g}%の増加")])}</div>
<h2>増減率は「変わる前の数」で割る</h2>
<p>増減率は、変わった量を、変わる前の数で割ります。そのため、同じ2つの数でも、どちらからどちらへ変わったかで率が違います。</p>
<ul><li>80から100へ: （100 − 80）÷ 80 × 100 ＝ {(100 - 80) / 80 * 100:g}%の増加</li>
<li>100から80へ: （80 − 100）÷ 100 × 100 ＝ −{(100 - 80) / 100 * 100:g}%（{(100 - 80) / 100 * 100:g}%の減少）</li></ul>
<p>20%減ったものを元に戻すには、20%ではなく25%増やす必要があります（80 × 1.25 ＝ 100）。</p>
<h2>続けて増減したとき</h2>
<p>10%増えたあとに10%減ると、元には戻りません。100が110になり、110の10%にあたる11が引かれて99になります。元より1%少なくなります。
率を続けて掛けるときは、足し引きではなく掛け算で考えます（1.1 × 0.9 ＝ 0.99）。</p>
<h2>「%」と「ポイント」の違い</h2>
<p>割合そのものが変わったときは、言い方が2つあります。ある割合が10%から15%になった場合です。</p>
<ul><li><b>差で言う</b>: 15 − 10 ＝ 5ポイントの増加</li>
<li><b>増減率で言う</b>: （15 − 10）÷ 10 × 100 ＝ 50%の増加</li></ul>
<p>「5%増えた」と書くと、どちらの意味か分からなくなります。差のときは「ポイント」と書くと区別できます。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("percent")} を開き、AとBに数を入れます。</li>
<li>「AはBの何%」「AのB%」「AからBへの増減率」の3つが同時に表示されます。使う行だけを読みます。</li></ol>
<p>たとえばAに80、Bに100を入れると、増減率の行に25%と表示されます。減ったときはマイナスの数で表示されます。
割引後の価格やポイント還元の計算は {tool_link("discount")} のほうが手早くできます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>0で割る場合</b>: Bが0のときの「AはBの何%か」と、Aが0のときの増減率は計算できません。</li>
<li><b>変わる前の数がマイナスのとき</b>: ツールは変わる前の数の絶対値で割っています。Aに−50、Bに−25を入れると、増減率は50%と表示されます。</li>
<li><b>表示の桁</b>: ツールは小数点以下6桁までで四捨五入して表示します。割り切れない数は、最後の桁が丸められています。</li></ul>""",
     ["percent", "discount"]),
]
# ---- くらし・仕事のツールの解説記事（追加分: 日数・割り勘・時間・時給換算・アスペクト比・進数変換）----
# 書くのは数え方と計算式だけ。計算例の数字は下の関数（src/lib.js と同じ式）で出し、同じ期待値を src/test.mjs の「解説記事の計算例」で確かめている。
# 金額はすべて計算例のための仮の数字（相場や実在の料金・賃金ではない）。


def days_ex(a, b):
    """日数の内訳。src/lib.js の daySpan と同じ（終了日が開始日以降の例にだけ使う）。"""
    d = (date(*b) - date(*a)).days
    assert d >= 0
    return {"days": d, "inclusive": d + 1, "weeks": d // 7, "rest": d % 7}


def after_ex(a, n):
    """n 日後の (年, 月, 日) と曜日。src/lib.js の addDays・weekday と同じ。"""
    r = date(*a) + timedelta(days=n)
    return (r.year, r.month, r.day), "月火水木金土日"[r.weekday()]


def _ymds(d):
    """表の中で使う短い日付（幅390pxで折り返さないように）。"""
    return f"{d[0]}/{d[1]}/{d[2]}"


def _ymdw(a, n):
    d, w = after_ex(a, n)
    return f"{_ymd(d)}（{w}）"


def warikan_ex(total, people, unit=1):
    """(1人あたり, おつり)。src/lib.js の splitBill と同じ（単位で切り上げ）。"""
    each = -(-total // (people * unit)) * unit
    return each, each * people - total


def dur(s):
    """「1:30」「-0:15」→ 分。src/lib.js の parseDuration と同じ（例に使う形だけ）。"""
    sign = -1 if s.startswith("-") else 1
    h, m = s.lstrip("-").split(":")
    assert 0 <= int(m) <= 59
    return sign * (int(h) * 60 + int(m))


def hm(minutes):
    """分 →「5:05」。src/lib.js の formatDuration と同じ。"""
    return f"{'-' if minutes < 0 else ''}{abs(minutes) // 60}:{abs(minutes) % 60:02d}"


def span_ex(start, end, brk=0):
    """開始〜終了の分と、休憩を引いた分。src/lib.js の timeDiff と同じ（終了が前なら翌日）。"""
    a, b = dur(start), dur(end)
    minutes = b - a + (1440 if b < a else 0)
    return minutes, minutes - brk


def _num(x):
    """小数6桁までで表示（src/app.js の n6 と同じ見え方。3桁区切りつき）。"""
    return f"{x:,.6f}".rstrip("0").rstrip(".")


def wage_ex(amount, kind, hours, days):
    """時給・日給・月給・年収。src/lib.js の wageConvert と同じ。"""
    hourly = amount / {"hour": 1, "day": hours, "month": hours * days, "year": hours * days * 12}[kind]
    return {"hourly": hourly, "daily": hourly * hours, "monthly": hourly * hours * days, "yearly": hourly * hours * days * 12}


def aspect_ex(w, h):
    """(最大公約数, 比率, 幅÷高さ)。src/lib.js の aspectRatio と同じ（整数どうし）。"""
    g = math.gcd(w, h)
    return g, f"{w // g}:{h // g}", _num(w / h)


def scale_ex(w, h, width=None, height=None):
    """比率を保ったときのもう片方。src/lib.js の aspectScale と、src/app.js の表示（小数第2位までと、四捨五入した整数）と同じ。"""
    v = width * h / w if width is not None else height * w / h
    if v == int(v):
        return f"{int(v):,}"
    return f"{_num(round(v, 2))}（整数にすると {int(v + 0.5):,}）"


def base_ex(n):
    """10進の整数 → (2進, 8進, 16進)。src/lib.js の baseConvert と同じ（16進は大文字）。"""
    return f"{n:b}", f"{n:o}", f"{n:X}"


def _div_rows(n, base):
    """n を base で割り続けたときの (式, 商, 余り) の行。"""
    out = []
    while n:
        q, r = divmod(n, base)
        out.append((f"{n} ÷ {base}", str(q), f"{r}（{r:X}）" if base == 16 and r > 9 else str(r)))
        n = q
    return out


_DY_FROM = (2026, 4, 1)
_DY_TO = [(2026, 4, 1), (2026, 4, 10), (2026, 5, 1), (2027, 4, 1)]
_DY_N = 100
_DY_LEAP = [((2026, 2, 1), (2026, 3, 1)), ((2028, 2, 1), (2028, 3, 1)), ((2026, 4, 1), (2027, 4, 1)), ((2027, 4, 1), (2028, 4, 1))]
_WK_TOTAL, _WK_PEOPLE = 10000, 3
_WK_UNITS = (1, 10, 100, 500, 1000)
_WK2_TOTAL, _WK2_PEOPLE, _WK2_ONE = 20000, 5, 5000   # 5人のうち1人が5,000円を払う例
_WK2 = warikan_ex(_WK2_TOTAL - _WK2_ONE, _WK2_PEOPLE - 1, 100)
_TM_LIST = ["1:30", "2:45", "0:50"]
_TM_SUM = sum(dur(s) for s in _TM_LIST)
_TM_SUB = "0:15"
_TM_DAY, _TM_NIGHT, _TM_BRK = ("9:00", "17:30"), ("22:00", "6:00"), 60
_TM_D, _TM_N = span_ex(*_TM_DAY, _TM_BRK), span_ex(*_TM_NIGHT, _TM_BRK)
_TM_WEEK = _TM_D[1] * 5
_WG_HOURS, _WG_DAYS = 8, 20   # ツールの初期値と同じ
_WG_A = wage_ex(1500, "hour", _WG_HOURS, _WG_DAYS)
_WG_B = wage_ex(4000000, "year", _WG_HOURS, _WG_DAYS)
_WG_MONTH = 250000
_AS = [(1920, 1080), (1280, 720), (1024, 768), (1080, 1080), (1080, 1920), (1366, 768)]
_AS_W, _AS_H = _AS[0]
_AS_G, _AS_R = aspect_ex(_AS_W, _AS_H)[:2]
_AS_ROUND = (1000, 563)   # 幅1000に対する高さ 562.5 を整数に丸めたサイズ
assert scale_ex(_AS_W, _AS_H, width=_AS_ROUND[0]).endswith(f"（整数にすると {_AS_ROUND[1]}）")
_BS = (10, 16, 100, 255, 1000)
_BS_AF = base_ex(175)

LIFE_GUIDES += [
    ("days-count", "日数計算のやり方: 初日を含む・含まないの違いと、◯日後の日付の数え方",
     "2つの日付の間の日数を数えるときの「初日を含む・含まない」の違い、◯日後と◯日目のずれ、曜日の求め方、うるう年で日数が変わる点を、計算例つきで説明します。",
     f"""<p>「この日からあの日まで何日あるか」は、数え方で答えが1日変わります。開始日を1日目として数えるかどうかの違いです。
ここでは、日数の2つの数え方と、◯日後の日付の出し方をまとめます。</p>
<h2>日数の計算方法: 初日を含まない・含む</h2>
<ul><li><b>初日を含まない</b>: 開始日の翌日を1日目として数えます。終了日から開始日を引いた日数です。</li>
<li><b>初日を含む</b>: 開始日を1日目として数えます。初日を含まない日数に1を足します。</li></ul>
<div class="card note"><p>日数（初日を含まない）＝ 終了日 − 開始日<br>日数（初日を含む）＝ 終了日 − 開始日 ＋ 1</p></div>
<h2>計算例</h2>
<p>開始日を{_ymd(_DY_FROM)}にした場合です。</p>
<div class="card note">{_cols(["終了日", "初日を含まない", "初日を含む", "週に換算"],
    [(_ymds(b), f'{days_ex(_DY_FROM, b)["days"]}日', f'{days_ex(_DY_FROM, b)["inclusive"]}日',
      f'{days_ex(_DY_FROM, b)["weeks"]}週と{days_ex(_DY_FROM, b)["rest"]}日') for b in _DY_TO])}</div>
<p>開始日と終了日が同じ日のときは、初日を含まない数え方では0日、含む数え方では1日です。週への換算は、初日を含まない日数を7で割った商と余りです。</p>
<h2>「◯日後」と「◯日目」は1日ずれる</h2>
<p>「◯日後」は開始日を0日目として数え、「◯日目」は開始日を1日目として数えます。そのため、{_DY_N}日目は{_DY_N - 1}日後と同じ日です。</p>
<div class="card note">{_table([(f"{_ymd(_DY_FROM)}の{_DY_N}日後", _ymdw(_DY_FROM, _DY_N)), (f"{_ymd(_DY_FROM)}を1日目とした{_DY_N}日目", _ymdw(_DY_FROM, _DY_N - 1))])}</div>
<h2>曜日の求め方</h2>
<p>曜日は7日で一巡するので、日数を7で割った余りの分だけ曜日が進みます。{_ymd(_DY_FROM)}は{after_ex(_DY_FROM, 0)[1]}曜日です。
{_DY_N} ÷ 7 ＝ {_DY_N // 7} 余り {_DY_N % 7} なので、{_DY_N}日後は{after_ex(_DY_FROM, 0)[1]}曜日から{_DY_N % 7}つ進んだ{after_ex(_DY_FROM, _DY_N)[1]}曜日です。
7の倍数の日数だけ先の日は、同じ曜日になります。</p>
<h2>うるう年で日数が変わる</h2>
<p>2月が29日まである年（うるう年）の2月29日をはさむと、同じ月日どうしでも日数が1日増えます。</p>
<div class="card note">{_cols(["開始日", "終了日", "初日を含まない日数"], [(_ymds(a), _ymds(b), f'{days_ex(a, b)["days"]}日') for a, b in _DY_LEAP])}</div>
<p>「1年後」を365日後として計算すると、2月29日をはさむときに1日ずれます。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("days")} を開きます。開始日には今日の日付が入っています。別の日から数えるときは書き換えます。</li>
<li>終了日を入れると、初日を含まない日数・初日を含む日数・週への換算が表示されます。</li>
<li>◯日後の日付を知りたいときは、「開始日から◯日後」の欄に日数を入れます。日付と曜日が表示されます。マイナスの整数を入れると◯日前の日付になります。</li></ol>
<p>生年月日から今日までの日数は {tool_link("age")} にも表示されます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>どちらで数えるか</b>: 期限や期間を、初日を含めて数えるか含めずに数えるかは、その決まりや相手との取り決めによって違います。
契約や手続きの期限は、書類や窓口の案内で確認してください。</li>
<li><b>「◯か月後」は日数では決まらない</b>: 月によって日数が違うので、30日後と1か月後は同じ日とは限りません。{_ymd((2026, 5, 1))}の30日後は{_ymd(after_ex((2026, 5, 1), 30)[0])}で、1か月後を同じ日付の6月1日とすると1日違います。</li>
<li><b>終了日が開始日より前のとき</b>: ツールは「◯日前」と表示します。</li></ul>
<p>この記事は日数の数え方を説明するものです。計算結果は参考値で、期限の扱いは提出先や相手方の案内でご確認ください。</p>""",
     ["days", "age"]),
    ("warikan-rounding", "割り勘の計算方法: 端数の切り上げ方と、おつりの出し方",
     "合計金額を人数で割ったときに出る端数を、10円・100円・500円などの単位で切り上げて集める計算方法と、余ったおつりの出し方、1人だけ多く払うときの計算を、例つきで説明します。",
     f"""<p>合計金額を人数で割ると、割り切れずに端数が出ることがあります。1円単位で集めるのは手間なので、きりのよい額に切り上げて集め、余りをおつりにします。
ここでは、その計算のしかたをまとめます。</p>
<h2>割り勘の計算式</h2>
<div class="card note"><p>1人あたり ＝（合計金額 ÷ 人数）を、決めた単位で切り上げた額<br>集まる金額 ＝ 1人あたり × 人数<br>おつり ＝ 集まる金額 − 合計金額</p></div>
<p>切り上げるのは、切り捨てると足りなくなるからです。{_WK_TOTAL:,}円を{_WK_PEOPLE}人で割ると{_WK_TOTAL // _WK_PEOPLE:,}円あまりで、
{_WK_TOTAL // _WK_PEOPLE:,}円ずつ集めると{_WK_TOTAL // _WK_PEOPLE * _WK_PEOPLE:,}円にしかならず、{_WK_TOTAL - _WK_TOTAL // _WK_PEOPLE * _WK_PEOPLE}円足りません。</p>
<h2>計算例: 切り上げる単位で変わる額</h2>
<p>合計{_WK_TOTAL:,}円を{_WK_PEOPLE}人で割る場合です。金額は計算例のための仮の数字です。</p>
<div class="card note">{_cols(["切り上げ単位", "1人あたり", "集まる金額", "おつり"],
    [(f"{u:,}円", yen(warikan_ex(_WK_TOTAL, _WK_PEOPLE, u)[0]), yen(warikan_ex(_WK_TOTAL, _WK_PEOPLE, u)[0] * _WK_PEOPLE),
      yen(warikan_ex(_WK_TOTAL, _WK_PEOPLE, u)[1])) for u in _WK_UNITS])}</div>
<p>単位を大きくするほど集めやすくなりますが、おつりも増えます。おつりをどうするかは、先に決めておくと後で迷いません。</p>
<h2>1人だけ多く払うときのやり方</h2>
<p>全員が同じ額でないときは、先に決まっている人の分を引いてから、残りを残りの人数で割ります。</p>
<ol><li>合計金額から、多く（または少なく）払う人の額を引きます。</li>
<li>残った金額を、残りの人数で割って切り上げます。</li></ol>
<p>合計{_WK2_TOTAL:,}円・{_WK2_PEOPLE}人で、1人が{_WK2_ONE:,}円を払う場合です。残りは{_WK2_TOTAL - _WK2_ONE:,}円で、これを{_WK2_PEOPLE - 1}人で割ります。
100円単位で切り上げると1人あたり{yen(_WK2[0])}、おつりは{yen(_WK2[1])}です。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("warikan")} を開き、合計金額を入れます。</li>
<li>人数を入れます（初期値は2人です）。</li>
<li>切り上げ単位を、1円・10円・100円・500円・1000円から選びます（初期値は100円です）。</li></ol>
<p>1人あたり・集まる金額・おつり（余り）が表示されます。1人だけ多く払うときは、上の手順で引いたあとの金額と残りの人数を入れます。
税抜の合計しか分からないときは、先に {tool_link("tax")} で税込の額に直してから入れます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>合計は実際に支払う額を入れる</b>: 税や追加の料金が別に加わる場合は、加えたあとの額を入れます。</li>
<li><b>1円単位でもおつりは出る</b>: 割り切れないときは、1円単位でも切り上げた分が余ります。上の例では{yen(warikan_ex(_WK_TOTAL, _WK_PEOPLE, 1)[1])}です。</li>
<li><b>全員が同じ額になる計算</b>: ツールは、全員が同じ額を払う前提です。金額は円の整数で入れます。</li></ul>""",
     ["warikan", "tax"]),
    ("time-addition", "時間の足し算・引き算のやり方: 分に直す計算方法と、勤務時間の出し方",
     "「1時間30分＋2時間45分」のような時間の足し算・引き算を分に直して計算する方法と、開始〜終了から休憩を引いた時間の出し方、7時間30分と7.5時間の違いを、計算例つきで説明します。",
     f"""<p>時間は60分で1時間に繰り上がるので、ふつうの数のようにそのまま足すと間違えます。1:30 と 2:45 を足しても 3:75 にはなりません。
ここでは、時間の足し算・引き算のやり方と、開始時刻と終了時刻から時間を出す方法をまとめます。</p>
<h2>時間の足し算の計算方法</h2>
<ol><li>それぞれの時間を分に直します（時 × 60 ＋ 分）。</li>
<li>分どうしを足します。引くときは引きます。</li>
<li>合計を60で割ります。商が「時」、余りが「分」です。</li></ol>
<h2>計算例</h2>
<div class="card note">{_cols(["時間", "分に直す"], [(s, f"{dur(s)}分") for s in _TM_LIST] + [("合計", f"{_TM_SUM}分 ＝ {hm(_TM_SUM)}")])}</div>
<p>{_TM_SUM} ÷ 60 ＝ {_TM_SUM // 60} 余り {_TM_SUM % 60} なので、合計は{_TM_SUM // 60}時間{_TM_SUM % 60}分です。
ここから {_TM_SUB} を引くと、{_TM_SUM} − {dur(_TM_SUB)} ＝ {_TM_SUM - dur(_TM_SUB)}分で、{hm(_TM_SUM - dur(_TM_SUB))} になります。</p>
<h2>開始時刻と終了時刻から時間を出す</h2>
<p>終了時刻から開始時刻を引きます。時刻も「0時からの分」に直すと、同じやり方で計算できます。
終了が翌日になるときは、終了時刻に24時間（1,440分）を足してから引きます。</p>
<div class="card note">{_cols(["開始〜終了", "時間", f"休憩{_TM_BRK}分を引いた時間"], [
    (f"{_TM_DAY[0]}〜{_TM_DAY[1]}", hm(_TM_D[0]), hm(_TM_D[1])), (f"{_TM_NIGHT[0]}〜翌日{_TM_NIGHT[1]}", hm(_TM_N[0]), hm(_TM_N[1]))])}</div>
<h2>「7:30」と「7.5時間」の違い</h2>
<p>「時:分」の分を60で割ると、小数の時間になります。7時間30分は7.5時間で、7.3時間ではありません。時間に単価を掛けるときは、小数の時間に直してから掛けます。</p>
<div class="card note">{_cols(["時:分", "小数の時間"], [(s, f"{_num(dur(s) / 60)}時間") for s in ("0:15", "0:20", "0:30", "0:45", hm(_TM_D[1]))])}</div>
<p>20分のように60を割り切れない分は、小数が続きます。表は小数第6位までの表示です。</p>
<h2>24時間を超える合計</h2>
<p>合計は24時間を超えてもそのまま書けます。{hm(_TM_D[1])} を5日分足すと、{_TM_D[1]} × 5 ＝ {_TM_WEEK:,}分で、{hm(_TM_WEEK)}（{_num(_TM_WEEK / 60)}時間）です。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("time-calc")} を開き、足したい時間を1行に1つ、「1:30」のように「時:分」で入れます。引く時間は先頭に - を付けます。</li>
<li>開始〜終了の時間差を出すときは、開始と終了の時刻を入れます。休憩があれば分で入れます。</li></ol>
<p>結果は「{hm(_TM_SUM)}（{_num(_TM_SUM / 60)}時間・{_TM_SUM}分）」のように、時:分・小数の時間・分の3つで表示されます。
時給から日給や月給を出す計算は {tool_link("hourly-wage")} でできます。1日の労働時間の欄には、7.5 のように小数の時間を入れます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>分は00〜59で書く</b>: 「1:75」のような書き方は読めません。2:15 と書きます。</li>
<li><b>終了が開始より前の時刻のとき</b>: ツールは翌日の終了として計算します。開始と終了が同じ時刻のときは0分です。</li>
<li><b>何を勤務時間に数えるか</b>: 休憩の扱いや、端数の丸め方は職場の決まりによります。ツールは入れた時刻の差を計算するだけです。</li>
<li><b>秒は扱わない</b>: ツールが扱うのは時と分です。</li></ul>""",
     ["time-calc", "hourly-wage"]),
    ("wage-convert", "時給から月給・年収を計算する方法（時給・日給・月給・年収の換算）",
     "時給・日給・月給・年収を互いに換算する計算式と、1日の労働時間と月の勤務日数の置き方で結果がどれだけ変わるかを、計算例つきで説明します。税金などを引く前の額面の計算です。",
     f"""<p>時給で書かれた金額と、月給や年収で書かれた金額は、そのままでは比べられません。比べるには、同じ単位に直します。
ここでは、時給・日給・月給・年収を互いに換算する式と、その前提をまとめます。</p>
<h2>換算の計算式</h2>
<div class="card note"><p>日給 ＝ 時給 × 1日の労働時間<br>月給 ＝ 日給 × 月の勤務日数<br>年収 ＝ 月給 × 12</p></div>
<p>逆向きは割り算です。年収を12で割ると月給、月給を月の勤務日数で割ると日給、日給を1日の労働時間で割ると時給になります。
月の労働時間は「1日の労働時間 × 月の勤務日数」です。</p>
<h2>計算例: 時給から月給・年収</h2>
<p>時給1,500円、1日{_WG_HOURS}時間、月{_WG_DAYS}日の場合です。金額は計算例のための仮の数字で、時間と日数はツールの初期値と同じ一例です。</p>
<div class="card note">{_table([("日給", yen(_WG_A["daily"])), ("月給", yen(_WG_A["monthly"])), ("年収（月給×12）", yen(_WG_A["yearly"])),
    ("月の労働時間", f"{_WG_HOURS * _WG_DAYS}時間")])}</div>
<h2>計算例: 年収から時給</h2>
<p>同じ前提で、年収4,000,000円を逆向きに直した場合です。割り切れないので、1円未満を四捨五入しています。</p>
<div class="card note">{_table([("月給", yen(_WG_B["monthly"])), ("日給", yen(_WG_B["daily"])), ("時給", yen(_WG_B["hourly"]))])}</div>
<h2>前提で結果が変わる</h2>
<p>換算の結果は、1日の労働時間と月の勤務日数をどう置くかで変わります。月給{_WG_MONTH:,}円・1日{_WG_HOURS}時間で、月の勤務日数だけを変えた場合です。</p>
<div class="card note">{_cols(["月の勤務日数", "月の労働時間", "時給"],
    [(f"{d}日", f"{_WG_HOURS * d}時間", yen(wage_ex(_WG_MONTH, "month", _WG_HOURS, d)["hourly"])) for d in (20, 21, 22)])}</div>
<p>同じ月給でも、勤務日数が多いほど時給に直した額は低くなります。2つの金額を比べるときは、同じ前提に揃えてから換算します。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("hourly-wage")} を開き、金額を入れます。</li>
<li>金額の種類を、時給・日給・月給・年収から選びます。</li>
<li>1日の労働時間と月の勤務日数を、自分の条件に書き換えます（初期値の{_WG_HOURS}時間・{_WG_DAYS}日は一例です）。</li></ol>
<p>時給・日給・月給・年収（月給×12）・月の労働時間が表示されます。1日の労働時間が7時間30分のときは、7.5 と入れます。
「時:分」と小数の時間の対応は {tool_link("time-calc")} で確かめられます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>額面の計算</b>: 税金や社会保険料を引く前の額です。手取りの額ではありません。</li>
<li><b>入っていないもの</b>: 残業の割増、賞与、交通費、各種の手当は計算に入っていません。</li>
<li><b>月の勤務日数は月によって違う</b>: 1年を通した目安にするなら、年間の勤務日数を12で割った数を入れます。</li>
<li><b>年収は月給の12倍として計算</b>: 賞与などがあるときは、別に足します。</li>
<li><b>表示の端数</b>: ツールは1円未満を四捨五入して表示します。</li></ul>
<p>この記事は換算の式を説明するもので、労働条件や税・社会保険についての助言ではありません。実際の条件は、勤務先や募集の案内でご確認ください。</p>""",
     ["hourly-wage", "time-calc"]),
    ("aspect-ratio", "アスペクト比の計算方法: 16:9・4:3の求め方と、比率を保ったサイズ変更",
     "画像や画面の幅と高さからアスペクト比（16:9、4:3 など）を求める計算方法と、比率を保ったまま幅や高さを変えるときの式、整数に丸めたときのずれを、計算例つきで説明します。",
     f"""<p>アスペクト比とは、画像や画面の幅と高さの比のことです。「16:9」のように、幅を先、高さを後にして、いちばん簡単な整数の比で書きます。
ここでは、幅と高さから比率を求める方法と、比率を保ったままサイズを変える計算をまとめます。</p>
<h2>アスペクト比の求め方</h2>
<p>幅と高さを、両方を割り切れるいちばん大きい数（最大公約数）で割ります。</p>
<div class="card note"><p>比率 ＝（幅 ÷ 最大公約数）:（高さ ÷ 最大公約数）</p></div>
<p>{_AS_W}×{_AS_H} の場合、最大公約数は{_AS_G}です。{_AS_W} ÷ {_AS_G} ＝ {_AS_W // _AS_G}、{_AS_H} ÷ {_AS_G} ＝ {_AS_H // _AS_G} なので、比率は {_AS_R} です。</p>
<h2>計算例</h2>
<div class="card note">{_cols(["幅×高さ", "比率", "幅÷高さ"], [(f"{w}×{h}", *aspect_ex(w, h)[1:]) for w, h in _AS])}</div>
<p>{_AS[-1][0]}×{_AS[-1][1]} は 16:9 に近いサイズですが、16:9 ちょうどではなく {aspect_ex(*_AS[-1])[1]} になります。
比率が簡単な整数にならないときは、「幅÷高さ」の数字で見比べます。16:9 は約{aspect_ex(16, 9)[2]}です。</p>
<h2>比率を保ってサイズを変える計算</h2>
<div class="card note"><p>新しい高さ ＝ 新しい幅 × 元の高さ ÷ 元の幅<br>新しい幅 ＝ 新しい高さ × 元の幅 ÷ 元の高さ</p></div>
<p>元のサイズが {_AS_W}×{_AS_H}（{_AS_R}）の場合です。</p>
<div class="card note">{_table([(f"幅 {w:,} のときの高さ", scale_ex(_AS_W, _AS_H, width=w)) for w in (1280, 800, 1000)]
    + [("高さ 600 のときの幅", scale_ex(_AS_W, _AS_H, height=600))])}</div>
<h2>整数に丸めるとずれる</h2>
<p>画像のサイズは整数で指定するので、割り切れないときはどちらかに丸めます。丸めると、比率はわずかに変わります。
{_AS_ROUND[0]}×{_AS_ROUND[1]} の「幅÷高さ」は{aspect_ex(*_AS_ROUND)[2]}で、16:9 の約{aspect_ex(16, 9)[2]}とは少し違います。
ぴったり同じ比率にしたいときは、幅を{_AS_W // _AS_G}の倍数にします（高さは{_AS_H // _AS_G}の倍数になります）。</p>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("aspect")} を開き、幅と高さを入れます（初期値は {_AS_W} と {_AS_H} です）。比率と「幅÷高さ」が表示されます。</li>
<li>サイズを変えたいときは、新しい幅か新しい高さを入れます。同じ比率のときの、もう片方の長さが表示されます。</li></ol>
<p>幅と高さの欄に 16 と 9 のように比率そのものを入れて、新しい幅から高さを求めることもできます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>幅が先、高さが後</b>: 16:9 は横長、9:16 は縦長です。順番を逆にすると向きが変わります。</li>
<li><b>小数を含むとき</b>: 幅か高さに小数があると、ツールは「幅÷高さ:1」の形で表示します。</li>
<li><b>求められるサイズ</b>: 投稿先や機器が指定するサイズや比率は、それぞれの案内で確認してください。この記事では扱いません。</li></ul>""",
     ["aspect"]),
    ("base-conversion", "2進数・16進数の変換のやり方: 10進数から直す計算方法と対応表",
     "10進数を2進数・16進数に直す計算方法（割って余りを並べる）と、2進数・16進数を10進数に戻す方法、2進数4桁と16進数1桁の対応を、計算例と対応表つきで説明します。",
     f"""<p>ふだん使っている数は、10になると桁が上がる10進数です。コンピューターの分野では、2進数や、それを短く書ける16進数も使われます。
ここでは、10進数との変換のやり方をまとめます。</p>
<h2>2進数・8進数・16進数とは</h2>
<ul><li><b>2進数</b>: 0と1だけを使い、2になると桁が上がります。</li>
<li><b>8進数</b>: 0〜7を使い、8になると桁が上がります。</li>
<li><b>16進数</b>: 0〜9とA〜Fを使い、16になると桁が上がります。Aが10、Bが11、Cが12、Dが13、Eが14、Fが15です。</li></ul>
<h2>10進数から2進数への変換のやり方</h2>
<p>2で割って余りを書きとめ、商をまた2で割ります。商が0になるまで続け、余りを最後に出たものから順に並べます。13 の場合です。</p>
<div class="card note">{_cols(["割り算", "商", "余り"], _div_rows(13, 2))}</div>
<p>余りを下から読むと {base_ex(13)[0]} です。16進数に直すときは、2の代わりに16で割ります。255 の場合です。</p>
<div class="card note">{_cols(["割り算", "商", "余り"], _div_rows(255, 16))}</div>
<p>余りを下から読むと {base_ex(255)[2]} です。</p>
<h2>2進数・16進数から10進数に戻す計算方法</h2>
<p>各桁の数に、その桁の重みを掛けて足します。重みは右の桁から、2進数なら 1・2・4・8…、16進数なら 1・16・256…と増えます。</p>
<ul><li>2進数の {base_ex(13)[0]}: 1×8 ＋ 1×4 ＋ 0×2 ＋ 1×1 ＝ {int(base_ex(13)[0], 2)}</li>
<li>16進数の {base_ex(1000)[2]}: 3×256 ＋ 14×16 ＋ 8×1 ＝ {int(base_ex(1000)[2], 16):,}（Eは14）</li></ul>
<h2>2進数4桁は16進数1桁</h2>
<p>2進数の4桁は、ちょうど16進数の1桁にあたります。2進数を右から4桁ずつに区切り、それぞれを16進数の1桁に置き換えると変換できます。</p>
<p>{_BS_AF[0][:4]} {_BS_AF[0][4:]} は、{_BS_AF[0][:4]} が {_BS_AF[2][0]}、{_BS_AF[0][4:]} が {_BS_AF[2][1]} なので、16進数では {_BS_AF[2]}（10進数の175）です。</p>
<h2>対応表</h2>
<div class="card note">{_cols(["10進数", "2進数", "8進数", "16進数"], [(f"{n}", *base_ex(n)) for n in _BS])}</div>
<h2>ツールで計算する手順</h2>
<ol><li>{tool_link("base-convert")} を開き、数値を入れます。</li>
<li>入れた数が何進数かを、10進数・2進数・8進数・16進数から選びます。</li></ol>
<p>2進数・8進数・10進数・16進数の4つが同時に表示されます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>同じ「10」でも値が違う</b>: 2進数の 10 は10進数の2、16進数の 10 は10進数の16です。何進数で書いた数かを書き添えると取り違えません。</li>
<li><b>整数だけ</b>: ツールが変換できるのは整数です。小数は変換できません。</li>
<li><b>負の数</b>: ツールは、先頭に - を付けたまま変換します。10進数の -5 は、2進数では -{base_ex(5)[0]} と表示されます。2の補数表現ではありません。</li>
<li><b>16進数の英字</b>: 結果は大文字で表示されます。入力は小文字でもかまいません。</li></ul>""",
     ["base-convert"]),
]
# ---- くらし・仕事のツールの解説記事（追加分: 文字数・単位換算・全角半角・パスワードの組み合わせの数）----
# 方針は上と同じ。例の値は下の関数（src/lib.js と同じ式）で出し、同じ期待値を src/test.mjs の「解説記事の計算例（追加分2）」で確かめている。
# 投稿先ごとの文字数の上限、利用先ごとのパスワードの要件、解読にかかる時間は書かない（確かめられない・変わるため）。
# 乱数・抽選（結果が毎回変わり、例を lib.js の値と合わせられない）と、ひらがな・カタカナ変換（ツールの説明の言い換えになる）には記事を作っていない。


def count_ex(s):
    """文字数の内訳。src/lib.js の countText と同じ（例に使う空白は、半角スペース・全角スペース・改行だけ）。"""
    assert not re.search(r"[\r\t\v\f]", s)
    return {"all": len(s), "noSpace": sum(c not in " 　\n" for c in s), "lines": len(s.split("\n")) if s else 0,
            "bytes": len(s.encode("utf-8")), "pages": -(-len(s.replace("\n", "")) // 400)}


# src/lib.js の UNITS のうち、記事の例に使うもの（同じ値）
_UNITS = {"面積": {"㎡": 1, "坪": 400 / 121, "畳（中京間・目安）": 1.6562},
          "長さ": {"cm": 1, "m": 100, "インチ": 2.54, "フィート": 30.48, "尺": 100 / 3.3, "寸": 10 / 3.3},
          "容量": {"mL": 1, "合": 180.39, "升": 1803.9, "カップ（日本）": 200},
          "重さ": {"g": 1, "kg": 1000, "ポンド": 453.59237, "オンス": 28.349523125, "貫": 3750, "匁": 3.75}}


def unit_ex(group, value, a, b):
    """単位変換の表示。src/lib.js の convert と、src/app.js の表示（有効数字8桁）と同じ。"""
    u = _UNITS[group]
    return _num(float(f"{value * u[a] / u[b]:.8g}"))


def to_half(s):
    """src/lib.js の toHalf と同じ（！〜～ を半角に、全角スペースを半角スペースに）。"""
    return "".join(chr(ord(c) - 0xFEE0) if "！" <= c <= "～" else " " if c == "　" else c for c in s)


def to_full(s):
    """src/lib.js の toFull と同じ（! 〜 ~ を全角に、半角スペースを全角スペースに）。"""
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else "　" if c == " " else c for c in s)


def pw_valid(sizes, length):
    """各種類の文字が1文字以上入る並びの数（包除原理）。src/lib.js の password が受け入れる並びの数と同じ。"""
    total = 0
    for mask in range(1 << len(sizes)):
        out = [n for i, n in enumerate(sizes) if mask >> i & 1]
        total += (-1) ** len(out) * (sum(sizes) - sum(out)) ** length
    return total


def _big(n):
    """大きな整数を「約1.2×10^28」の形にする（上から2桁に四捨五入）。1000万未満はそのまま。"""
    ex = len(str(n)) - 1
    if ex < 7:
        return f"{n:,}"
    m = (n + 5 * 10 ** (ex - 2)) // 10 ** (ex - 1)
    if m == 100:
        m, ex = 10, ex + 1
    return f"約{m // 10}.{m % 10}×10<sup>{ex}</sup>"


def _tenth(a, b):
    """a ÷ b を小数第1位に四捨五入した文字列（整数だけで計算する）。"""
    r = (a * 20 + b) // (2 * b)
    return f"{r // 10}.{r % 10}"


_CT = "文字数を 数える\n例の文です。"   # 1行目に半角スペースが1つ、行の間に改行が1つ
_CT_R = count_ex(_CT)
_CT_PAGES = (400, 401, 800, 1200, 2000)
_CT_BYTES = [("半角の英数字（A）", "A"), ("全角の英数字（Ａ）", "Ａ"), ("ひらがな（あ）", "あ"), ("漢字（漢）", "漢"), ("半角カタカナ（ｱ）", "ｱ"),
             ("顔の絵文字", chr(0x1F600)), ("半角スペース", " "), ("全角スペース", "　")]
_CT_FLAG = chr(0x1F1EF) + chr(0x1F1F5)                                    # 日本の国旗の絵文字（符号2つ）
_CT_FAMILY = "‍".join(chr(c) for c in (0x1F468, 0x1F469, 0x1F467))   # 大人2人と子ども1人の絵文字（符号5つ）
_UN_TSUBO = (1, 10, 20, 30, 40, 50, 100)
_UN_SQM = (50, 60, 70, 80, 100, 200)
_UN_INCH = (1, 5, 10, 24, 32, 55)
_UN_KEN = unit_ex("長さ", 6, "尺", "m")   # 1間 = 6尺
_ZH_HALF = ["ＡＢＣ１２３", "２０２６／０４／０１", "ａｂｃ＠ｅｘａｍｐｌｅ．ｃｏｍ", "１，０００円（税込）"]
_ZH_FULL = ["abc 123", "No.1"]
_ZH_KEEP = "ー〜。、「」・￥カナｶﾅ"   # 「半角にする」でも変わらない文字
assert to_half(_ZH_KEEP) == _ZH_KEEP and to_half("～－") == "~-"
_ZH_N = ord("~") - ord("!") + 1
# パスワード生成が使う文字（src/app.js の SETS をそのまま読む。画面の文字が変われば記事の数も変わる）
_PW_SETS = dict(re.findall(r'(\w+): "([^"]+)"', re.search(r"const SETS = \{(.+?)\};", (ROOT / "src" / "app.js").read_text(encoding="utf-8")).group(1)))
assert list(_PW_SETS) == ["lower", "upper", "digit", "symbol"] and all(len(set(v)) == len(v) for v in _PW_SETS.values())
_PW_N = {k: len(v) for k, v in _PW_SETS.items()}
_PW_FULL = {"lower": "abcdefghijklmnopqrstuvwxyz", "upper": "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "digit": "0123456789"}
_PW_CUT = {k: "・".join(c for c in v if c not in _PW_SETS[k]) for k, v in _PW_FULL.items()}   # 除いている文字
_PW_ALNUM = sum(len(v) for v in _PW_FULL.values())
_PW_3 = _PW_N["lower"] + _PW_N["upper"] + _PW_N["digit"]   # 初期設定（英小文字・英大文字・数字）
_PW_4 = _PW_3 + _PW_N["symbol"]
_PW_LEN = 16                                                # ツールの初期値
_PW_LENS = (8, 12, 16, 20, 24)
_PW_KINDS = [("数字だけ", _PW_N["digit"]), ("英小文字だけ", _PW_N["lower"]), ("英小文字＋英大文字", _PW_N["lower"] + _PW_N["upper"]),
             ("英小文字＋英大文字＋数字", _PW_3), ("4種類すべて", _PW_4)]
_PW_A, _PW_B = _PW_N["lower"] ** 20, _PW_4 ** 12            # 種類が少なく長い場合と、種類が多く短い場合
assert _PW_A > _PW_B
_PW_ALL3 = [_PW_N[k] for k in ("lower", "upper", "digit")]
_PW_OK = [(f"{_PW_LEN}文字・3種類（初期設定）", _PW_ALL3, _PW_LEN), ("8文字・4種類すべて", list(_PW_N.values()), 8)]

LIFE_GUIDES += [
    ("text-count", "文字数の数え方: 空白・改行を含む・含まないの違いと、原稿用紙の枚数・バイト数",
     "文章の文字数を数えるときの「空白・改行を含む・含まない」の違い、400字詰め原稿用紙の枚数への換算、文字数とバイト数の違い、絵文字の数え方を、計算例つきで説明します。",
     f"""<p>「◯字以内」と決められた文章を書くとき、空白や改行を数に入れるかどうかで文字数は変わります。
数え方は1つに決まっていないので、どの数え方の数字なのかを分けて見る必要があります。ここでは、文字数の数え方の違いと、原稿用紙の枚数・バイト数への直し方をまとめます。</p>
<h2>文字数の数え方: 空白・改行を含む・含まない</h2>
<ul><li><b>空白・改行を含む</b>: 文字のほかに、半角スペース・全角スペース・改行も1文字として数えます。</li>
<li><b>空白・改行を除く</b>: スペースと改行を数に入れず、文字だけを数えます。</li></ul>
<p>このサイトのツールでは、句読点やかっこなどの記号は、どちらの数え方でも1文字です。全角の文字も半角の文字も、同じ1文字として数えます。</p>
<h2>計算例</h2>
<p>次の2行の文章を数えた場合です。1行目の「を」のあとに、半角スペースが1つあります。</p>
<div class="card note"><p>{e(_CT).replace(chr(10), "<br>")}</p></div>
<div class="card note">{_table([("文字数（空白・改行を含む）", f'{_CT_R["all"]}文字'), ("空白・改行を除く", f'{_CT_R["noSpace"]}文字'),
    ("行数", f'{_CT_R["lines"]}行'), ("バイト数（UTF-8）", f'{_CT_R["bytes"]}バイト')])}</div>
<p>文字が{_CT_R["noSpace"]}、半角スペースが{_CT.count(" ")}つ、改行が{_CT.count(chr(10))}つで、合わせて{_CT_R["all"]}文字です。</p>
<h2>原稿用紙の枚数に換算する方法</h2>
<div class="card note"><p>原稿用紙の枚数 ＝ 改行を除いた文字数 ÷ 400 を切り上げた数</p></div>
<p>400字詰めの原稿用紙に、すき間なく詰めて書いたとした枚数です。スペースは1文字として数えます。</p>
<div class="card note">{_cols(["改行を除いた文字数", "原稿用紙の枚数"], [(f"{n:,}文字", f'{count_ex("あ" * n)["pages"]}枚') for n in _CT_PAGES])}</div>
<p>実際の原稿用紙では、改行をすると行の残りのマスが空きます。段落の書き出しを1マス空ける書き方もあります。
そのため、実際に書いたときの枚数は、この換算より多くなることがあります。</p>
<h2>文字数とバイト数の違い</h2>
<p>バイト数は、文字をデータとして保存するときの大きさです。1文字が何バイトになるかは、文字の種類と文字コードによって違います。
ツールが表示するのは、UTF-8 という文字コードでのバイト数です。</p>
<div class="card note">{_cols(["文字", "UTF-8 のバイト数"], [(k, f'{count_ex(c)["bytes"]}バイト') for k, c in _CT_BYTES])}</div>
<p>ひらがな・カタカナ・漢字が中心の文章では、バイト数は文字数の3倍に近くなります。上の例は{_CT_R["all"]}文字で{_CT_R["bytes"]}バイトです。
「◯バイト以内」と決められているときは、文字数ではなくバイト数の行を見ます。別の文字コードで数える決まりのときは、バイト数が変わります。</p>
<h2>ツールで数える手順</h2>
<ol><li>{tool_link("count")} を開き、文章を入力するか貼り付けます。</li>
<li>入力するたびに、文字数・空白と改行を除く文字数・行数・原稿用紙（400字）の枚数・バイト数（UTF-8）が表示されます。</li></ol>
<p>入力した文章は外部に送信されません。全角の英数字を半角にそろえてから数えたいときは {tool_link("zenhan")} が使えます。
そろえても文字数は変わりませんが、バイト数は変わります。</p>
<h2>気をつけるところ</h2>
<ul><li><b>どの数え方で数えるか</b>: 文字数に上限や指定があるとき、空白・改行を含めるか、半角の文字をどう数えるかは、提出先や投稿先によって違います。それぞれの案内で確認してください。</li>
<li><b>絵文字</b>: 1つの符号で表される絵文字は1文字と数えます。いくつかの符号を組み合わせて作られている絵文字は、見た目が1つでも2文字以上と数えます。
ツールでは、日本の国旗の絵文字は{count_ex(_CT_FLAG)["all"]}文字、大人2人と子ども1人が並んだ家族の絵文字は{count_ex(_CT_FAMILY)["all"]}文字になります。</li>
<li><b>行数</b>: 改行で区切った数です。画面の幅で折り返された行は数えません。文章の最後が改行で終わっていると、そのあとの空の行も1行に数えます。</li>
<li><b>全角スペースとタブ</b>: 「空白・改行を除く」では、半角スペースのほかに、全角スペースとタブも除きます。</li></ul>""",
     ["count", "zenhan"]),
    ("tsubo-sqm", "坪と平米（㎡）の換算のやり方: 計算式と早見表、インチとセンチの換算",
     "坪を平米（㎡）に、平米を坪に直す計算式と早見表、1坪が約3.3㎡になる理由、インチ・フィートとセンチ、ポンド・オンスとグラムの換算を、計算例つきで説明します。",
     f"""<p>土地や部屋の広さは、平方メートル（㎡、平米）で書かれていることも、坪で書かれていることもあります。2つを比べるには、どちらかの単位にそろえます。
ここでは、坪と平米の換算のやり方と、長さ・重さでよく出てくる単位の換算をまとめます。</p>
<h2>坪と平米の計算式</h2>
<div class="card note"><p>平米（㎡）＝ 坪 × 400 ÷ 121（坪 × 約{400 / 121:.4f}）<br>坪 ＝ 平米（㎡）× 121 ÷ 400（平米 × {_num(121 / 400)}）</p></div>
<p>1坪は 400/121 ㎡で、約{unit_ex("面積", 1, "坪", "㎡")}㎡です。逆向きの 121 ÷ 400 は、ちょうど {_num(121 / 400)} です。
平米から坪に直すときは、{_num(121 / 400)} を掛けると端数のずれがありません。</p>
<h2>坪から平米への早見表</h2>
<div class="card note">{_cols(["坪", "平米（㎡）"], [(f"{n}坪", f'{unit_ex("面積", n, "坪", "㎡")}㎡') for n in _UN_TSUBO])}</div>
<h2>平米から坪への早見表</h2>
<div class="card note">{_cols(["平米（㎡）", "坪"], [(f"{n}㎡", f'{unit_ex("面積", n, "㎡", "坪")}坪') for n in _UN_SQM])}</div>
<p>割り切れない数は、上から8桁までの表示です（ツールの表示と同じです）。</p>
<h2>1坪が約3.3㎡になる理由</h2>
<p>1坪は、1辺が1間（けん）の正方形の面積です。1間は6尺で、1尺は 10/33 m と定められた長さです。</p>
<ul><li>1間 ＝ 6 × 10/33 ＝ 20/11 m（約{_UN_KEN}m）</li>
<li>1坪 ＝ 20/11 × 20/11 ＝ 400/121 ㎡（約{unit_ex("面積", 1, "坪", "㎡")}㎡）</li></ul>
<h2>「3.3で割る」計算とのずれ</h2>
<p>平米を3.3で割って坪を出す方法は、暗算には便利ですが、少し大きめの数になります。
100㎡の場合、100 ÷ 3.3 は約{100 / 3.3:.2f}で、{_num(121 / 400)} を掛けた{unit_ex("面積", 100, "㎡", "坪")}坪より約{100 / 3.3 - 100 * 121 / 400:.2f}坪大きくなります。面積が大きいほど、ずれも大きくなります。</p>
<h2>インチ・フィートとセンチの換算</h2>
<div class="card note"><p>1インチ ＝ {unit_ex("長さ", 1, "インチ", "cm")}cm<br>1フィート ＝ {unit_ex("長さ", 1, "フィート", "インチ")}インチ ＝ {unit_ex("長さ", 1, "フィート", "cm")}cm</p></div>
<div class="card note">{_cols(["インチ", "センチ（cm）"], [(f"{n}インチ", f'{unit_ex("長さ", n, "インチ", "cm")}cm') for n in _UN_INCH])}</div>
<p>センチからインチに直すときは、2.54で割ります。10cm は約{unit_ex("長さ", 10, "cm", "インチ")}インチです。</p>
<h2>尺・寸、ポンド・オンス、貫・匁</h2>
<div class="card note">{_cols(["単位", "換算"], [
    ("1尺", f'10/33 m（約{unit_ex("長さ", 1, "尺", "cm")}cm）'), ("1寸", f'1尺の10分の1（約{unit_ex("長さ", 1, "寸", "cm")}cm）'),
    ("1ポンド", f'{_UNITS["重さ"]["ポンド"]}g'), ("1オンス", f'1ポンドの{unit_ex("重さ", 1, "ポンド", "オンス")}分の1（{_UNITS["重さ"]["オンス"]}g）'),
    ("1貫", f'{unit_ex("重さ", 1, "貫", "kg")}kg'), ("1匁", f'{unit_ex("重さ", 1, "匁", "g")}g（1貫の{unit_ex("重さ", 1, "貫", "匁")}分の1）')])}</div>
<h2>ツールで換算する手順</h2>
<ol><li>{tool_link("unit")} を開き、種類を面積・長さ・容量・重さから選びます。</li>
<li>数値を入れ、変換前と変換後の単位を選びます。</li></ol>
<p>結果は上から8桁までで表示されます。1オンスをグラムに直すと、{unit_ex("重さ", 1, "オンス", "g")}g と表示されます。</p>
<h2>気をつけるところ</h2>
<ul><li><b>畳は決まった広さではない</b>: 畳の大きさは地域や建物によって違うので、畳と平米の換算は目安です。
ツールは1畳を{_UNITS["面積"]["畳（中京間・目安）"]}㎡（中京間）として計算していて、1坪は約{unit_ex("面積", 1, "坪", "畳（中京間・目安）")}畳と表示されます。</li>
<li><b>合・升・カップ</b>: ツールは1合を{_UNITS["容量"]["合"]}mL、1升を{unit_ex("容量", 1, "升", "mL")}mL（{unit_ex("容量", 1, "升", "合")}合）、1カップを{_UNITS["容量"]["カップ（日本）"]}mLとして計算します。
合と升は端数を丸めた値です。カップの大きさは国によって違います。</li>
<li><b>画面のインチ</b>: 画面の大きさを表すインチは、ふつう対角線の長さです。幅や高さではありません。幅と高さの比率は {tool_link("aspect")} で計算できます。</li>
<li><b>書類に書く面積</b>: 契約などの書類で使う面積や端数の扱いは、その書類の決まりによります。計算結果は参考値として使い、正式な数字は書類や担当先で確認してください。</li></ul>""",
     ["unit", "aspect"]),
    ("zenkaku-hankaku", "全角と半角の違いとは: 英数字・記号を変換するやり方と、変換されない文字",
     "全角と半角の違い、全角の英数字・記号と半角の対応のしくみ、まとめて変換するやり方、カタカナや長音・波ダッシュなど変換されない文字を、変換例つきで説明します。",
     f"""<p>入力欄に「半角で入力してください」と書かれていたり、同じ言葉なのに検索で見つからなかったりするときは、全角と半角の違いが関係していることがあります。
ここでは、全角と半角の違いと、まとめて変換するやり方をまとめます。</p>
<h2>全角と半角とは</h2>
<p>日本語の文字を並べるとき、漢字やひらがな1文字ぶんの幅を全角、その半分の幅を半角と呼びます。英数字と一部の記号には、全角と半角の両方があります。</p>
<p>全角の「Ａ」と半角の「A」は、見た目は似ていますが、コンピューターの中では別の文字です。
そのため、「ＡＢＣ」と書いた言葉が「ABC」で検索しても見つからないことがあります。数字だけを受け付ける入力欄で、全角の数字がエラーになることもあります。</p>
<h2>全角と半角の対応</h2>
<p>半角の英数字と記号（! から ~ までの{_ZH_N}文字）には、それぞれ対応する全角の文字（！ から ～ まで）があります。
文字に割り当てられた番号は、どの文字も全角のほうが{ord("Ａ") - ord("A"):,}大きく、この差を足し引きすると変換できます。
スペースだけは別で、全角スペースと半角スペースを入れ替えます。</p>
<h2>変換の例: 半角にする</h2>
<div class="card note">{_cols(["変換前", "変換後"], [(e(s), e(to_half(s))) for s in _ZH_HALF])}</div>
<p>漢字やひらがなは、そのまま残ります。</p>
<h2>変換の例: 全角にする</h2>
<div class="card note">{_cols(["変換前", "変換後"], [(e(s), e(to_full(s))) for s in _ZH_FULL])}</div>
<p>半角スペースは全角スペースになります。</p>
<h2>変換されない文字</h2>
<p>ツールが変換するのは、英数字・記号・スペースだけです。次の文字は、「半角にする」を押してもそのまま残ります。</p>
<div class="card note">{_cols(["文字", "説明"], [
    ("カタカナ（カナ・ｶﾅ）", "全角のカタカナも、半角のカタカナも変換しません。"),
    ("長音「ー」", "音をのばす記号です。全角のハイフン「－」とは別の文字です。"),
    ("波ダッシュ「〜」", "全角のチルダ「～」とは別の文字です。"),
    ("句読点・かぎかっこ・中点（。、「」・）", "変換する範囲（！ から ～ まで）に入っていません。"),
    ("全角の円記号「￥」", "変換する範囲に入っていません。")])}</div>
<p>全角のハイフン「－」は半角の「{e(to_half("－"))}」に、全角のチルダ「～」は半角の「{e(to_half("～"))}」になります。
見た目が似た文字が混ざっていると、変換されるものと残るものが出ます。</p>
<h2>ツールで変換する手順</h2>
<ol><li>{tool_link("zenhan")} を開き、変換したい文章を入力するか貼り付けます。</li>
<li>「半角にする」か「全角にする」を押します。</li>
<li>結果の欄に変換後の文章が出ます。「結果をコピー」で写せます。</li></ol>
<h2>気をつけるところ</h2>
<ul><li><b>「全角にする」は、すべての英数字・記号を変える</b>: 文章の中のURLやメールアドレスも全角になり、そのままでは使えなくなります。変換したい部分だけを貼り付けます。</li>
<li><b>どちらにそろえるか</b>: 入力欄や書類に全角・半角の指定があるときは、それに従います。</li>
<li><b>ひらがなとカタカナ</b>: ひらがなとカタカナの入れ替えは {tool_link("kana")} でできます。こちらも、半角のカタカナは変換しません。</li>
<li><b>文字数とバイト数</b>: 全角と半角を入れ替えても、文字数は変わりません。バイト数は変わります。{tool_link("count")} で確かめられます。</li>
<li><b>改行とタブ</b>: そのまま残ります。</li></ul>""",
     ["zenhan", "kana", "count"]),
    ("password-combinations", "パスワードの組み合わせの数の計算方法: 長さと文字の種類で何通りになるか",
     "ランダムに作ったパスワードが何通りあるかを、使う文字の数と長さから求める計算方法と、長さを1文字のばす場合と文字の種類を増やす場合の違いを、計算例つきで説明します。",
     f"""<p>ランダムに作ったパスワードが何通りあるかは、使う文字の数と長さから計算できます。
ここでは、その計算のしかたと、長さや文字の種類を変えたときに数がどう変わるかをまとめます。安全かどうかを判定する記事ではなく、数の計算だけを扱います。</p>
<h2>組み合わせの数の計算式</h2>
<div class="card note"><p>組み合わせの数 ＝ 使う文字の数を、長さの回数だけ掛けた数（文字の数<sup>長さ</sup>）</p></div>
<p>数字（0〜9の10種類）だけの4桁なら、10 × 10 × 10 × 10 ＝ {10 ** 4:,}通りです。0000 から 9999 までの数と同じです。
1文字のばすと、組み合わせの数は「使う文字の数」倍になります。</p>
<h2>ツールが使う文字の数</h2>
<p>{tool_link("password")} は、見間違えやすい文字を除いた次の文字を使います。</p>
<div class="card note">{_cols(["種類", "使う文字", "数"], [
    ("英小文字", f'a〜z から {_PW_CUT["lower"]} を除く', f'{_PW_N["lower"]}種類'), ("英大文字", f'A〜Z から {_PW_CUT["upper"]} を除く', f'{_PW_N["upper"]}種類'),
    ("数字", f'0〜9 から {_PW_CUT["digit"]} を除く', f'{_PW_N["digit"]}種類'), ("記号", e(" ".join(_PW_SETS["symbol"])), f'{_PW_N["symbol"]}種類')])}</div>
<p>初期設定（英小文字・英大文字・数字）では{_PW_3}種類、記号も選ぶと{_PW_4}種類です。</p>
<h2>長さで変わる数</h2>
<p>{_PW_3}種類の文字を使う場合です。数が大きいので、「{_big(_PW_3 ** _PW_LEN)}」のように、上から2桁と桁の大きさで書いています。
10<sup>{len(str(_PW_3 ** _PW_LEN)) - 1}</sup> は、1のあとに0が{len(str(_PW_3 ** _PW_LEN)) - 1}個並ぶ数です。</p>
<div class="card note">{_cols(["長さ", "組み合わせの数", "桁数"], [(f"{n}文字", _big(_PW_3 ** n), f"{len(str(_PW_3 ** n))}桁") for n in _PW_LENS])}</div>
<h2>文字の種類で変わる数</h2>
<p>長さを{_PW_LEN}文字（ツールの初期値）にそろえた場合です。</p>
<div class="card note">{_cols(["使う文字", "文字の数", "組み合わせの数"], [(k, f"{n}種類", _big(n ** _PW_LEN)) for k, n in _PW_KINDS])}</div>
<h2>長さをのばす場合と、種類を増やす場合</h2>
<p>{_PW_LEN}文字のままで記号を足して{_PW_3}種類から{_PW_4}種類にすると、組み合わせの数は約{_tenth(_PW_4 ** _PW_LEN, _PW_3 ** _PW_LEN)}倍になります。
{_PW_3}種類のままで1文字のばして{_PW_LEN + 1}文字にすると、{_PW_3}倍になります。</p>
<p>文字の種類が少なくても、長さがあれば数は大きくなります。英小文字だけ（{_PW_N["lower"]}種類）の20文字は{_big(_PW_A)}で、
4種類すべて（{_PW_4}種類）を使った12文字の{_big(_PW_B)}より大きい数です。</p>
<h2>見間違えやすい文字を除いた影響</h2>
<p>英字と数字をすべて使うと{_PW_ALNUM}種類です。ツールは {"・".join(_PW_CUT.values())} の{_PW_ALNUM - _PW_3}文字を除いているので、{_PW_3}種類になります。
{_PW_LEN}文字の場合、組み合わせの数は{_PW_ALNUM}種類のときの約{_tenth(_PW_ALNUM ** _PW_LEN, _PW_3 ** _PW_LEN)}分の1です。1文字のばすと{_PW_3}倍になるので、この差は1文字ぶんより小さいことになります。</p>
<h2>「各種類を1文字以上」の条件</h2>
<p>ツールは、選んだ種類の文字がそれぞれ1文字以上入るまで作り直します。この条件を満たす並びは、全体より少なくなります。</p>
<div class="card note">{_cols(["設定", "条件を満たす並びの割合"], [(k, f"約{_tenth(pw_valid(s, n) * 100, sum(s) ** n)}%") for k, s, n in _PW_OK])}</div>
<p>ツールが実際に作る並びの数は、上の表の組み合わせの数に、この割合を掛けた数です。条件を満たす並びは、どれも同じ確率で選ばれます。</p>
<h2>ツールで生成する手順</h2>
<ol><li>{tool_link("password")} を開きます。開いた時点で、1つ生成されています。</li>
<li>長さ（4〜64）と、使う文字の種類を選びます。</li>
<li>「生成する」を押すたびに、新しいものに変わります。「コピー」で写せます。</li></ol>
<h2>気をつけるところ</h2>
<ul><li><b>ランダムに選んだ場合の数</b>: ここでの数は、どの文字も同じ確率で選ばれる場合のものです。単語や日付をもとに人が考えた文字列には当てはまりません。</li>
<li><b>数は目安の1つ</b>: 組み合わせの数は、候補の多さを表すだけです。必要な長さや文字の種類は、利用先の案内に従ってください。</li>
<li><b>使える記号</b>: 利用先によって、使える記号が決まっていることがあります。記号が使えないときは、記号のチェックを外します。</li>
<li><b>保存はされない</b>: 生成した結果はブラウザの中だけにあり、外部には送信・保存されません。</li></ul>
<p>この記事は組み合わせの数の計算を説明するもので、セキュリティについての助言ではありません。</p>""",
     ["password"]),
]
GUIDES = CARD_GUIDES + LIFE_GUIDES
GUIDE_TITLE = {s: t for s, t, *_ in GUIDES}
# トレカ向けツールの各ページ下部に出す解説記事（一般向けツールには出さない）
TOOL_GUIDES = {"psa-profit": ["break-even", "grading-cost", "records"], "psa-max-buy": ["break-even", "grading-cost"],
               "grading-fee": ["grading-cost", "records"], "card-roi": ["records", "break-even"],
               "furima-vs-kaitori": ["net-proceeds", "records"]}
# くらし・仕事のツールの各ページ下部に出す解説記事（商品紹介ページへのリンクは付けない）
LIFE_TOOL_GUIDES = {"age": ["age-count", "days-count"], "school": ["resume-years"], "wareki": ["resume-years", "age-count"],
                    "discount": ["discount-vs-points", "percent-basics"], "percent": ["percent-basics", "discount-vs-points"],
                    "days": ["days-count"], "warikan": ["warikan-rounding"], "tax": ["warikan-rounding"],
                    "time-calc": ["time-addition", "wage-convert"], "hourly-wage": ["wage-convert", "time-addition"],
                    "aspect": ["aspect-ratio"], "base-convert": ["base-conversion"],
                    "count": ["text-count", "zenkaku-hankaku"], "unit": ["tsubo-sqm"], "zenhan": ["zenkaku-hankaku", "text-count"],
                    "kana": ["zenkaku-hankaku"], "password": ["password-combinations"]}
SHEET_LI = f'<li><a href="/sheet/"><b>{e(SHEET_NAME)}（商品紹介）</b><span>在庫台帳・注文別集計・月次集計・シミュレーターが入った、Excel / Googleスプレッドシート用のシートです。</span></a></li>'


def guide_items(slugs):
    desc = {s: d for s, _, d, *_ in GUIDES}
    return "".join(f'<li><a href="/guide/{s}/"><b>{e(GUIDE_TITLE[s])}</b><span>{e(desc[s])}</span></a></li>' for s in slugs)


def tool_items(slugs):
    desc = {s: d for s, _, d, *_ in TOOLS}
    return "".join(f'<li><a href="/{s}/"><b>{e(TOOL_TITLE[s])}</b><span>{e(desc[s])}</span></a></li>' for s in slugs)


def card_pillar(slugs):
    """トレカ向けツールの下部と、トップの「トレカ・PSA鑑定」に置く導線。"""
    return f'<ul class="tools">{guide_items(slugs)}{SHEET_LI}</ul>'


SHEET_SHOTS = {  # ファイル名 → 説明（alt とキャプション）。ここに無い PNG は汎用の説明で表示する
    "01-cover.png": "PSA鑑定 収支管理シートの表紙画像。在庫台帳の一部の列を抜粋したもの",
    "02-ledger.png": "在庫台帳シートの画面",
    "03-monthly.png": "月次集計シートの画面",
    "04-simulator.png": "シミュレーターシートの画面",
    "05-howto.png": "使い方の説明画像",
}
SHEET_FAQ = [
    ("Excel で開いたら、数字が出ず空欄に見えます。",
     "画面上部に「保護ビュー」の黄色い帯が出ていたら、「編集を有効にする」を押してください。このファイルには計算済みの値を入れておらず、開いたアプリがその場で計算する作りです。"
     "そのため、販売サイトやスマートフォンのプレビュー表示では、数式のセルが空に見えることがあります。"),
    ("Googleスプレッドシートで使うには、どうすればいいですか。",
     "Googleスプレッドシートで空のファイルを開き、「ファイル」→「インポート」→「アップロード」で xlsx を選び、「新しいスプレッドシートを作成する」で取り込みます。"
     "元の xlsx（購入時の zip）は消さずに取っておいてください。"),
    ("スマートフォンや、ほかの表計算アプリでも使えますか。",
     "パソコンの Microsoft Excel と Googleスプレッドシートを対象にしています。スマートフォンのアプリでの操作は想定していません（表が横に長く、入力しづらいためです）。"
     "Numbers など他の表計算アプリは対象外で、動くかどうかは確認していません。"),
    ("為替や鑑定料を変えると、過去の行の金額も変わりますか。",
     "変わります。設定は1組だけで、在庫台帳のすべての行が同じ設定を見て鑑定費用を計算するためです。過去ぶんを固定したいときは、その行の「鑑定費用」のセルに実際にかかった金額を直接入力します。"
     "注文ごと・サービスレベルごとに料金を持ち分ける機能はありません。"),
    ("PSA 以外の鑑定会社でも使えますか。",
     "費用の項目名をご自身で読み替えれば、費用と利益の計算には使えます。ただし、グレードの選択肢は「未鑑定 / PSA10 / PSA9 / PSA8以下」の4つで固定で、通貨は円とドルの1組だけです。"
     "他社の料金体系や手続きに合うかどうかは確認していません。"),
    ("シミュレーターの結果どおりに利益が出ますか。相場は自動で入りますか。",
     "いいえ。シミュレーターは、ご自身が入れた売値と確率から平均（期待値）を計算するだけで、将来の相場や鑑定結果を予測するものではありません。利益が出ることを保証するものでもありません。"
     "相場や PSA の注文状況を自動で取得する機能はなく、すべて手入力です。"),
    ("無料ツール「PSA鑑定 仕入れ上限 逆算」と、仕入れ上限の金額が違うのはなぜですか。",
     "目標利益率の定義が2通りあるためです。シミュレーターは、仕入れ上限を「売却額に対する利益率」（利益 ÷ 売却額。在庫台帳・月次集計と同じ定義）と"
     "「仕入れ値に対する利益率」（利益 ÷ 仕入れ値。無料ツールと同じ定義）の2行で表示します。無料ツールの金額と比べるときは「仕入れ値に対する利益率」の行を見てください。"
     "「判定」は「売却額に対する利益率」の行で判定します。販売手数料率が0でないときや、前提の数字が違うときは、この行でもツールと合いません。"),
    ("税金や関税の計算は、これで合っていますか。確定申告に使えますか。",
     "このシートは収支の記録と試算のための道具で、税額を計算するものではありません。設定の税率・関税の初期値は一例で、実際の税額や制度を示すものではありません。"
     "税務と、関税・輸入時の税の扱いは、必ずご自身で税理士・税務署・税関などに確認してください。"),
    ("使い方の質問や、不具合の問い合わせはできますか。",
     "個別のサポート（使い方の質問への回答、カスタマイズ、不具合の個別対応）は行っていません。同梱の「よくある質問」とファイル内の「使い方」シートで解決できる範囲でお使いください。"
     "バージョンアップ版の提供もお約束していません。"),
]


def png_size(path):
    """PNG の幅と高さ（img の width/height に入れて、読み込み中のガタつきを防ぐ）。"""
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def export_shot(png, out_dir):
    """商品画像1枚を out_dir に出力し、(ファイル名, 幅, 高さ) を返す。元の PNG は読むだけで変更しない。

    Pillow があれば幅 SHEET_IMAGE_WIDTH px に縮小した WebP にする（幅がそれ以下の画像は拡大しない）。
    Pillow が無い環境では縮小せずに PNG のままコピーする。
    形式は 1200px 幅で比べて決めた: WebP 品質90 が合計約0.39MB、256色PNG 約0.48MB（赤字の色が変わる）、
    フルカラーPNG 約1.3MB、JPEG 品質90 約0.73MB。
    """
    try:
        from PIL import Image
    except ImportError:
        print(f"警告: Pillow が無いため {png.name} を縮小せずにコピーしました（pip install pillow で縮小されます）")
        shutil.copy(png, out_dir / png.name)
        return (png.name, *png_size(png))
    with Image.open(png) as im:
        im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
        if im.width > SHEET_IMAGE_WIDTH:
            im = im.resize((SHEET_IMAGE_WIDTH, max(1, round(im.height * SHEET_IMAGE_WIDTH / im.width))), Image.LANCZOS)
        name = png.stem + ".webp"
        im.save(out_dir / name, "WEBP", quality=SHEET_IMAGE_QUALITY, method=6)
        return (name, im.width, im.height)


def sheet_body(shots):
    """shots: public/sheet/ に出力した画像の [(ファイル名, 幅, 高さ)]。空なら画像なしで組む。"""
    def fig(name, w, h, lazy=True):
        alt = SHEET_SHOTS.get(Path(name).stem + ".png", f"{SHEET_NAME}の画面")
        lz = ' loading="lazy"' if lazy else ""
        return (f'<figure><img src="/sheet/{e(name)}" alt="{e(alt)}" width="{w}" height="{h}"{lz}>'
                f'<figcaption>{e(alt)}。画像内のカード名・金額はすべて架空のサンプルです。</figcaption></figure>')
    cover = fig(*shots[0], lazy=False) if shots else ""
    rest = "".join(fig(*s) for s in shots[1:])
    price = f'<p class="price">価格: {e(PRODUCT_PRICE)}</p>' if PRODUCT_PRICE else ""
    if PRODUCT_URL:
        buy = (f'<div class="card note">{price}<a class="btn" href="{e(PRODUCT_URL)}" rel="noopener">販売ページで購入する（外部サイト）</a>'
               '<p class="lead">購入・決済・ダウンロードは外部の販売サイトで行います。当サイトでは販売・決済をしていません。</p></div>')
    else:
        buy = (f'<div class="card note">{price}<p><b>販売準備中</b></p>'
               '<p class="lead">まだ販売を始めていません。販売を始めたら、ここに販売ページへのリンクを掲載します。</p></div>')
    if PRODUCT_VERIFIED:
        verified = f"<li>動作確認した環境: {e(PRODUCT_VERIFIED)}</li>"
    else:
        verified = ("<li><b>Microsoft Excel と Googleスプレッドシートの実機での動作確認は、まだ行っていません。</b>"
                    "現時点で確認しているのは、数式の静的な点検と、LibreOffice Calc で再計算した値が手計算と一致することだけです。"
                    "Excel・Googleスプレッドシートで開いたあとの見た目（列幅・色・フォント）、プルダウン、入力規則、シート保護がそのまま残るかは確かめていません。</li>")
    faq = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in SHEET_FAQ)
    return f"""<h1>{e(SHEET_NAME)}</h1>
<p class="lead">トレカをPSA鑑定に出して売る個人向けの、Excel / Googleスプレッドシート用の収支管理シートです。
1枚ごとの仕入値・鑑定費用・売却額を台帳に入れると、原価と利益、注文別・月別の集計が自動で出ます。</p>
{cover}{buy}
<h2>何ができるか</h2>
<ul><li><b>在庫台帳</b>: カード1枚を1行で記録します。状態（在庫・鑑定中・返却済・売却済）とグレードはプルダウンで選びます。500行ぶん用意しています。</li>
<li><b>鑑定費用の自動計算</b>: 為替・鑑定料・往復送料・関税・税率・諸経費を設定すると、1枚あたりの鑑定費用を計算し、原価合計・販売手数料・利益・利益率まで出します。</li>
<li><b>注文別集計</b>: PSA注文番号ごとに、枚数・仕入合計・鑑定費用合計・売却合計・利益・未売却ぶんの原価を集計します（30注文まで）。</li>
<li><b>月次集計とグレード別割合</b>: 指定した年の売却月ごとの売上・原価・利益・枚数と、グレード別の枚数・割合（自分のPSA10率）を出します。</li>
<li><b>仕入れ前シミュレーター</b>: 仕入れ値と、PSA10 / PSA9 / それ以下の売値・確率を入れると、期待利益・損益分岐の仕入れ値・目標利益率からの仕入れ上限を表示します。
仕入れ上限は、目標利益率の2つの定義（売却額に対する利益率 / 仕入れ値に対する利益率）それぞれで出ます。</li></ul>
<p>黄色いセルが入力欄、灰色のセルは数式です。相場の取得やPSAの注文状況の取得などの自動連携はなく、すべて手入力です。</p>
{rest}
<h2>無料ツールとの違い</h2>
<p>1枚あたりの鑑定費用の式は、当サイトの {tool_link("psa-profit")} と同じです（シートは、1枚あたりの費用を1円単位に四捨五入してから計算します）。</p>
<p>利益率の定義は2通りあります。シートの在庫台帳・月次集計は「利益 ÷ 売却額」、当サイトの {tool_link("psa-max-buy")} は「利益 ÷ 仕入れ値」です。
シートのシミュレーターは、仕入れ上限をこの定義ごとに1行ずつ、2行で表示します。</p>
<ul><li><b>仕入れ上限（売却額に対する利益率）</b>: 利益 ÷ 売却額 が目標以上になる上限です。在庫台帳・月次集計と同じ定義で、シミュレーターの「判定」はこの行で判定します。</li>
<li><b>仕入れ上限（仕入れ値に対する利益率）</b>: 利益 ÷ 仕入れ値 が目標以上になる上限です。当サイトのツールと同じ定義なので、ツールの金額と比べるときはこの行を見ます。</li></ul>
<p>一例として、期待売値{yen(_EXPECTED)}・費用{yen(_C["total"])}・目標{DEF["target"]}%・販売手数料率0%のとき、ツールは{yen(_MAX_BUY)}、
シートは「仕入れ値に対する利益率」の行が{yen(_SHEET_MAX_ON_BUY)}、「売却額に対する利益率」の行が{yen(_SHEET_MAX_BUY)}です。
同じ目標でも、売却額の{DEF["target"]}%を残すほうが条件が厳しいので、「売却額に対する利益率」の行のほうが低く出ます。</p>
<p>「仕入れ値に対する利益率」の行でも、シートの販売手数料率が0でないとき（ツールには販売手数料の欄がありません）、為替・鑑定料などの前提が違うとき、
費用の四捨五入で100円の境目にちょうど当たったときは、ツールと一致しません。</p>
<h2>同梱物</h2>
<p>zip ファイル1つに、次の3ファイルが入っています。</p>
<ul><li><code>psa-shushi-kanri.xlsx</code>: シート本体（使い方 / 設定 / 在庫台帳 / 注文別集計 / 月次集計 / シミュレーター の6枚）</li>
<li><code>よくある質問_FAQ.txt</code>: よくある質問</li>
<li><code>はじめにお読みください.txt</code>: 開き方と最初の手順</li></ul>
<p>使い方の説明はファイル内の「使い方」シートに入っています。別冊のマニュアルはありません。在庫台帳には架空のサンプルデータが5行入っています（消してからお使いください）。</p>
<h2>対応環境</h2>
<ul><li>Microsoft Excel（.xlsx を開けるバージョン）</li>
<li>Googleスプレッドシート（「ファイル」→「インポート」で取り込み）</li>
<li>マクロ（VBA）・アドイン・外部データ接続は使っていません。使っている関数は IF / AND / OR / SUM / SUMIFS / COUNTIFS / COUNT / COUNTA / ROUND / ROUNDDOWN / MAX / DATE のみです。</li>
{verified}
<li>スマートフォンのアプリでの操作は想定していません（入力はパソコンを前提にしています）。</li></ul>
<h2>購入前に確認してほしいこと</h2>
<ul><li><b>サポートはありません。</b>使い方の質問への回答、カスタマイズ、不具合の個別対応は行っていません。バージョンアップ版の提供もお約束していません。</li>
<li><b>返金・キャンセルは、販売サイトの規定に従います。</b>当サイトでは受け付けていません。</li>
<li><b>税務と関税は各自でご確認ください。</b>このシートは収支の記録と試算のための道具で、税額を計算するものではありません。
確定申告・所得区分・消費税などの税務と、関税・輸入時の税の扱いは、税理士・税務署・税関などにご確認ください。</li>
<li><b>非公式のツールです。</b>PSA（Professional Sports Authenticator）社とは関係がありません。カード名・価格などのサンプルデータはすべて架空です。</li>
<li>鑑定料・送料・為替・関税・税率の初期値は一例です。必ずご自身の実際の金額に書き換えてください。</li>
<li>利益が出ることや、計算結果が実際の費用・税額と一致することを保証するものではありません。</li>
<li>設定を変えると、過去の行も含めて鑑定費用が計算し直されます（過去ぶんを固定する方法は「使い方」シートに記載）。</li>
<li>購入者ご本人の利用に限ります。ファイルの再配布・転売はご遠慮ください。</li></ul>
{buy}
<h2>よくある質問（抜粋）</h2>
<p class="lead">同梱の「よくある質問」からの抜粋です。</p>
{faq}
<h2>まずは無料ツールで計算する</h2>
<ul class="tools">{tool_items([s for s, *_ in CARD_TOOLS])}</ul>
<h2>計算の考え方の解説</h2>
<ul class="tools">{guide_items([s for s, *_ in CARD_GUIDES])}</ul>"""


GUIDE_INDEX_TITLE = "解説記事の一覧"
GUIDE_CRUMB = ("解説記事", "guide/")
PAGES = []   # 生成したページの (パス, title, description)。重複の点検に使う


def json_ld(*objs):
    """構造化データ。</script> で途切れないよう < は < にして出す。"""
    return "".join('<script type="application/ld+json">'
                   + json.dumps({"@context": "https://schema.org", **o}, ensure_ascii=False).replace("<", "\\u003c")
                   + "</script>" for o in objs)


def crumbs_html(crumbs):
    """パンくず。crumbs は [(名前, パス)] で、トップは含めない。最後の1件がいまのページ。"""
    items = '<li><a href="/">トップ</a></li>' + "".join(
        f'<li aria-current="page">{e(n)}</li>' if i == len(crumbs) - 1 else f'<li><a href="/{p}">{e(n)}</a></li>'
        for i, (n, p) in enumerate(crumbs))
    return f'<nav aria-label="パンくずリスト"><ol class="crumbs">{items}</ol></nav>'


def crumbs_ld(crumbs):
    names = [("トップ", "")] + list(crumbs)
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": f"{BASE}/{p}"} for i, (n, p) in enumerate(names, 1)]}


_ROOT_REF = re.compile(r'\b(href|src)="/(?!/)')


def with_base_path(html_text):
    """href="/..." と src="/..." の前にベースパスを付ける（//example.com のような外部の参照は対象外）。ベースパスが空なら何も変えない。

    リンクを書く場所ごとに付けると付け忘れが 404 になるので、全ページが通る page() の出口で1回だけ行う。
    JavaScript（app.js → ./lib.js）は相対 import で、パスを組み立てる箇所も無いので、ベースパスを渡す必要はない。
    """
    return _ROOT_REF.sub(rf'\1="{BASE_PATH}/', html_text) if BASE_PATH else html_text


SITE_LD = {"@type": "WebSite", "name": SITE["name"], "url": f"{BASE}/"}


def page(path, title, desc, body, tool="", crumbs=(), ld=(), og_type="website", index=True):
    """共通テンプレート。index=False は検索に載せないページ（404）で、canonical・og:url・構造化データを出さない。"""
    full = f"{title}｜{SITE['name']}" if path else f"{SITE['name']}｜{title}"
    PAGES.append((path, full, desc))
    url = f"{BASE}/{path}"
    if index:
        robots = f'<link rel="canonical" href="{e(url)}">\n<meta property="og:url" content="{e(url)}">'
        ld = json_ld(*ld, *([crumbs_ld(crumbs)] if crumbs else []))
    else:
        robots, ld = '<meta name="robots" content="noindex">', ""
    image = f'\n<meta property="og:image" content="{e(OG_IMAGE_URL)}">' if OG_IMAGE_URL else ""
    return with_base_path(f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(full)}</title>
<meta name="description" content="{e(desc)}">
{robots}
<meta property="og:title" content="{e(title if path else full)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{e(SITE['name'])}">
<meta property="og:locale" content="ja_JP">{image}
<meta name="twitter:card" content="{'summary_large_image' if OG_IMAGE_URL else 'summary'}">
{GSV_HEAD}<meta name="theme-color" content="{THEME_LIGHT}" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="{THEME_DARK}" media="(prefers-color-scheme: dark)">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/style.css">{AD_HEAD}{ld}
</head><body data-tool="{tool}">
<header><a href="/">{e(SITE['name'])}</a></header>
<main>{crumbs_html(crumbs) if crumbs else ""}{body}</main>
<footer><a href="/">ツール一覧</a> ・ <a href="/born/">生まれ年の早見表</a> ・ <a href="/era/">和暦の年の早見</a> ・ <a href="/guide/">解説記事</a> ・ <a href="/privacy/">プライバシーポリシー・運営者情報</a><br>
計算結果は参考値です。重要な判断の前には公式の情報でご確認ください。</footer>
<script type="module" src="/app.js"></script>
</body></html>
""")


# ---- 早見ページ（/born/<西暦>/ と /era/<元号>/<年>/）-------------------------------
# 載せるのは計算で出せる値だけ（年齢・干支・和暦と西暦の対応・入学卒業年・定義を書ける節目）。その年の出来事などは載せない。
# 値は Python で計算し直さず、src/hayami.mjs（中身は src/lib.js の関数）を node で1回呼んで受け取る。
# 和暦の年のパスを /wareki/<元号>/<年>/ にしなかったのは、/wareki/ が変換ツールで、一覧ページを置く場所が重なるため。

BORN_INDEX = ("生まれ年の早見表", "born/")
ERA_INDEX = ("和暦の年の早見", "era/")
HAYAMI_TOOLS = ("age", "school", "wareki")   # 早見ページからリンクし、下部に早見ページへのリンクを出すツール
HAYAMI_LI = ('<li><a href="/born/"><b>生まれ年の早見表</b><span>生まれ年ごとの年齢早見表・干支・履歴書用の入学卒業年・節目の年。</span></a></li>'
             '<li><a href="/era/"><b>和暦の年の早見</b><span>「昭和50年は西暦何年」を、明治6年から今年まで1年ずつ。</span></a></li>')


def hayami_data():
    """早見ページの値（今日の日付で計算）。node が無ければ、理由を出して止める。"""
    t = date.today()
    try:
        r = subprocess.run(["node", str(ROOT / "src" / "hayami.mjs"), str(t.year), str(t.month), str(t.day)],
                           capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError:
        raise SystemExit("node が見つかりません。早見ページの値は src/lib.js で計算するため、ビルドには Node.js が必要です。")
    if r.returncode:
        raise SystemExit(f"src/hayami.mjs が失敗しました:\n{r.stderr}")
    return json.loads(r.stdout)


def _hy(key, now):
    """日付で変わる値。ビルド時点の値を書いておき、app.js の hayami が開いた日の値で上書きする。"""
    return f'<span data-hy="{key}">{e(now[key])}</span>'


def _grid(head, rows):
    return ('<table class="grid"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join(f"<tr><th>{r[0]}</th>" + "".join(f"<td>{c}</td>" for c in r[1:]) + "</tr>" for r in rows) + "</table>")


def _yw(y, w):
    """表のセル用: 西暦の下に和暦を小さく出す。"""
    return f"{y}年<small>{e(w)}</small>"


def _asof(now):
    return (f'<p class="lead">年齢などは{_hy("asof", now)}の値です。JavaScript が有効なら、ページを開いた日の値に更新して表示します。</p>')


def _future_note(d, last_year):
    """表に今年より先の年があるときの注記（将来の元号は分からないため）。"""
    ty = d["today"][0]
    if last_year <= ty:
        return ""
    return f'<p class="lead">{ty + 1}年より先の和暦は、元号が{e(d["era"][-1]["era"])}のまま続いた場合の年数です。</p>'


def _hayami_tools():
    desc = {s: (t, x) for s, t, x, *_ in LIFE_TOOLS}
    return ('<ul class="tools">' + "".join(f'<li><a href="/{s}/"><b>{e(desc[s][0])}</b><span>{e(desc[s][1])}</span></a></li>' for s in HAYAMI_TOOLS)
            + HAYAMI_LI + "</ul>")


def born_name(b):
    return f'{b["year"]}年（{b["warekiLabel"]}）'


def born_page(d, b):
    """生まれ年ページ1枚の (title, description, body)。"""
    ty, y, now = d["today"][0], b["year"], b["now"]
    name, eto = born_name(b), f'{b["eto"]}年（{b["etoKana"]}どし）'
    n, el = b["school"]["normal"], b["school"]["early"]
    age_now = (f"{ty}年は生まれた年で、誕生日から0歳です。" if y == ty
               else f"{ty}年に{now['after']}になります（誕生日の前は{now['before']}）。")
    ms = b["milestones"]
    if b["schoolOk"]:
        title = f"{name}生まれの早見表（年齢・干支・入学卒業年）"
        desc = (f"{name}生まれは{eto}。{age_now}"
                f"小学校入学は{n[0]['enter']}年4月（早生まれは{el[0]['enter']}年4月）、4年制大学の卒業は{n[3]['grad']}年3月（早生まれは{el[3]['grad']}年3月）。100歳までの年齢早見表つき。")
    else:
        title = f"{name}生まれの早見表（年齢・干支・節目の年）"
        desc = (f"{name}生まれは{eto}。{age_now}"
                f"{ms[0]['name']}は{ms[0]['yearMan']}年、{ms[4]['name']}は数え年で{ms[4]['yearKazoe']}年。100歳までの年齢早見表と、節目の年の一覧つき。")
    split = "".join(f'<tr><th>{w["fromLabel"]}〜{w["toLabel"]}生まれ</th><td>{e(w["label"])}生まれ</td></tr>' for w in b["wareki"]) if len(b["wareki"]) > 1 else ""
    split_lead = (f'{y}年は年の途中で改元があったため、生まれた日によって{"と".join(e(w["label"]) for w in b["wareki"])}に分かれます。' if split else "")
    head = (f'<div class="card" id="hayami" data-kind="born" data-year="{y}" data-built="{ty * 100 + d["today"][1]}"><table>'
            f'<tr><th>生まれ年</th><td>{e(name)}</td></tr>{split}<tr><th>干支</th><td>{e(eto)}</td></tr>'
            f'<tr><th>{_hy("year", now)}の年齢（誕生日の前）</th><td>{_hy("before", now)}</td></tr>'
            f'<tr><th>{_hy("year", now)}の年齢（誕生日の後）</th><td>{_hy("after", now)}</td></tr>'
            f'<tr><th>{_hy("year", now)}の数え年</th><td>{_hy("kazoe", now)}</td></tr></table>{_asof(now)}</div>')
    age_rows = lambda rows: _grid(["年齢", "西暦", "和暦"], [(f'{a["age"]}歳', f'{a["year"]}年', e(a["wareki"])) for a in rows])
    ages = (f'<h2>年齢早見表（{y}年生まれ）</h2>'
            f'<p class="lead">その年の誕生日を迎えた後の満年齢です。誕生日の前は1歳少なく、数え年は1歳多くなります。まず10年ごと、その下に1歳ごとの表があります。</p>'
            f'{age_rows(b["ages"][::10])}'
            f'<details><summary>1歳ごとの表（0〜100歳）を開く</summary>{age_rows(b["ages"])}</details>{_future_note(d, y + 100)}')
    sch = lambda rows: _grid(["", "入学（4月）", "卒業（3月）"], [(s["name"], _yw(s["enter"], s["enterWareki"]), _yw(s["grad"], s["gradWareki"])) for s in rows])
    school = (f'<h2>履歴書用の入学・卒業年（{y}年生まれ）</h2>'
              f'<p class="lead">4月2日から翌年4月1日生まれが同じ学年になるため、{y}年生まれは生まれた日で学年が分かれます。</p>'
              f'<div class="cols"><div><h3>{y}年4月2日〜12月31日生まれ</h3>{sch(n)}</div>'
              f'<div><h3>{y}年1月1日〜4月1日生まれ（早生まれ）</h3>{sch(el)}</div></div>'
              f'<p>浪人・留年・休学がない場合の年です。大学は4年制で計算しています。和暦は、入学は4月、卒業は3月の時点の元号です。'
              f'生年月日を入れて確かめるには <a href="/school/">入学・卒業年 早見</a> を使えます。</p>{_future_note(d, n[3]["grad"])}')
    if not b["schoolOk"]:   # いまの学校制度になる前に小学校へ入学する年代
        school = (f'<h2>入学・卒業年について</h2><p>{y}年生まれの人は、いまの学校制度（小学校6年・中学校3年・高校3年・大学4年）になる前に小学校へ入学する年代です。'
                  'いまの制度の年数で数えた入学・卒業年は当時の学校の区切りと合わないため、この年の表は載せていません。</p>')
    defs = "".join(
        (f'<li><b>{m["name"]}（{m["kana"]}）</b>: 満{m["man"]}歳になる年（生まれ年＋{m["man"]}年）。数え年では{m["kazoe"]}歳で、どちらで数えても同じ年です。</li>'
         if m["yearKazoe"] == m["yearMan"] else
         f'<li><b>{m["name"]}（{m["kana"]}）</b>: 数え年{m["kazoe"]}歳になる年（生まれ年＋{m["kazoe"] - 1}年）。満年齢で数える場合は、満{m["man"]}歳になる年（生まれ年＋{m["man"]}年）。</li>')
        for m in ms)
    miles = (f'<h2>節目の年（{y}年生まれ）</h2>'
             + _grid(["", "数え年で数える場合", "満年齢で数える場合"],
                     [(m["name"], _yw(m["yearKazoe"], f'数え年{m["kazoe"]}歳・{m["warekiKazoe"]}'), _yw(m["yearMan"], f'満{m["man"]}歳・{m["warekiMan"]}')) for m in ms])
             + f'<p class="lead">載せているのは、年の決め方を下のとおり書けるものだけです。数え年は、生まれた年を1歳とし、元日ごとに1歳加える数え方です。</p><ul>{defs}'
             f'<li><b>年男・年女</b>: 生まれ年と同じ十二支（{b["eto"]}）の年。12年ごとで、{"・".join(f"{x}年" for x in b["etoYears"])}。</li></ul>'
             f'<p>厄年は、数え方が神社や地域によって違い、1つの決まりとして書けないため載せていません。</p>{_future_note(d, ms[-1]["yearMan"])}')
    by = {x["year"]: x for x in d["born"]}
    prev = f'<a href="/born/{y - 1}/">← {e(born_name(by[y - 1]))}生まれ</a>' if y - 1 in by else "<span></span>"
    nxt = f'<a href="/born/{y + 1}/">{e(born_name(by[y + 1]))}生まれ →</a>' if y + 1 in by else "<span></span>"
    eras = "、".join(f'<a href="/era/{x["slug"]}/{x["n"]}/">{e(x["label"])}は西暦何年</a>' for x in d["era"] if x["year"] == y)
    nav = (f'<h2>前後の年</h2><p class="nav">{prev}{nxt}</p>'
           f'<p>和暦の年のページ: {eras} ／ <a href="/born/">生まれ年の一覧</a></p>')
    body = (f'<h1>{e(name)}生まれの早見表</h1>'
            f'<p class="lead">{y}年に生まれた人の、年齢・干支・{"履歴書に書く入学と卒業の年・" if b["schoolOk"] else ""}節目の年を、計算でまとめた早見表です。{split_lead}</p>'
            f'{head}{AD_SLOT}{ages}{school}{miles}{nav}<h2>関連するツールと早見表</h2>{_hayami_tools()}')
    return title, desc, body


def era_page(d, x, i):
    """和暦の年ページ1枚の (title, description, body)。i は d["era"] の中の位置。"""
    ty, y, now, label, other = d["today"][0], x["year"], x["now"], x["label"], x["other"]
    first = x["n"] == 1
    full = f'{label}（{x["era"]}1年）' if first else label           # 元年は「1年」でも読めるようにする
    eto = f'{x["eto"]}年（{x["etoKana"]}どし）'
    has_born = y >= d["bornMin"]                                      # 年齢を出すのは、生まれ年ページのある年だけ
    current = x["era"] == d["era"][-1]["era"]
    if other:
        span = f'{y}年{x["from"]}〜{x["to"]}'
        other_txt = (f'{other["toLabel"]}までは{other["label"]}' if x["n"] == 1 else f'{other["fromLabel"]}から{other["label"]}')
        h1 = f'{full}は西暦{y}年（{x["from"] + "から" if x["n"] == 1 else x["to"] + "まで"}）'
        period = f'{span}（{other_txt}）'
        what = f'{full}は西暦{y}年の{x["from"]}〜{x["to"]}です（{other_txt}）。'
    else:
        h1, period = f"{full}は西暦{y}年", f"{y}年1月1日〜12月31日"
        what = f"{full}は西暦{y}年です。"
    title = f"{h1}｜干支・年齢の早見"
    ago = f"{ty}年の今年にあたります。" if y == ty else f"{ty}年からみて{now['ago']}です。"
    age_desc = ("" if not has_born else f"{label}生まれの人は、{ty}年は誕生日から0歳です。" if y == ty
                else f"{label}生まれの人は、{ty}年に{now['after']}になります（誕生日の前は{now['before']}）。")
    desc = f"{what}干支は{eto}。{ago}{age_desc}"
    rows = (f'<tr><th>和暦</th><td>{e(full)}</td></tr><tr><th>西暦</th><td>{y}年</td></tr><tr><th>期間</th><td>{e(period)}</td></tr>'
            f'<tr><th>干支</th><td>{e(eto)}</td></tr>'
            f'<tr><th>{_hy("year", now)}からみて</th><td>{_hy("ago", now)}</td></tr>')
    if not current:
        rows += f'<tr><th>{e(x["era"])}が続いていた場合の{_hy("year", now)}</th><td>{_hy("ifCont", now)}</td></tr>'
    if has_born:
        rows += (f'<tr><th>{e(label)}生まれの年齢（{_hy("year", now)}・誕生日の前）</th><td>{_hy("before", now)}</td></tr>'
                 f'<tr><th>{e(label)}生まれの年齢（{_hy("year", now)}・誕生日の後）</th><td>{_hy("after", now)}</td></tr>')
    head = (f'<div class="card" id="hayami" data-kind="era" data-era="{e(x["era"])}" data-n="{x["n"]}" data-built="{ty * 100 + d["today"][1]}">'
            f'<table>{rows}</table>{_asof(now)}</div>')
    lead = what + (f'「{label}」と「{x["era"]}1年」は同じ年です。' if first else "")
    if x["era"] == "明治" and x["n"] == 6:
        lead += "このサイトの和暦は、太陽暦が採用された明治6年（1873年）以降を対象にしています。"
    steps = (f'<h2>{e(label)}から10年ごとの年</h2>'
             + _grid(["", "西暦", "和暦"], [(f'{s["after"]}年後', f'{s["year"]}年', e(s["wareki"])) for s in x["steps"]])
             + _future_note(d, x["steps"][-1]["year"]))
    born = ""
    if has_born:
        b = next(b for b in d["born"] if b["year"] == y)
        born = (f'<h2>{y}年生まれの早見表</h2><ul class="tools"><li><a href="/born/{y}/"><b>{e(born_name(b))}生まれの早見表</b>'
                f'<span>100歳までの年齢早見表、履歴書用の入学・卒業年、節目の年。</span></a></li></ul>')
    link = lambda z, arrow_left: (f'<a href="/era/{z["slug"]}/{z["n"]}/">' + ("← " if arrow_left else "")
                                  + f'{e(z["label"])}（{z["year"]}年）' + ("" if arrow_left else " →") + "</a>")
    prev = link(d["era"][i - 1], True) if i > 0 else "<span></span>"
    nxt = link(d["era"][i + 1], False) if i + 1 < len(d["era"]) else "<span></span>"
    nav = (f'<h2>前後の年</h2><p class="nav">{prev}{nxt}</p>'
           f'<p><a href="/era/#{x["slug"]}">{e(x["era"])}の年の一覧</a></p>')
    body = (f'<h1>{e(h1)}</h1><p class="lead">{e(lead)}</p>{head}{AD_SLOT}{steps}{born}{nav}'
            f'<h2>関連するツールと早見表</h2>{_hayami_tools()}')
    return title, desc, body


def write_page(path, html_text):
    out = OUT / path
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html_text, encoding="utf-8")


def build_hayami():
    """早見ページを全部書き出し、sitemap に入れるパスの一覧を返す。"""
    d = hayami_data()
    ty = d["today"][0]
    paths = ["born/", "era/"]
    for b in d["born"]:
        title, desc, body = born_page(d, b)
        path = f'born/{b["year"]}/'
        write_page(path, page(path, title, desc, body, "hayami", crumbs=[BORN_INDEX, (f'{b["year"]}年生まれ', path)]))
        paths.append(path)
    for i, x in enumerate(d["era"]):
        title, desc, body = era_page(d, x, i)
        path = f'era/{x["slug"]}/{x["n"]}/'
        write_page(path, page(path, title, desc, body, "hayami", crumbs=[ERA_INDEX, (x["label"], path)]))
        paths.append(path)

    first, last = d["born"][0], d["born"][-1]
    decades = {}
    for b in d["born"]:
        decades.setdefault(b["year"] // 10 * 10, []).append(b)
    born_desc = (f'{first["year"]}年（{first["warekiLabel"]}）から{last["year"]}年（{last["warekiLabel"]}）までの生まれ年ごとに、'
                 "年齢早見表・干支・履歴書用の入学卒業年・節目の年をまとめた早見表の一覧です。")
    born_list = "".join(
        f'<h2 id="y{dec}">{dec}年代生まれ</h2><ul class="years">'
        + "".join(f'<li><a href="/born/{b["year"]}/">{e(born_name(b))}</a></li>' for b in bs) + "</ul>" for dec, bs in decades.items())
    write_page("born/", page("born/", f'生まれ年の早見表の一覧（{first["year"]}年〜{last["year"]}年）', born_desc,
                             f'<h1>生まれ年の早見表</h1><p class="lead">{e(born_desc)}生まれ年を選んでください。</p>{born_list}'
                             f'<h2>関連するツールと早見表</h2>{_hayami_tools()}', crumbs=[BORN_INDEX]))
    eras = {}
    for x in d["era"]:
        eras.setdefault(x["era"], []).append(x)
    e0, e1 = d["era"][0], d["era"][-1]
    era_desc = (f'{e0["label"]}（{e0["year"]}年）から{e1["label"]}（{e1["year"]}年）まで、和暦の年ごとに西暦との対応・干支・'
                "その年に生まれた人の年齢をまとめた早見ページの一覧です。")
    era_list = "".join(
        f'<h2 id="{xs[0]["slug"]}">{e(name)}（{xs[0]["year"]}年〜{xs[-1]["year"]}年）</h2><ul class="years">'
        + "".join(f'<li><a href="/era/{x["slug"]}/{x["n"]}/">{e(x["label"])}（{x["year"]}年）</a></li>' for x in xs) + "</ul>"
        for name, xs in reversed(eras.items()))
    write_page("era/", page("era/", f'和暦の年の早見の一覧（{e0["label"]}〜{e1["label"]}）', era_desc,
                            f'<h1>和暦の年の早見</h1><p class="lead">{e(era_desc)}'
                            f'明治は太陽暦が採用された明治6年（1873年）以降が対象です。西暦や和暦を入力して変換するには <a href="/wareki/">和暦・西暦 変換</a> を使えます。</p>'
                            f'{era_list}<h2>関連するツールと早見表</h2>{_hayami_tools()}', crumbs=[ERA_INDEX]))
    return paths, len(d["born"]), len(d["era"]), ty


# ---- PSA10 買取価格の比較（/kaitori-price/ と /kaitori-price/<番号-カード名>/）---------------
# 各店が公開している買取価格の引用。データは kaitori.py が書き出した kaitori-data/prices.json、載せるカードの条件は kaitori.select。
# site.json の kaitori_price.publish が true で、データがあり、古すぎないときだけ生成する（それ以外は何も出さず、既存ページも変えない）。
# 書かないと決めていること: 店のロゴ・画像・カード画像、買取の勧誘、特定の店を勧める文、「必ず」「最高値」などの断定。
KP_TITLE = "PSA10 買取価格の比較"
KP_CRUMB = (KP_TITLE, "kaitori-price/")
KP_LI = (f'<li><a href="/kaitori-price/"><b>{KP_TITLE}（ポケモンカード）</b>'
         '<span>各店が公開している PSA10 の買取価格を、カードごとに引用して並べた表です。</span></a></li>')


def _dt(t):
    """取得日時の表示（日本時間）。"""
    t = t.astimezone(kaitori.JST)
    return f"{t.year}年{t.month}月{t.day}日 {t.hour}:{t.minute:02d}"


def _kp_notice(kp):
    """各ページの上部に出す注意書き。取得から時間がたったら「古い可能性」を出す（ビルド時に判定し、開いたときにも app.js が判定し直す）。"""
    at = kp["fetched_at"]
    return (f'<div class="card note"><p>取得日時: <b>{_dt(at)}</b>（日本時間）</p>'
            f'<p class="err" data-stale-after="{e(at.isoformat())}" data-stale-hours="{kaitori.STALE_HOURS}"{"" if kp["stale"] else " hidden"}>'
            f'取得から{kaitori.STALE_HOURS}時間以上たっています。価格が古い可能性があります。</p>'
            '<p>各店が自分のサイトで公開している買取価格を、取得した時点のまま引用して並べたものです。'
            '実際の買取価格は、各店の最新の表示と査定で決まります。売る前に、各店のページでご確認ください。</p></div>')


def _kp_sources(kp):
    """店ごとの出典（公開されている買取価格表のページ）と取得日時。取得できなかった店はそう書く。"""
    rows = "<tr><th>店</th><th>出典（各店の買取価格表）</th><th>取得</th></tr>"
    for s in kp["shops"]:
        links = "<br>".join(f'<a href="{e(info["list_url"])}" rel="noopener nofollow">{e(name)}の買取価格表（{info["channel"]}）</a>' for name, info in s["sources"])
        state = f'{s["count"]:,}件<small>{_dt(kaitori.parse_time(s["fetched_at"]))}</small>' if s["ok"] else "取得できませんでした"
        rows += f'<tr><td>{e(s["shop"])}</td><td>{links}</td><td>{state}</td></tr>'
    return (f'<h2>出典と取得日時</h2><table class="grid">{rows}</table>'
            '<p class="lead">当サイトは各店と提携・協力関係にはなく、各店の公式の情報でもありません。店のロゴや画像は使っていません。'
            '掲載について各店からお申し出があれば、その店の掲載を外します。</p>')


def _kp_list(cards):
    rows = "<tr><th>カード</th><th>掲載価格の幅</th><th>店</th></tr>" + "".join(
        f'<tr><td><a href="/kaitori-price/{quote(c["slug"])}/">{e(c["name"])}</a><small>{e(c["number"])}{" ・ " + e(c["rarity"]) if c["rarity"] else ""}</small></td>'
        f'<td>{yen(c["min"])}〜{yen(c["max"])}</td><td>{len(c["offers"])}店</td></tr>' for c in cards)
    return f'<table class="grid">{rows}</table>'


def _kp_card(kp, c):
    name, number = c["name"], c["number"]
    title = f"{name}（{number}）{KP_TITLE}"
    shops = "・".join(o["shop"] for o in sorted(c["offers"], key=lambda o: o["shop"]))
    desc = (f"{name}（{number}{'・' + c['rarity'] if c['rarity'] else ''}）の PSA10 鑑定品について、{shops}が公開している買取価格を引用して並べた表です。"
            "店ごとの価格、店頭・郵送の別、出典ページ、取得日時を載せています。")
    have = {o["shop"] for o in c["offers"]}
    rows = "<tr><th>店（受付）</th><th>公開されていた買取価格</th><th>出典</th></tr>"
    for o in c["offers"]:
        rows += (f'<tr><td>{e(o["shop"])}<small>{o["channel"]}{"・" + e(o["note"]) if o["note"] else ""}</small></td>'
                 f'<td>{yen(o["price"])}<small>取得 {_dt(kaitori.parse_time(o["fetched_at"]))}</small></td>'
                 f'<td><a href="{e(o["source_url"])}" rel="noopener nofollow">{e(o["shop"])}の掲載ページ</a></td></tr>')
    for s in kp["shops"]:
        for shop, info in s["sources"]:
            if shop not in have:
                state = "取得した時点では掲載が見つかりませんでした" if s["ok"] else "取得できませんでした"
                rows += f'<tr><td>{e(shop)}<small>{info["channel"]}</small></td><td>{state}</td><td>—</td></tr>'
    spread = _table([("高いほうの掲載価格", yen(c["max"])), ("低いほうの掲載価格", yen(c["min"])), ("差", yen(c["diff"]))])
    info = _table([("カード名", e(name)), ("カード番号", e(number)), ("レアリティ", e(c["rarity"]) if c["rarity"] else "店の表示に記載なし"), ("グレード", "PSA10")])
    body = (f'<h1>{e(name)}（{e(number)}）PSA10 の買取価格の比較</h1>{_kp_notice(kp)}'
            f'<h2>店ごとの買取価格</h2><table class="grid">{rows}</table>'
            f'<h2>掲載価格の幅</h2><div class="card note">{spread}</div>'
            '<p class="lead">上の表にある店の、取得した時点の掲載価格どうしの差です。ここに無い店の価格や、その後の変動は含みません。</p>'
            f'<h2>このカード</h2>{info}'
            '<h2>表の見方</h2><ul><li>店頭と郵送では、同じ店でも価格が違うことがあります。表の「受付」で確かめてください。</li>'
            '<li>掲載価格は、状態に問題が無い場合の目安です。査定の結果、減額や買取不可になることがあります。</li>'
            '<li>送料・振込手数料・会員ランクによる上乗せなどは含んでいません。条件は各店のページでご確認ください。</li></ul>'
            f'{AD_SLOT}{_kp_sources(kp)}'
            f'<h2>関連するツール</h2><ul class="tools">{tool_items(["furima-vs-kaitori", "card-roi"])}</ul>'
            f'<p><a href="/kaitori-price/">{KP_TITLE}の一覧へ</a></p>')
    return title, desc, body


def build_kaitori(kp):
    """比較ページを書き出し、sitemap に入れるパスの一覧を返す。kp は kaitori.select の結果（None や 0 件なら何も生成しない）。"""
    if not kp or not kp["cards"]:
        return []
    cards, titles = [], set()
    for c in kp["cards"]:   # title が重なるカードは載せない（title の重複はビルドを止めるため、ここで落とす）
        if (c["name"], c["number"]) not in titles:
            titles.add((c["name"], c["number"]))
            cards.append(c)
    n, at = len(cards), _dt(kp["fetched_at"])
    ok_shops = "・".join(s["shop"] for s in kp["shops"] if s["ok"])
    by_price = sorted(cards, key=lambda c: (-c["max"], c["number"], c["name"]))
    by_kana = sorted(cards, key=lambda c: (kaitori.kana_key(c["name"]), c["number"]))
    common = (f'{_kp_notice(kp)}<p>2店以上が価格を公開していて、カード番号とカード名（仕様の注記を含む）が店どうしで一致したカードだけを載せています（{n}枚）。'
              '一致を確かめられないカードは載せていません。</p>')
    index_desc = (f"ポケモンカードの PSA10 鑑定品 {n}枚について、{ok_shops}が公開している買取価格をカードごとに引用して並べた一覧です（価格の高い順）。"
                  "出典ページと取得日時つき。")
    write_page("kaitori-price", page(
        "kaitori-price/", f"{KP_TITLE}（ポケモンカード・価格の高い順）", index_desc,
        f'<h1>{KP_TITLE}（ポケモンカード）</h1><p class="lead">{e(index_desc)}</p>{common}'
        f'<p>並べ替え: <b>価格の高い順</b> ／ <a href="/kaitori-price/aiueo/">五十音順</a></p>{_kp_list(by_price)}{AD_SLOT}{_kp_sources(kp)}'
        f'<h2>関連するツール</h2><ul class="tools">{tool_items(["furima-vs-kaitori", "card-roi"])}</ul>', crumbs=[KP_CRUMB]))
    kana_desc = (f"ポケモンカードの PSA10 鑑定品 {n}枚の買取価格の比較を、カード名の五十音順に並べた一覧です。"
                 f"{ok_shops}が公開している価格の引用で、出典ページと取得日時つき。")
    write_page("kaitori-price/aiueo", page(
        "kaitori-price/aiueo/", f"{KP_TITLE}（ポケモンカード・五十音順）", kana_desc,
        f'<h1>{KP_TITLE}（五十音順）</h1><p class="lead">{e(kana_desc)}</p>{common}'
        f'<p>並べ替え: <a href="/kaitori-price/">価格の高い順</a> ／ <b>五十音順</b>（かな・カナの順。漢字で始まる名前は後ろにまとまります）</p>'
        f'{_kp_list(by_kana)}{AD_SLOT}{_kp_sources(kp)}', crumbs=[KP_CRUMB, ("五十音順", "kaitori-price/aiueo/")]))
    paths = ["kaitori-price/", "kaitori-price/aiueo/"]
    for c in cards:
        title, desc, body = _kp_card(kp, c)
        path = f'kaitori-price/{quote(c["slug"])}/'   # 日本語を含むので、URL としては % で符号化した形を使う（ディレクトリ名は元の文字のまま）
        write_page(f'kaitori-price/{c["slug"]}', page(path, title, desc, body, crumbs=[KP_CRUMB, (f"{c['name']}（{c['number']}）", path)]))
        paths.append(path)
    print(f"買取価格の比較: カード {n} + 一覧 2 ページ（取得 {at}。店: "
          + "、".join(f'{s["shop"]} {"%d件" % s["count"] if s["ok"] else "取得できず"}' for s in kp["shops"])
          + f"。載せなかった数: {kp['dropped']}）")
    return paths


def favicon_svg():
    """角丸の四角に「＝」。外部ファイルを使わず、ここで生成する。"""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="{ACCENT}"/>'
            f'<rect x="16" y="21" width="32" height="8" rx="4" fill="{THEME_LIGHT}"/>'
            f'<rect x="16" y="35" width="32" height="8" rx="4" fill="{THEME_LIGHT}"/></svg>\n')


def check():
    """公開前に直すべき項目を [(区分, 文)] で返す。区分は「要対応」か「任意」。"""
    must, opt = [], []
    if BASE == DEFAULT_URL or "example.com" in BASE:
        must.append(f"url が初期値（{BASE}）のままです。公開URLに書き換えてください（canonical・og:url・sitemap.xml・robots.txt に使われます）。")
    elif not BASE.startswith("https://"):
        must.append(f"url（{BASE}）が https:// で始まっていません。")
    operator = str(SITE.get("operator", "")).strip()
    if not operator or operator == DEFAULT_OPERATOR:
        must.append(f"operator が{'空' if not operator else '初期値（' + operator + '）のまま'}です。運営者名（ペンネーム可）に書き換えてください。")
    if not str(SITE.get("contact", "")).strip():
        must.append("contact が空です。プライバシーポリシーのページに連絡先が表示されません（広告の審査では連絡先が見られます）。")
    ads = str(SITE.get("adsense_client", "")).strip()
    if ads and not ads.startswith("ca-pub-"):
        must.append(f"adsense_client（{ads}）が ca-pub- で始まっていません。")
    if OG_IMAGE and OG_IMAGE_URL != OG_IMAGE and not (ROOT / "src" / OG_IMAGE.lstrip("/")).is_file():
        must.append(f"og_image のファイル src/{OG_IMAGE.lstrip('/')} がありません（og:image のリンク先が存在しなくなります）。")
    built = OUT / "index.html"
    if not built.is_file():
        must.append("public/ がまだ生成されていません。python build.py を実行してください。")
    elif f'<link rel="canonical" href="{e(BASE)}/">' not in built.read_text(encoding="utf-8"):
        must.append("public/ がいまの site.json の url で生成されていません。python build.py を実行し直してください。")
    if built.is_file() and not (OUT / "born" / str(date.today().year) / "index.html").is_file():
        must.append(f"public/ の早見ページが{date.today().year}年のぶんまで生成されていません（年が変わったあと再ビルドしていません）。python build.py を実行し直してください。")
    kp_cfg = kaitori.settings(SITE)
    if kp_cfg["publish"]:
        if not str(SITE.get("contact", "")).strip():
            must.append("買取価格の比較ページを公開する設定（kaitori_price.publish）ですが、contact が空です。店が掲載の取り下げを申し出る連絡先がありません。")
        kp_at = kaitori.parse_time((kaitori.load() or {}).get("fetched_at"))
        if not kp_at:
            must.append("kaitori_price.publish が true ですが、kaitori-data/prices.json がありません。比較ページは生成されません（python kaitori.py で取得）。")
        elif (kaitori.now_jst() - kp_at).total_seconds() > kaitori.STALE_HOURS * 3600:
            must.append(f"買取価格のデータが {kaitori.STALE_HOURS} 時間以上前のものです（取得 {_dt(kp_at)}）。ページには「古い可能性があります」と表示され、"
                        f"{kaitori.MAX_AGE_DAYS} 日を過ぎると比較ページは生成されなくなります。毎日更新のワークフローが動いているか確かめてください。")
    else:
        opt.append("kaitori_price.publish が false です。買取価格の比較ページ（/kaitori-price/）は生成されません（公開するかどうかはオーナーの判断。README を参照）。")
    if not ads:
        opt.append("adsense_client が空です。広告枠は出ません（審査に通ってから入れます）。")
    if not OG_IMAGE:
        opt.append("og_image がありません。SNS で共有されたときに画像が出ません（1200×630px ほどの画像を src/ に置いてファイル名を書くか、https:// のURLを書きます）。")
    if not PRODUCT_URL:
        opt.append("product_url が空です。商品紹介ページ（/sheet/）は「販売準備中」と表示されます。")
    elif not PRODUCT_PRICE:
        opt.append("product_price が空です。商品紹介ページに価格が表示されません。")
    if not PRODUCT_VERIFIED:
        opt.append("product_verified が空です。商品紹介ページに「Excel と Googleスプレッドシートの実機では未確認」と表示されます。")
    if not (SHEET_IMAGES.is_dir() and any(SHEET_IMAGES.glob("*.png"))):
        opt.append("商品画像（products/psa-sheet/dist/images/*.png）がありません。商品紹介ページは画像なしになります。")
    return [("要対応", m) for m in must] + [("任意", m) for m in opt]


def print_check():
    items = check()
    must = [m for k, m in items if k == "要対応"]
    print(f"公開前チェック: 要対応 {len(must)} 件 / 任意 {len(items) - len(must)} 件（site.json を直して python build.py）")
    for k, m in items:
        print(f"  [{k}] {m}")
    if not must:
        print("  公開前に直す必要のある項目はありません。")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    for f in ("lib.js", "app.js", "style.css"):
        shutil.copy(ROOT / "src" / f, OUT / f)
    (OUT / "favicon.svg").write_text(favicon_svg(), encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")   # GitHub Pages に Jekyll の処理をさせない（中身は空でよい）
    if OG_IMAGE and OG_IMAGE_URL != OG_IMAGE and (ROOT / "src" / OG_IMAGE.lstrip("/")).is_file():
        shutil.copy(ROOT / "src" / OG_IMAGE.lstrip("/"), OUT / OG_IMAGE.lstrip("/"))

    # 買取価格の比較ページ。トップからのリンクを出すかどうかが決まるので、先に生成する（データが無い・公開が切なら何も出ない）
    kaitori_paths = build_kaitori(kaitori.select(kaitori.load(), SITE))

    links = "".join(
        f'<h2>{e(g)}</h2><ul class="tools">'
        + "".join(f'<li><a href="/{s}/"><b>{e(t)}</b><span>{e(d)}</span></a></li>' for s, t, d, *_ in tools) + "</ul>"
        + (f'<p class="lead">計算の考え方の解説（<a href="/guide/">{GUIDE_INDEX_TITLE}</a>）と、記録用のシート</p>{card_pillar([s for s, *_ in CARD_GUIDES])}'
           + (f'<p class="lead">各店が公開している買取価格の引用</p><ul class="tools">{KP_LI}</ul>' if kaitori_paths else "")
           if tools is CARD_TOOLS else
           f'<p class="lead">計算の考え方の解説（<a href="/guide/">{GUIDE_INDEX_TITLE}</a>）</p><ul class="tools">{guide_items([s for s, *_ in LIFE_GUIDES])}</ul>')
        for g, tools in GROUPS)
    links += f'<h2>早見表</h2><ul class="tools">{HAYAMI_LI}</ul>'
    compact = lambda tools: "".join(f'<li><a href="/{s}/"><b>{e(t)}</b></a></li>' for s, t, *_ in tools)
    for slug, title, desc, form, note in TOOLS:
        # 「ほかのツール」は同じグループを先に出す
        same = next(tools for _, tools in GROUPS if any(s == slug for s, *_ in tools))
        others = compact([t for t in same if t[0] != slug] + [t for t in TOOLS if t not in same])
        app_ld = {"@type": "WebApplication", "name": title, "description": desc, "url": f"{BASE}/{slug}/", "inLanguage": "ja",
                  "applicationCategory": "UtilitiesApplication", "operatingSystem": "Any",
                  "offers": {"@type": "Offer", "price": "0", "priceCurrency": "JPY"}}
        body = (f'<h1>{e(title)}</h1><p class="lead">{e(desc)}</p>'
                f'<div class="card">{form}</div><div class="card" id="result" aria-live="polite"></div>{AD_SLOT}'
                f'<h2>このツールについて</h2>{"".join(f"<p>{e(p)}</p>" for p in note.split(chr(10)))}'
                + (f'<h2>計算の考え方の解説と、記録用のシート</h2>{card_pillar(TOOL_GUIDES[slug])}' if slug in TOOL_GUIDES else "")
                + (f'<h2>計算の考え方の解説</h2><ul class="tools">{guide_items(LIFE_TOOL_GUIDES[slug])}</ul>' if slug in LIFE_TOOL_GUIDES else "")
                + (f'<h2>早見表</h2><ul class="tools">{HAYAMI_LI}</ul>' if slug in HAYAMI_TOOLS else "")
                + f'<h2>ほかのツール</h2><ul class="tools">{others}</ul>')
        (OUT / slug).mkdir()
        (OUT / slug / "index.html").write_text(page(f"{slug}/", title, desc, body, slug, crumbs=[(title, f"{slug}/")], ld=[app_ld]), encoding="utf-8")

    top_desc = "和暦変換・年齢計算・日数計算・消費税・割り勘など暮らしと仕事の計算と、トレカのPSA鑑定の損益計算を、登録なし・無料で。"
    (OUT / "index.html").write_text(
        page("", "登録なしで使える無料の計算ツール集", top_desc,
             f'<h1>{e(SITE["name"])}</h1><p class="lead">{e(top_desc)}</p>{links}{AD_SLOT}',
             ld=[{**SITE_LD, "description": top_desc, "inLanguage": "ja"}]),
        encoding="utf-8")

    guide_desc = ("トレカをPSA鑑定に出して売るときの費用・損益分岐・記録の付け方と、年齢の数え方・履歴書の入学卒業年・割引とポイント還元・"
                  "割合・日数・割り勘・時間・時給換算・アスペクト比・進数変換・文字数・単位換算・全角と半角・パスワードの組み合わせの数の計算を説明した解説記事の一覧です。")
    guide_tools = [s for s, *_ in TOOLS if any(s in g[4] for g in LIFE_GUIDES)]   # くらし向けの記事が扱うツール（ツール一覧の順）
    (OUT / "guide").mkdir()
    (OUT / "guide" / "index.html").write_text(
        page("guide/", GUIDE_INDEX_TITLE, guide_desc,
             f'<h1>{GUIDE_INDEX_TITLE}</h1><p class="lead">{e(guide_desc)}料金や税率の実際の額ではなく、計算の考え方を説明しています。</p>'
             f'<h2>トレカ・PSA鑑定</h2><ul class="tools">{guide_items([s for s, *_ in CARD_GUIDES])}</ul>'
             f'<h2>くらし・仕事</h2><ul class="tools">{guide_items([s for s, *_ in LIFE_GUIDES])}</ul>'
             f'<h2>関連するツール</h2><ul class="tools">{tool_items([s for s, *_ in CARD_TOOLS] + guide_tools)}</ul>'
             f'<h2>記録用のシート</h2><ul class="tools">{SHEET_LI}</ul>', crumbs=[GUIDE_CRUMB]),
        encoding="utf-8")

    for slug, title, desc, body, tools in GUIDES:
        # 「ほかの解説」は同じ分野の記事を先に出す。商品紹介ページへのリンクはトレカ向けの記事だけに付ける
        is_card = any(s == slug for s, *_ in CARD_GUIDES)
        same = CARD_GUIDES if is_card else LIFE_GUIDES
        others = guide_items([s for s, *_ in same if s != slug] + [s for s, *_ in GUIDES if all(s != x for x, *_ in same)])
        body = (f'<h1>{e(title)}</h1>{body}{AD_SLOT}'
                f'<h2>関連するツール</h2><ul class="tools">{tool_items(tools)}</ul>'
                + (f'<h2>記録用のシートと、ほかの解説</h2><ul class="tools">{SHEET_LI}{others}</ul>' if is_card
                   else f'<h2>ほかの解説</h2><ul class="tools">{others}</ul>'))
        # 公開日・著者は確認できる値が無いので入れない
        article_ld = {"@type": "Article", "headline": title, "description": desc, "url": f"{BASE}/guide/{slug}/",
                      "mainEntityOfPage": f"{BASE}/guide/{slug}/", "inLanguage": "ja", "isPartOf": SITE_LD,
                      **({"image": OG_IMAGE_URL} if OG_IMAGE_URL else {})}
        (OUT / "guide" / slug).mkdir()
        (OUT / "guide" / slug / "index.html").write_text(
            page(f"guide/{slug}/", title, desc, body, crumbs=[GUIDE_CRUMB, (title, f"guide/{slug}/")], ld=[article_ld], og_type="article"),
            encoding="utf-8")

    (OUT / "sheet").mkdir()
    shots = []
    if SHEET_IMAGES.is_dir():   # 商品画像が無くても（psa-sheet が無い環境でも）ページは成立する
        for png in sorted(SHEET_IMAGES.glob("*.png")):
            shots.append(export_shot(png, OUT / "sheet"))
    (OUT / "sheet" / "index.html").write_text(
        page("sheet/", f"{SHEET_NAME}（Excel / Googleスプレッドシート用）", SHEET_DESC, sheet_body(shots),
             crumbs=[(SHEET_NAME, "sheet/")]), encoding="utf-8")

    contact = f'<p>お問い合わせ: {e(SITE["contact"])}</p>' if SITE["contact"] else ""
    ads = ("<h2>広告について</h2><p>当サイトは第三者配信の広告サービス（Google アドセンス）を利用しています。"
           "広告配信事業者は、利用者の興味に応じた広告を表示するために Cookie を使用することがあります。"
           'Cookie を無効にする方法は <a href="https://policies.google.com/technologies/ads?hl=ja">Google の広告に関するポリシー</a> をご覧ください。</p>'
           ) if SITE["adsense_client"] else ""
    privacy = (f'<h1>プライバシーポリシー・運営者情報</h1><h2>運営者</h2><p>{e(SITE["operator"])}</p>{contact}'
               "<h2>入力内容の扱い</h2><p>各ツールに入力された内容は、お使いのブラウザの中だけで処理され、"
               f"当サイトのサーバーには送信・保存されません。</p>{ads}"
               "<h2>免責事項</h2><p>計算結果の正確さには注意を払っていますが、内容を保証するものではありません。"
               "当サイトの利用によって生じた損害について、運営者は責任を負いません。</p>")
    (OUT / "privacy").mkdir()
    (OUT / "privacy" / "index.html").write_text(
        page("privacy/", "プライバシーポリシー・運営者情報", "当サイトのプライバシーポリシーと運営者情報です。", privacy,
             crumbs=[("プライバシーポリシー・運営者情報", "privacy/")]),
        encoding="utf-8")

    # 存在しないURL用。GitHub Pages や Cloudflare Pages は、公開物のルートにある 404.html を自動で返す。検索には載せない（noindex、sitemap にも入れない）
    # どの階層のURLで表示されても壊れないよう、リンクと CSS・JS は（ほかのページと同じく）ベースパスつきの絶対パスで出す
    not_found = ('<h1>ページが見つかりません</h1><p>お探しのページは、移動または削除されたか、URLが間違っている可能性があります。</p>'
                 '<a class="btn" href="/">トップ（ツール一覧）へ</a>'
                 + "".join(f'<h2>{e(g)}</h2><ul class="tools">{compact(tools)}</ul>' for g, tools in GROUPS)
                 + '<h2>早見表</h2><ul class="tools"><li><a href="/born/"><b>生まれ年の早見表</b></a></li><li><a href="/era/"><b>和暦の年の早見</b></a></li></ul>'
                 + f'<h2>解説記事</h2><ul class="tools"><li><a href="/guide/"><b>{GUIDE_INDEX_TITLE}</b></a></li></ul>')
    (OUT / "404.html").write_text(
        page("404.html", "ページが見つかりません", "お探しのページは見つかりませんでした。トップのツール一覧からお探しください。", not_found, index=False),
        encoding="utf-8")

    hayami_paths, n_born, n_era, hayami_year = build_hayami()

    for i, name in ((1, "title"), (2, "description")):   # 空・重複は検索結果で区別がつかなくなるので、生成を止める
        seen = {}
        for p in PAGES:
            if not p[i].strip() or p[i] in seen:
                raise SystemExit(f"{name} が空か重複しています: /{p[0]}" + (f" と /{seen[p[i]]}" if p[i] in seen else ""))
            seen[p[i]] = p[0]

    urls = [""] + [f"{s}/" for s, *_ in TOOLS] + ["guide/"] + [f"guide/{s}/" for s, *_ in GUIDES] + ["sheet/", "privacy/"] + hayami_paths + kaitori_paths
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{e(BASE)}/{u}</loc></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
    # クローラーが読む robots.txt はドメイン直下のものだけ。ベースパスがあるとき（GitHub のプロジェクトページ）はこのファイルは読まれないが、害は無いので出しておく
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n", encoding="utf-8")
    if shots:
        before = sum(p.stat().st_size for p in SHEET_IMAGES.glob("*.png"))
        after = sum((OUT / "sheet" / n).stat().st_size for n, *_ in shots)
        print(f"商品画像 {len(shots)} 枚: 元 {before / 1024:,.0f} KB → 出力 {after / 1024:,.0f} KB")
    print(f"{len(TOOLS)} ツール + 解説 {len(GUIDES)} 本 + 商品紹介（画像 {len(shots)} 枚、"
          f"{'購入ボタンあり' if PRODUCT_URL else '販売準備中'}）+ トップ + 解説の一覧 + プライバシー + 404 を {OUT} に生成しました")
    print(f"早見ページ: 生まれ年 {n_born} + 和暦の年 {n_era} + 一覧 2（{hayami_year}年時点の年齢。年が変わったら再ビルドしてください）／ 全 {len(PAGES)} ページ")
    must = sum(k == "要対応" for k, _ in check())
    if must:
        print(f"公開前に直す項目が {must} 件あります。一覧は python build.py --check")


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        print_check()
    else:
        main()
