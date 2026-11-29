# 在庫管理の Excel

カード1枚を1行にして、仕入れ・PSA 提出・売却を同じ行で管理する Excel を作る。

```
python pokeca/zaiko_excel/build.py 出力.xlsx 担当A,担当B,担当C [販売経路をカンマ区切りで] [年]
```

担当者の名前と、実際に使っている販売経路の一覧は、引数で渡す(リポジトリには入れない)。

- `build.py`: 本体の Excel(使い方 / 在庫台帳 / PSA提出 / 月次 / 在庫まとめ / 設定)を作る。担当者の名前は引数で渡す(リポジトリには入れない)。
- `zaiko_macro.bas`: 在庫台帳で選んだ行を、まとめて PSA 提出・売却登録するマクロ(UTF-8 の原本)。
  Excel に取り込むときは、Shift_JIS(CP932)・CRLF に変換したものを使う。
  取り込み: Alt+F11 → ファイル → ファイルのインポート → `MakeButtons` を1回実行 → 「Excel マクロ有効ブック(.xlsm)」で保存。
- 計算は LibreOffice で確かめた。マクロは Excel の実機では未検証。
