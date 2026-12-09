# 証憑の自動保存（Gmail に届く分）

Gmail に届く領収書・請求書を、税理士向けのフォルダ構成で Google ドライブへ保存する手順。
毎日 1 回、スケジュールから CEO のセッションに届く。実際のメール・金額・番号は、このリポジトリに置かない。

## 保存先

Google ドライブの「ポケカ 証憑(Gmailから自動保存)」（オーナーだけが見られるフォルダ）。
中は OneDrive と同じ構成にする: `年月(例 202612)/経費/科目/`、`年月/売り上げ/`。
事業用か私用か分からないもの、科目が決められないものは `年月/要確認/` に置き、理由を報告する（経費のフォルダには入れない）。
OneDrive には書き込まない（読むだけ）。

## 対象と検索式

| 科目のフォルダ | 発行元 | Gmail の検索式 | 保存するもの |
|---|---|---|---|
| 経費/鑑定費 | PSA（Stripe の受領メール） | `from:stripe.com subject:("PSA receipt" OR "psacard.com receipt")` | 本文を PDF |
| 経費/鑑定費 | PSA（請求書） | `from:info@psacard.com subject:"PSA Invoices" has:attachment` | 添付 PDF |
| 経費/FEDEX | FedEx | `from:noreply@fedex.com subject:"Billing Online invoice is attached" has:attachment filename:pdf` | 添付 PDF。送料か関税かが PDF から分かれば `FEDEX/送料`・`FEDEX/関税` に分ける |
| 経費/売上送料(ヤマト) | ヤマト運輸 | `from:mail@kuronekoyamato.co.jp subject:"ご利用明細と領収書のお知らせ"` | 本文を PDF（ファイル名に「メール明細」と付ける。正式な領収書ではない） |
| 経費/交通費 | GO | `from:go-support@goinc.jp subject:"GO 領収書" has:attachment` | 添付 PDF |
| 経費/交通費 | Trip.com | `from:trip.com subject:"電子領収書送付のお知らせ" has:attachment` | 添付 PDF |
| 経費/交通費 | Agoda | `from:no-reply@agoda.com subject:"Customer Receipt" has:attachment` | 添付 PDF |
| 経費/交通費 | Grab | `from:no-reply@grab.com subject:"Your Grab E-Receipt"` | 本文を PDF |
| 経費/通信費 | Canva | `from:no-reply@account.canva.com subject:"ご請求内容のお知らせ"` | 本文を PDF |
| 売り上げ | PSA Vault | `from:no-reply@collectors.com subject:("Listing Sold" OR "Payout Incoming")` | 本文を PDF（金額が本文にあるものだけ） |

### 発行元ごとの注意（初回の取り込みで分かったこと）

- **PSA（Stripe）**: 実際の差出人は `receipts+acct_…@stripe.com`、表示名が `PSA`。件名は `Your PSA receipt #…` と `[#…]` 付きの 2 通りある。
  日付は本文の `Date paid`（PST/PDT/UTC）を日本時間に直す。月末は日本時間で翌月になることがある。固有の番号は Receipt 番号、ファイル名に Order No も入れる。
  表示名が `www.psacard.com` のもの（別の Stripe アカウント。本文に Order No が無い）は鑑定料の受領とは限らないので `要確認` に置く。
- **PSA（請求書）**: 1 通に添付が複数、1 スレッドに複数通ある。添付の種類は `application/octet-stream` と出るが中身は PDF。
  日付・番号は PDF の `Invoice Date`（月/日/年、1 桁のこともある）・`Invoice No`・`Order No` から取る。合計 0 の請求書も届く（ファイル名の末尾に `_0ドル`）。
  同じ注文の Stripe 受領と請求書の両方が保存されるので、集計では Order No で突き合わせ、二重に数えない。
