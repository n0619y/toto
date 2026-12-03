"""index.html と data/ の問題データから、1ファイルで動く単体版（AIなし・オフライン可）を作る。"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "小児循環器問題集_単体版.html")

t = open(os.path.join(HERE, "index.html"), encoding="utf-8").read()


def rep(a, b):
    global t
    assert t.count(a) == 1, a[:60]
    t = t.replace(a, b)


files = {}
for c in range(1, 9):
    for n in ("ch%02d.json" % c, "ch%02d_basic.json" % c):
        files["data/" + n] = json.load(open(os.path.join(HERE, "data", n), encoding="utf-8"))
blob = json.dumps(files, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
shim = ("<script>window.__FILES=" + blob + ";(function(){var of=window.fetch;window.fetch=function(u){"
        "var d=window.__FILES[u];if(d)return Promise.resolve({ok:true,json:function(){return Promise.resolve(d)}});"
        "if(String(u).indexOf('data/')===0)return Promise.resolve({ok:false});return of.apply(this,arguments)}})();</script>\n")

rep("原本と照合した学習用報告書から作った問題集。基礎（選択・穴埋め）から記述、症例検討へと3段階で進めます。指導医役の AI が採点し、質問にも答えます。",
    "原本と照合した学習用報告書から作った問題集。基礎（選択・穴埋め・○×）から記述、症例検討へと3段階で進めます。この単体版は AI の採点・質問には対応していません。記述と症例は、模範解答と採点の要点を見て自己採点します。")
rep("AI の採点は目安です。質問には、元になった報告書から関連する節を検索して答えます。報告書に無い部分は AI の一般的な知識で補うので、その数値は原本で確認してください。",
    "学習の記録はこのブラウザの中だけに保存されます。")
rep("（AI の判定を自分で直せます）", "（自己採点の結果を選んでください）")
i = t.index("<script>")
t = t[:i] + shim + t[i:]
head = ('<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<style>:root{color-scheme:light}body{margin:0;font:14px system-ui,sans-serif}img{max-width:100%}'
        '[hidden]{display:none!important}#send,#hint,#stop,#aiState{display:none!important}</style></head><body>')
open(OUT, "w", encoding="utf-8").write(head + t + "</body></html>")
print(os.path.getsize(OUT))
