# 小児科コンテンツ自動生成システム（監修者登録版）

小児科領域の保護者向けコンテンツ（**記事・YouTube本編・YouTube Shorts**）を、
テーマ選定 → リサーチ → 台本 → 最終成果物 → **監修チェックリスト** まで
ワンコマンドで自動生成するPythonシステムです。

最終監修は **toto先生（小児科医）** が行う前提で、すべての成果物に
「**監修: toto先生（小児科医）**」が自動で挿入され、監修作業用のExcelパッケージまで自動生成されます。

> 本システムは情報提供を目的としたドラフトを生成するものです。
> 公開前には必ず医師（監修者）の確認を行ってください。

---

## 📦 これは何をするの？（ざっくり）

`python main.py --theme "乳児の便秘"` と打つだけで、`output/` フォルダに次が出ます。

| 成果物 | 場所 |
|---|---|
| 📝 記事（Markdown + HTML） | `output/articles/` |
| 🎬 YouTube本編スライド（16:9 PPTX） | `output/slides/` |
| 📱 YouTube Shortsスライド（9:16 PPTX） | `output/slides/` |
| 📋 **監修チェックリスト（Excel）** | `output/review/<テーマ>_<日付>/` |
| 📄 監修サマリー（Markdown） | 同上 |
| 🌐 監修ビューア（HTML） | 同上 |

---

## 🛠 初期セットアップ手順（はじめての方向け・全部書いてあります）

### ステップ0: Python のインストール

Python **3.11以上** が必要です。

