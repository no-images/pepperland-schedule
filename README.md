# pepperland-schedule

PEPPERLAND（岡山のライブハウス）のライブスケジュールページ。
Googleカレンダー「PEPPERLAND LIVE SCHEDULE」を元データとして、静的HTMLを自動生成し GitHub Pages で公開する。

## 仕組み

- `.github/workflows/build.yml` が15分ごとに `scripts/generate.py` を実行し、生成物を `gh-pages` ブランチへ公開する。
- 生成に失敗した場合はワークフローが失敗し、前回公開されたページがそのまま残る。
- データ対応（カレンダーの約束事）:
  - タイトル = summary
  - 開始時刻 = OPEN、終了時刻 = START
  - 場所（location）= チケット代（U-25・学割などの追記は「｜」の後ろ）
  - 説明文冒頭の画像タグのURL = その公演のフライヤー（日付から組み立てない。1日2公演でも各公演のタグが正）
  - 説明文の残り = 出演者・詳細の自由文
- 公開物: 月別ページ（`YYYY/MM/`）、公演詳細ページ（`event/<slug>/`、OGP画像=フライヤー）、タグ除去済みの購読用フィード（`feed.ics`）、検索索引（`search.json`）、sitemap / robots。

## ローカルでの生成

```sh
pip install Pillow
python scripts/generate.py --out out                      # 公開iCalフィードから
python scripts/generate.py --out out --source-ics f.ics   # ローカルICSから
python scripts/generate.py --out out --source-json f.json # Calendar API JSONから
```

## 状態

テスト公開中（github.io の仮URL）。本番ドメイン schedule.pepperland.net への切り替えは別途。