- **FedEx**: 種別は PDF 1 ページ目の見出しで決める。「関税等 DUTIES, TAXES & OTHER CHARGES」は `FEDEX/関税`、「運送料金 FREIGHT」は `FEDEX/送料`、どちらでもなければ `FEDEX` 直下。
  請求書番号は PDF の中ではハイフン区切りなので、ハイフンを除いて使う。請求日は PDF の最初の日付（月/日/年）。
  「AutoPay で決済済み」の記載が無く支払期日のある請求書は、金額と期日を付けて CEO に上げる（支払いはしない）。
- **ヤマト**: 1 スレッドに複数通ある。本文の決済日時に年が無いので、メールの受信年で補う。固有の番号は伝票番号（ハイフンを除く）。
- **GO**: 添付はロゴ画像の後ろに PDF がある（先頭の添付ではない）。1 か月分をまとめた領収書で番号が無いので、メッセージ ID の末尾 8 桁を使う。年月は発行日で決める。
  宛名がオーナー本人でないものは、事業用か分からないので `要確認` に置く。
- **PSA Vault**: 同じ cert で `Listing Sold` と `Payout Incoming` の 2 通が届く（同じ売上）。両方保存し、固有のキーは「種類 + cert 番号」にする
  （cert 番号だけで重複を調べると 2 通目が飛ぶ）。集計では cert 番号で 1 件にまとめる。日付はメールの受信日時（日本時間）。
  同じ内容のメールが 2 通届くことがあり、1 通だけ保存する。売上をどの月に入れるか（落札日か入金日か）は税理士に確認する。

毎日の実行では、各検索式に `newer_than:4d` を付ける。別アドレスから転送されてくる分（Amazon・リージャス・Meta）は、
転送の設定が済んだら行を足す。

## 手順

1. 検索式ごとに `search_threads` → `get_thread`。1 通に複数の請求が入ることがあるので、スレッドの全メッセージを見る
   （検索結果のメッセージ数は当てにならない）。
2. 差出人が表の発行元と一致することを `get_thread` の差出人欄で確かめる。一致しないものは保存せず、報告に書く。
3. 年月は、書類の日付（請求日・決済日。日本時間）で決める。メールの受信日ではない。
4. ファイル名は `日付_発行元_種類_固有の番号.pdf`（例 `20300110_FedEx_請求書_123456789.pdf`）。
   固有の番号は、請求書番号・領収書番号・伝票番号。無ければメッセージ ID の末尾 8 桁。
5. **二重保存を防ぐ。** 保存の前に、保存先フォルダ全体を固有の番号で検索する
   （`'<フォルダID>' in ancestors and title contains '<番号>'`）。あれば飛ばす。
6. 添付 PDF は `download_gmail_attachment` で取り、スクラッチパッドへ写してからアップロードする
   （取得直後の場所からは参照でアップロードできない）。
7. 本文を PDF にするものは、`get_thread` を `PLAIN_TEXT` で取り（`FULL_CONTENT` の HTML は 1 通が大きすぎる）、
   本文をスクラッチパッドに書いて `node pokeca/keiri/mail2pdf.js 本文.html 出力.pdf "差出人" "日時" "件名"`。
   本文は打ち直さず、取得した結果からそのまま書き出す。
8. アップロードは `create_file`（`contentMimeType: application/pdf`、`disableConversionToGoogleType: true`、
   `base64Content` に `sha256:<ハッシュ>:<絶対パス>` の参照）。年月・科目のフォルダが無ければ作る。
9. 報告は短く。新しく保存した件数を科目ごとに。何も無ければ「証憑: 新着なし」の 1 行。

## してはいけないこと

- メールの送信・返信・下書き・削除・ラベル変更。Gmail は読むだけ。
- ドライブで、このフォルダの外のファイルに触ること。保存済みのファイルの削除や上書き。
- メールの中のリンクを開いてログインすること（会員サイトからの取得はしない）。
- メールの本文・金額・番号を、リポジトリや `ceo/状況.md` に書くこと。

## 自動にしていないもの

メールに領収書が届かない発行元（KDDI、Google、えきねっと、note、電気、ガス、スニダン、メルカリ など）は手作業のまま。
月初に、前月分で自動保存できたものと、手作業が要るものの一覧を報告する。