**Mac の場合**
1. ターミナル（`アプリケーション → ユーティリティ → ターミナル`）を開く
2. 次を打ってバージョンを確認: `python3 --version`
3. 表示されない／3.11未満なら [python.org](https://www.python.org/downloads/) からインストーラをダウンロードして実行

**Windows の場合**
1. [python.org](https://www.python.org/downloads/) からインストーラをダウンロード
2. インストール画面で **「Add Python to PATH」にチェック** を入れてから「Install Now」
3. `コマンドプロンプト`（スタートメニューで「cmd」と検索）を開き `python --version` で確認

> 以降、Macは `python3` / `pip3`、Windowsは `python` / `pip` と読み替えてください。

### ステップ1: このプロジェクトを入手して移動

```bash
git clone <このリポジトリのURL>
cd toto
```

### ステップ2: 必要なライブラリをインストール

```bash
pip install -r requirements.txt
```

> エラーが出る場合は `python -m pip install -r requirements.txt` を試してください。

### ステップ3: APIキーを設定（`.env` ファイル）

`.env.example` をコピーして `.env` を作り、キーを書き込みます。

```bash
# Mac/Linux
cp .env.example .env
# Windows
copy .env.example .env
```

`.env` をテキストエディタで開き、次を記入します。

#### 🔑 ANTHROPIC_API_KEY（必須）

文章生成に使うClaudeのキーです。

1. <https://console.anthropic.com/> にアクセスしてログイン（アカウントが無ければ作成）
2. 左メニューの **「API Keys」** → **「Create Key」**
3. 表示されたキー（`sk-ant-...`）をコピー
4. `.env` の `ANTHROPIC_API_KEY=` の右に貼り付け

#### 🔍 TAVILY_API_KEY（任意・推奨）

Web検索の品質を上げるキーです。**未設定でも動きます**（自動で簡易検索に切り替わります）が、
設定すると医学情報のリサーチ精度が上がります。

1. <https://app.tavily.com/> にアクセスして無料登録
2. ダッシュボードの **「API Keys」** からキー（`tvly-...`）をコピー
3. `.env` の `TAVILY_API_KEY=` の右に貼り付け

> `.env` は `.gitignore` で除外されており、GitHubには公開されません。安心して記入してください。

### ステップ3.5（任意）: APIキー無しで動作確認（おすすめ）

セットアップが正しくできたか、APIキーを入れる前に確認したい場合は
**オフラインデモ** を実行できます。サンプルテーマ「乳児の便秘」で、記事・スライド・
監修Excelまで一式が `output/` に生成されます（Web通信・課金なし）。

```bash
python main.py --demo
```

問題なく `✅ 全工程完了` と表示されれば、ライブラリのインストールは成功しています。

### ステップ4: 最初の実行

```bash
python main.py --theme "乳児の便秘"
```

完了すると、画面の最後に次のように表示されます。

```
========================================
✅ 全工程完了
記事:        output/articles/乳児の便秘_20260529.md
本編スライド: output/slides/乳児の便秘_20260529_main.pptx
Shorts:      output/slides/乳児の便秘_20260529_shorts.pptx
📋 監修パッケージ: output/review/乳児の便秘_20260529/review_checklist.xlsx
   → toto先生（小児科医）、このファイルを開いて監修をお願いします
========================================
```

---

## ▶️ いろいろな使い方

```bash
python main.py --demo                   # APIキー不要のオフラインデモ（動作確認用）
python main.py                          # フル自動（テーマも自動で選ぶ）
python main.py --interactive            # 各ステップで確認しながら進める
python main.py --theme "子供の発熱対応"   # テーマを指定して実行
python main.py --step 2 --theme "乳児の便秘"          # リサーチだけ実行
python main.py --step 3 --theme "乳児の便秘" --input output/research/乳児の便秘_20260529.md
python main.py --review-only "乳児の便秘"  # 監修パッケージだけ作り直す
python main.py --revise output/review/乳児の便秘_20260529/review_checklist.xlsx  # 監修指示を自動反映
```

---

## 🩺 監修ワークフロー（toto先生向け）

1. 上記コマンドでコンテンツを生成する
2. `output/review/<テーマ>_<日付>/review_checklist.xlsx` を **Excel（またはGoogleスプレッドシート）で開く**
3. シートを順にチェック:
   - **サマリー**: 全体像・出典の内訳・リスク判定をひと目で確認
   - **主張×出典**: 各主張に「OK / 要修正 / 削除」を記入（要修正は黄、削除は赤に自動着色）
   - **必須チェック項目**: 安全性・正確性の項目に ✓ を入れる
   - **成果物別レビュー**: 記事・本編・Shortsを見出し／スライド単位でチェック
   - **修正指示記入欄**: 直してほしい点を自由に記入
4. `review_summary.md` で自動チェック結果（商品名・緊急ワード・免責文・監修者表記の有無）を確認
5. `review_package.html` をブラウザで開くと、左にチェック項目・右に記事本文を並べて確認できます

### 🔁 修正指示の自動反映（`--revise`）

監修Excelに修正指示を記入したら、次のコマンドで成果物へ**自動反映**できます。

```bash
python main.py --revise output/review/<テーマ>_<日付>/review_checklist.xlsx
```

- 反映元として読むシート:
  - **主張×出典**: 監修判定が「要修正/削除」の主張（削除指示は本文から除去）
  - **必須チェック項目**: コメント記入のある項目
  - **成果物別レビュー**: 「修正」マークの付いた行＋コメント
  - **修正指示記入欄**: 表形式の指示＋フリーフォーマット欄
- 記事・本編台本・Shorts台本を改訂版（`..._rev1.md` など）として保存し直し、
  スライドと監修パッケージも作り直します（元ファイルは残ります）。
- 監修者表記・免責文・引用元IDは維持されます。

---

## 📂 出力ファイル一覧

```
output/
├── themes/     YYYYMMDD.json           … テーマ候補と採点
├── research/   <テーマ>_<日付>.md       … リサーチ本文
│               <テーマ>_<日付>_citations.json … 出典データ
├── scripts/    <テーマ>_<日付>_article.md … 記事台本
│               <テーマ>_<日付>_youtube.md … 本編台本
│               <テーマ>_<日付>_shorts.md  … Shorts台本
├── articles/   <テーマ>_<日付>.md / .html … 完成記事
│               <テーマ>_<日付>_eyecatch_prompt.txt … アイキャッチ用プロンプト
├── slides/     <テーマ>_<日付>_main.pptx  … 本編16:9スライド
│               <テーマ>_<日付>_shorts.pptx … Shorts9:16スライド
└── review/<テーマ>_<日付>/
              review_checklist.xlsx       … 監修メインファイル
              review_summary.md            … 要約版
              review_package.html          … ブラウザ用ビューア
```

ログは `logs/YYYYMMDD.log` に保存されます。

---

## 🔧 監修者情報の変更方法

`config/settings.yaml` の `reviewer` セクションを書き換えるだけです。
全成果物（記事・スライド・Excel・HTML）に自動で反映されます。

```yaml
reviewer:
  name: "toto先生"
  title: "小児科医"
  display: "監修: toto先生（小児科医）"
```

チェック項目を増やしたいときは `config/review_checklist.yaml` を編集してください。
（Excelの「必須チェック項目」シートに自動反映されます）

---

## ❓ トラブルシューティング

**1. `ANTHROPIC_API_KEY が設定されていません` と出る**
→ `.env` ファイルが作成され、`ANTHROPIC_API_KEY=sk-ant-...` に**実際のキー**が入っているか確認してください。
　`.env.example` のままのサンプル値（`sk-ant-xxxx...`）だと無効です。

**2. `ModuleNotFoundError`（◯◯が見つからない）と出る**
→ ライブラリのインストールが未完了です。`pip install -r requirements.txt` を再実行してください。
　複数のPythonが入っている場合は `python -m pip install -r requirements.txt` を試してください。

**3. 検索やトレンド取得で警告が出る／結果が少ない**
→ Tavilyキーが未設定だと簡易検索になります。`.env` に `TAVILY_API_KEY` を設定すると改善します。
　また `pytrends` はGoogle側のレート制限で一時的に失敗することがありますが、システムは自動で
　フォールバックして処理を続けるので問題ありません。詳しくは `logs/` のログを確認してください。

---

## ⚖️ 安全・倫理について（システムに組み込み済み）

- 全医学情報に出典URLを付与し、`citation_tracker` で構造化保持
- 「診断・処方はしない」「受診を促す文言を必ず入れる」をシステムプロンプトで強制
- 緊急症状は冒頭に救急受診の警告
- 商品名・薬剤商品名は使わず一般名のみ（Excelで自動検出）
- 個人情報・症例画像は扱わない
- 全成果物に「監修: toto先生（小児科医）」を自動挿入
- 文末に免責文「本コンテンツは一般的情報提供です。診断・治療は必ず医療機関にご相談ください」

---

## 📱 Shorts の縦動画を作る（`python -m shorts`）

Shorts の台本から、**そのままアップロードできる縦動画（MP4）** を作ります。
文字が主役のスライド動画で、音声は無音です（外部の音声合成や素材サイトは使いません）。
台本ファイル（JSON か YAML）を渡して使います。`main.py` が作った Shorts 台本からも作れます
（下の「`main.py` の台本から動画を作る」）。

全体の流れ（`main.py` は PPTX まで。MP4 は `python -m shorts` が別に作ります）:

```
python main.py --theme "…"（または --demo）
  ├─ output/scripts/<テーマ>_<日付>_shorts.md   Shorts 台本（Markdown の表）
  │     ├─ main.py が続けて作る ──────────→ output/slides/<テーマ>_<日付>_shorts.pptx（9:16 のスライド）
  │     └─ python -m shorts make-latest ──→ output/shorts/<テーマ>_<日付>_shorts.json（変換した台本）
  │                                          output/shorts/<日付>_<テーマ>.mp4 / .png / .txt（縦動画）
  └─ output/review/…                           監修チェックリスト
```

**自動投稿はしません。** できた動画は必ず監修者（医師）が確認し、そのあと人の手でアップロードします。

```bash
python -m shorts check shorts/sample/channel_intro.json                       # 台本の検査だけ（数秒）
python -m shorts make  shorts/sample/channel_intro.json --out output/shorts/  # 動画を作る
```

`make` は `output/shorts/` に次の3つを出します（ファイル名は `<日付>_<タイトル>`）。

| ファイル | 中身 |
|---|---|
| `.mp4` | 1080×1920・30fps・H.264（yuv420p）・無音の AAC 音声トラックつき |
| `.png` | サムネイル用の画像（1枚目のシーン） |
| `.txt` | 投稿用テキスト（タイトル案・説明文・ハッシュタグ）。台本の言葉を並べただけで、内容は足していません |

45秒の動画で、生成は30〜40秒ほどです（4コアの環境で計測）。同じ台本からは同じ動画ができます。

### 投稿までの流れ

1. **台本を作る**（下の「台本の書き方」）。`python -m shorts check 台本.json` で長さと文字量を確かめる
2. **`python -m shorts make 台本.json --out output/shorts/`** で動画を作る
3. **監修者が動画を確認する**（内容・表記・免責文）。直すところがあれば台本を直して 2 からやり直す
4. **スマホの YouTube アプリからアップロードする**（`.txt` のタイトルと説明文を貼り付ける）

### `main.py` の台本から動画を作る

`main.py` は Shorts 台本を `output/scripts/<テーマ>_<日付>_shorts.md` に出します
（フックの行、`| 枚数 | 表示秒数 | タイトル | 本文 | ナレーション | 引用元ID |` の表、最終スライドの免責文）。
これを動画用の JSON に変換して、動画にします。`main.py` 自体は動画を作りません。

```bash
python main.py --demo            # 台本を作る（実運用では --theme など）
python -m shorts make-latest     # output/scripts/ の最新の Shorts 台本を変換して、output/shorts/ に動画まで作る

# 変換と動画作成を分けて行う場合（変換した JSON を手で直してから動画にできます）
python -m shorts from-pipeline output/scripts/乳児の便秘_20260529_shorts.md --out output/shorts/乳児の便秘.json
python -m shorts make output/shorts/乳児の便秘.json --out output/shorts/
```

変換の決まり（`shorts/from_pipeline.py`）:

- **文言は変えません・足しません・削りません。** 行うのは「句読点の位置で行を分ける」「長いシーンを分ける」だけです。
  変換のあと、元の台本の文がすべて残っているかを確かめ、欠けていれば止まります。
- フックの行が先頭のシーン、表の1行が1シーンになります（タイトル → 見出し、本文 → 本文の行）。
- 動画は無音なので、**ナレーションの文も画面に出します**。画面に出したくないときは `--narration notes`
  （JSON の `narration` に残すだけ）を付けます。
- 表示秒数は台本の値ではなく、文字数から決め直します（台本の秒数は声で読む前提のため）。元の値は JSON の `source` に残ります。
- **60秒を超える台本はエラー**にして、どの行が長いかを長い順に示します。内容は自動では削らないので、監修者が台本を直してください。
- シーンの種類: 緊急・すぐ受診・受診の目安などの語（`WARNING_WORDS` / `EMERGENCY_SYMPTOM_WORDS`）があれば `warning`、
  「まとめ」「チャンネル登録」などは `cta`、手がかりが無ければ先頭が `hook`・末尾が `cta`・その他は `point`。
- 監修表記は `config/settings.yaml` の `reviewer.display`、免責文は台本の最終スライドの文（無ければ既定の文）を使います。
- 「想定尺：50秒」のようなメモ書きの行は画面に出さず、変換時に「メモ」として表示します。

### 台本の書き方

```json
{
  "title": "動画のタイトル",
  "supervisor": "監修: toto先生（小児科医）",
  "hashtags": ["子育て"],
  "scenes": [
    {"kind": "hook", "heading": "短い見出し", "lines": ["本文1行", "本文2行"], "seconds": 5},
    {"kind": "warning", "heading": "注意してほしいこと", "lines": ["本文"]}
  ],
  "disclaimer": "本コンテンツは一般的情報提供です。診断・治療は必ず医療機関にご相談ください。"
}
```

| 項目 | 説明 |
|---|---|
| `title` | 必須。ファイル名と投稿用テキストに使います（100文字まで） |
| `supervisor` | 監修表記。画面の左上に常に出ます。省略すると `config/settings.yaml` の `reviewer.display` |
| `scenes[].heading` | 必須。シーンの見出し |
| `scenes[].lines` | 本文。1要素が1つのまとまりで、順に現れます |
| `scenes[].kind` | `hook` / `point`（省略時）/ `warning`（色を変えて目立たせる）/ `cta` / `disclaimer` |
| `scenes[].seconds` | 表示秒数。省略すると文字数から決めます（1秒あたり6文字 + 1秒、最短2.5秒・最長8秒） |
| `disclaimer` | 免責文。省略すると既定の文。**最後に免責文のシーンが必ず入ります**（最後のシーンを自分で `kind: disclaimer` にした場合はそれを使います） |
| `hashtags` | 任意。`#Shorts` は自動で付きます |

決まりごと:

- **合計が60秒を超える台本はエラー**になります（免責文のシーンを含む。超えた分を黙って切ることはしません）。
- 長い行は自動で折り返し、収まらなければ文字を小さくします。それでも収まらないときは、
  どのシーンが長すぎるかを示してエラーにします。折り返しの位置を自分で決めたいときは、`lines` を分けてください。
- 絵文字は使えません（フォントに無いためエラーになります）。
- 配色は `config/settings.yaml` の `design`（`primary_color` / `secondary_color` / `accent_color`）を使います。
- 読む速さの目安（1秒あたり6文字）は仮の値です。`shorts/script.py` の `CHARS_PER_SECOND` で変えられます。

### 動かすのに必要なもの

- `node` と Playwright（Chromium）: 画面を1フレームずつ画像にするのに使います
- `ffmpeg`: 画像を MP4 にまとめます
- 日本語フォント IPAGothic（Ubuntu なら `apt install fonts-ipafont-gothic`）

テスト: `python -m pytest tests/test_shorts.py tests/test_shorts_pipeline.py -q`

---

# 🪙 ポイ活カンパニー（`python -m poikatsu`）

複数のAIエージェントが「会社」のように連動し、毎朝ポイ活の段取りを済ませて
**「今日やる案件・最短ルート」を1通の朝報にまとめる**仕組みです。

```
社長 CEO ─┬─ リサーチ部   定番タスク・案内メール・公開RSSから案件を集める
          ├─ 分析部       種類・所要時間・円換算を見積もる（Claude）
          ├─ 法務部       自動化してよいかを判定（コード固定。AIは覆せない）
          ├─ 経営企画部   1日の時間予算の中で、時間単価の高い順に選ぶ
          ├─ 実行部       許可済みの案件だけ自動実行、それ以外は本人用ルートへ
          └─ 経理部       実績を台帳に記録し、翌日の選定にフィードバック
```

## 何が自動で、何が本人か

| | 担当 |
|---|---|
| 案件探し・メール仕分け・優先順位づけ・締切管理・実績集計・朝報配信 | **AI（全自動）** |
| 医師向けポータル（m3.com / 日経メディカル / CareNet / MedPeer）での閲覧・回答・クリック | **本人**（朝報のリンクをタップ） |
| アンケート・クイズ・記事/動画の視聴 | **本人** |
| カード発行・口座開設・購入が絡む案件 | **本人判断待ち**に分離 |
| 規約で自動操作が明示的に許可されているサイトの単純タスク | AI（設定で許可した場合のみ） |

医師向けポータルのポイントは、製薬企業などが「医師本人が読んだ・答えた」ことに
払っている対価です。AIによる代行は規約違反や不正受給にあたりうるうえ、
アカウント停止は医師としての信用にも関わるため、**このシステムは代行しません**。
代わりに「探す・選ぶ・並べる」をすべて引き受け、本人の作業を1日10〜15分のタップに圧縮します。

### 規約調査の結果（2026-11）

主要ポイントサイト17件と医師向けポータル4件を調べた範囲では、**自動操作を明示的に許可しているサイトも、
会員が自分のポイント獲得に使える公式APIも見つかりませんでした**。そのため自動実行プログラムは同梱していません。

| 判定 | サイト |
|---|---|
| 自動化・bot・プログラム利用を名指しで禁止 | ポイントタウン、ECナビ、楽天（会員規約・ポイントモール）、ワラウ |
| 関連サービスやFAQで禁止 | Vポイント（モール）、リサーチパネル、ハピタス |
| 「不正・想定外の手段」の包括禁止のみ | モッピー、げん玉、ニフティポイントクラブ、dポイントクラブ、PayPay、マクロミル、infoQ |
| 規約本文に当たれず | ポイントインカム、ちょびリッチ、Powl |
| 第三者利用・代行・共有を禁止 | m3.com、日経メディカル、CareNet、MedPeer |

> この表は公式ドメインの検索結果の抜粋に基づくもので、規約ページ本文は直接読めていません（調査環境から
> 各サイトに接続できなかったため）。条文の正確な文言は各サイトの規約で確認してください。
> 違反時の扱いは多くのサイトで「全ポイント失効・退会」です。

## 使い方

```bash
python -m poikatsu run --demo     # サンプル案件で流れを確認
python -m poikatsu run            # 今日の朝報（output/poikatsu/ に md と html）
python -m poikatsu done all       # 今日のルートを完了として記録（ID指定も可）
python -m poikatsu stats          # 今月の実績
```

- 設定は `config/poikatsu.yaml`（サイト・定番タスク・1日の時間予算）。**ポイント数や円換算は仮の値**なので実態に合わせて直してください。
- `.env` に `POIKATSU_IMAP_*` を入れると、ポータルからの案内メール（アンケート依頼など）を読み取り専用で拾います。`POIKATSU_SMTP_*` を入れると朝報がメールで届きます。
- 「ポイント付与」メールが届くと経理部が実績として自動で記帳し、同じサイト・同額の未完了案件を完了にします（`done` の手入力は不要）。
- `min_yen_per_minute`（既定3円/分）未満の案件はルートから外します。
- `ANTHROPIC_API_KEY` が無くてもルールベースで動きます。

## 毎朝自動で動かす

`.github/workflows/poikatsu-daily.yml` が毎朝6:07（日本時間）に実行します。
このファイルがデフォルトブランチに入ると有効になります。リポジトリの
Settings → Secrets and variables → Actions に、`.env.example` の `POIKATSU_*` と
`ANTHROPIC_API_KEY` を同名で登録してください。

> GitHub Actions 上では台帳をキャッシュで持ち回るため、`done` の記録は手元のPCの台帳とは別になります。
> 実績まで一元管理したい場合は、手元のPCで cron / タスクスケジューラから `python -m poikatsu run` を動かしてください。

---

# 🃏 ポケカ事業の自動化（`python -m pokeca`）

買取表 → 推奨仕入れ値 → 在庫 → PSA鑑定 → 売り先選定 を1つの台帳でつなぎます。
設定は `config/pokeca.yaml`（**為替・鑑定料・送料・税率・グレード確率はすべて仮の値**）。

```bash
python -m pokeca prices import 買取表.csv       # 列: shop,set_code,number,name,grade,price
python -m pokeca recommend --out 推奨仕入れ.csv # 各カードの推奨仕入れ上限
python -m pokeca stock add sv2a 201/165 "カード名" 15000 --from 店名
python -m pokeca psa-export --out 依頼.csv --mark 注文番号   # 鑑定に出す一覧。鑑定中にして費用を按分
python -m pokeca stock set 1 --status 返却済 --grade PSA10 --cert 12345678
python -m pokeca sell-plan                      # 在庫ごとの最高値の買取店と利益
```

推奨仕入れ上限 = (期待売値 − 1枚あたり費用) ÷ (1 + 目標利益率)。
期待売値は「グレード確率 × そのグレードの最高買取」の合計、費用は鑑定料・往復送料・輸入時の税・諸経費です。
`pokeca/sample/prices.csv` は動作確認用の架空データです。

## 在庫・入荷予定リストを出す（`python -m pokeca stock-lists`）

在庫の一覧から、社内用（買取の最高値つき）・公開用（価格なし）・海外向け（ドル建て）の 3 種を 1 回で出す。
出力には在庫と買取価格が入るので、リポジトリの外に書く（既定 `~/pokeca-lists`）。

```bash
python -m pokeca stock-lists --stock 在庫管理.xlsx                 # 設定値のとおりに出す
python -m pokeca stock-lists --stock 在庫管理.xlsx --haircut 0.05  # 手残りを国内最高値の 5% 引きにして出す
```

海外向けの価格は、**海外に売ったときの手残りが、国内買取の最高値 ×(1 − 引く割合) になる額**。

    提示価格(ドル) = (最高値 ×(1 − haircut_rate) + fixed_cost_jpy) ÷ (1 − fee_rate) ÷ 為替   → round_usd の単位に切り上げ

| 設定（`config/pokeca.yaml` の `stock_export`） | 実行時の指定 | 意味 |
|---|---|---|
| `haircut_rate` | `--haircut` | 国内最高値から引く割合。0 なら手残りが最高値と同じ。既定は 0（仮の値。オーナーが決める） |
| `fee_rate` | `--fee-rate` | 受け取り時に率で引かれる費用（受取手数料・両替の目減りなど）。既定は 0（仮の値。まだ見込んでいない） |
| `fixed_cost_jpy` | `--fixed-cost` | 売り手が負担する 1 枚あたりの固定費（円。送料・保険の按分など）。既定は 0（仮の値） |
| `usd_jpy` | `--usd-jpy` | 為替（円/ドル）。空なら設定ファイルの一番上の `usd_jpy` |
| `round_usd` | | 切り上げる単位（ドル） |

- 社内用の右端に「海外向けの価格(USD)」「海外の手残り(円)」「最高値との差(円)」が出る。切り上げなので、手残りが目標を下回ることはない。
- 買取の最高値が取れない行は、価格も手残りも空欄のまま（「照合」の列に理由）。推測で埋めない。
- 社内用の「照合」の列の読み方（迷うときは当てない作り）:

  | 「照合」の列 | 意味 |
  |---|---|
  | 照合済 | 型番とカード名が買取表と合った |
  | 照合済(型番の先頭 2 区切りで照合) | 「110/076/M6/B」と「110/076」のように、片方だけ後ろに弾の記号が付いていた |
  | 照合済(型番なし・カード名から照合。要確認) | 型番が空で、買取表の中でそのカード名が 1 通り（型番が 1 つ）だった。別の版でないか、人が確かめる |
  | 未照合(型番なし・候補が複数: …) | 同じ名前のカードが買取表に 2 通り以上ある。候補の型番が出るので、在庫に型番を入れると照合できる |
  | 未照合(型番の候補が複数: …) | 在庫は「110/076」で、買取表に後ろの違う長い型番が 2 通り以上ある |
  | 未照合(型番なし・レアリティが買取表と違う) | 名前は 1 通りだが、在庫のレアリティ表記が買取表と食い違う |
  | 未照合(型番なし・買取表に同じ名前が無い) / 未照合(買取表に無い) | 買取表に無い |
  | 価格なし(…) | カードは決まったが、そのグレードの買取が無い |

- 型番の表記ゆれ（全角、空白、区切り文字、ゼロ詰め）は、在庫の側も買取表の側も同じ関数（`pokeca/core.py` の
  `normalize_number` と `number_match_key`）で吸収する。買取表を読む側も、区切りの多い型番（4 区切りまで）を落とさない。
  カード名は `card_key` と同じ正規化（全角半角、空白、記号、レアリティ表記、括弧書き）で比べる。
- 古い上乗せ率（`markup_rate`、`--markup`）は使わなくなった。指定しても価格には効かず、実行時にその旨を表示する。
- 費用の既定値はどれも 0 で、実際の手数料や送料は入っていない。決済と発送の方法が決まったら、設定に入れる。

## 帳簿から仕入れ単価を拾う（`python -m pokeca shiire-lookup`）

帳簿の仕入れ行（CSV）から、品名で仕入れ単価を探して Excel に出す。帳簿と結果はリポジトリの外に置く。

```bash
python -m pokeca shiire-lookup --ledger 仕入れ行.csv --items 品目.txt                 # 候補が複数なら高いほう
python -m pokeca shiire-lookup --ledger 仕入れ行.csv --items 品目.txt --pick newest   # 新しい仕入れから 1 枚ずつ
python -m pokeca shiire-lookup --ledger pokeca/sample/shiire.csv --items pokeca/sample/shiire_items.txt   # 作り物で試す
```

- 仕入れ行の列は `date,name,amount,place,zaiko`（`zaiko` は売却・提出のメモ欄）。列名が違うときは `--col-name 品名` のように渡す。
  数量の列（`qty`）があれば行の数量として読む。金額が行の合計なら `--amount-total` を付ける。
- 品目の一覧は、CSV（「品名」「枚数」）か、1 行 1 品目のテキスト（行末の `×2` が枚数。タブより後ろは読まない）。
- 出力は `~/pokeca-lists/仕入れ単価の照合.xlsx`（`--out` で変更。毎回同じ名前で上書き）。
  列: 探した品名、枚目、仕入れ単価、仕入日、購入場所、確からしさ（一致 / おそらく / 不明）、帳簿の出どころ、候補の数、メモ。
- 全角/半角、空白、中黒、ひらがな/カタカナ、`Lv.32`、`＆`、先頭の `★`、末尾の長音の違いは同じものとして扱う。
  箱・パック・デッキ・セットは区別し、種別の違う行は候補にしない。
- メモ欄に「売却」「売」「販売済」がある行は除く。「アメリカ」「提出」など鑑定に出しただけの行は残し、メモに印を付ける
  （語の一覧は `config/pokeca.yaml` の `shiire_lookup`）。
- 「おそらく」と「要確認」の行は色が付く。そのまま使わず、帳簿の元の行を見て確かめる。
- Excel の帳簿そのものは読まない。帳簿から仕入れ行を CSV に書き出して渡す。本物の帳簿ではまだ通していない。

## 買取表を取得できる店（`python -m pokeca prices fetch`）

公開されている買取表のページを読むだけで、ログインはしません。アクセスは 1.5 秒間隔、1店 100 ページまで
（`--max-pages` で絞れます）。`--shop 店名` で店を絞れます。カード番号が読めない行、BOX・パック、
ポケモンカード以外は保存しません。

| 店（`--shop` の名前） | 読むページ | 取れるもの |
|---|---|---|
| シンソク | `shinsoku-tcg.com/yuso-kaitori` | 郵送買取。PSA 鑑定品と未鑑定 |
| トレカラウンジ | `kaitori.toreca-lounge.com/products/pokemon/single` | 郵送買取。PSA10・PSA9・未鑑定（グレードごとに取得） |
| トレカクラブ | `torecaclub.com/pokemon/psa10/` | 郵送買取。PSA10 のみ（ランク会員の上乗せ前の価格） |
| トレカバンク | `store.torecabank.com/kaitori_list` と `/mail_buy_list` | 店頭と郵送。保存時の店名は「トレカバンク店頭」「トレカバンク郵送」。掲載はほぼ PSA10 |

対応できなかった店（2026-11-27 に確認）:

- **Clove Base**（`base.clove.jp`）: `robots.txt` も買取価格のページも、プログラムからのアクセスには
  ボット判定の画面（HTTP 429）が返り、中身を読めません。判定を回避する方法は取りません。
- **トレカバース**（`www.torecabirth.jp`）: `/page/pk_purchase` は無くなっており（404）、買取表は別サイト
  `toreca-birth.com` に移ったと案内されています。そのサイトは未確認で、取得プログラムはありません。

---

## 写真からカードを読み取り、PSA10 の成約と並べる（`python -m pokeca photo`）

ショーケースや机に並べたカードの写真から、カードを 1 枚ずつ一覧にし、PSA10 の直近の成約（日付と金額）を横に並べる。

```bash
python -m pokeca photo read 写真1.jpg 写真2.jpg     # 写真 → カードの一覧（.env の ANTHROPIC_API_KEY を使う）
python -m pokeca photo match 写真1.jpg 写真2.jpg    # 1枚ずつ画像検索にかけて番号を補う（GOOGLE_VISION_API_KEY）
python -m pokeca photo sales                        # 各カードの PSA10 の成約を取得（SCRYDEX_API_KEY, SCRYDEX_TEAM_ID）
python -m pokeca photo report                       # 一覧を書き直すだけ
```

結果は `data/pokeca_photo/` に出る（他店の値札が入るので、リポジトリには入れない）。

| ファイル | 中身 |
|---|---|
| `一覧.html` | スマホで見る用。写真ごとに、カード・値札・PSA10 の成約 |
| `カード一覧.csv` | 1 枚 1 行。名前・番号・世代・特徴・値札・直近の成約・検索語 |
| `PSA10成約.csv` | 成約 1 件 1 行（日付・金額・通貨・円換算） |
| `cards.json` / `sales.json` | 元データ。読み違いは `cards.json` を直して `photo report` |

- **読み取り**: 写真全体だと 1 枚が小さく番号や値札の桁が読めないので、行ごとに 4 枚ずつ切って拡大してから読ませる。
  読めなかった項目は空欄のままにし、自信の低い行は一覧で色を付ける。写真は大きいほど番号まで読める。
- **画像検索での補完**: 番号が読めない解像度でも、Google レンズのように絵柄で探せば特定できる。
  カードを 1 枚ずつ切り抜いて Google Cloud Vision API（ウェブ検出）にかけ、一致したページの題名に
  2 件以上出てきた番号を採用する。写真から読めた番号があるときは上書きしない。呼び出しは未実施。
- **成約の取得元**: Scrydex の公式 API（eBay などの海外の成約、主にドル建て）。
  スニーカーダンク・メルカリ・magi は規約で自動取得を禁じているので使わない。国内の成約を規約の範囲で自動取得できる先は見つかっていない。
- **スニダンの成約を見たいとき**: 一覧の各カードに Komp TCG（スニダンの成約も載せている無料の相場サイト）の検索リンクを付けてある。
  スニダンも Komp も規約で機械での取得を禁じているので（2026-12 に両方の規約の原文を確認）、プログラムからは読まず、人がリンクを開いて見る。
- **カードの照合**: 同じ名前のカードは何種類もあるので、番号（無ければ名前と HP）で 1 つに絞れたときだけ成約を取る。
  絞れなかったカードは候補を `sales.json` に残すので、正しい候補の `id` を `cards.json` のそのカードに `"source_id"` として書き足して取り直す。
- **まだ確かめていないこと（2026-12）**: Claude の API キーと Scrydex のキーがこの環境に無いため、どちらも実際の呼び出しは未実施。
  Scrydex の項目名は検索結果の要約から組み立てたもので、公式ドキュメントとの照合もまだ（`pokeca/photo/sales.py` の冒頭に書いてある）。

## 世界の占い（`products/uranai-app/`）

世界各地の占い45種を成り立ちと一緒に選べて、結果を AI が読み解くスマホ向けアプリ。22種はその場で占え、23種は図鑑として読める。
計算と抽選はコード、読み解きだけ AI という作り。**まだ公開していない**（Cloudflare のアカウントと API キーの登録が必要）。
くわしくは `products/uranai-app/README.md`。
