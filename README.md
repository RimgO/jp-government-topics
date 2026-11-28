# jp-government-topics

内閣府・内閣官房の公式ページにある**地域未来交付金**の情報を毎日確認し、ダッシュボード（GitHub Pages）に反映するリポジトリです。

## 仕組み

1. GitHub Actions（`.github/workflows/daily-update.yml`）が毎日 07:17 JST に動きます。手動実行（Run workflow）もできます。
2. `scripts/update.py` が `config/sources.json` の監視対象を取得し、前回までの記録（`state/snapshots.json`）と比べます。
3. 新しい掲載を `docs/data/updates.json` の先頭に追加し、確認日と要約を `docs/data/status.json` に書いてコミットします。
4. `docs/` を GitHub Pages で公開します。`docs/index.html` が `docs/data/*.json` を読んで描画します。

## 何を検知するか

| kind | 対象 | 新規とみなす条件 |
|---|---|---|
| `feed` | 地方創生サイトの新着情報XML（2本） | 記録にない項目。キーワード（地域未来／交付金／地域再生計画／伴走支援）を含むものだけ残す |
| `page` | 交付金トップ、各類型、地域再生計画の認定申請、説明会資料、内閣官房の地域未来戦略本部 | 記録にないリンク（URLとリンク文字列の組） |
| `file` | 制度概要・制度要綱・交付要綱のPDF | URLが同じまま `Last-Modified` か `Content-Length` が変わった |
| `plans` | 内閣官房「地域未来戦略に関する3類型の計画一覧」 | 表に増えた計画（タイプA・B・C）。`docs/data/plans.json` に追加日つきで記録 |

- 初めて見るページは基準を記録するだけで、新規扱いにしません。新着情報XMLだけは、`status.json` の確認日より後の日付の項目を初回から拾います。
- 本文の文言だけが変わった場合は検知しません。
- 取得に失敗した監視対象は `status.json` の `errors` に入り、ダッシュボードの上部に表示されます。すべて失敗した場合はワークフローが失敗します。

## 計画マップ（`docs/plans.html`）

タイプB（地域産業クラスター計画）・タイプC（地場産業成長プラン）・タイプA（戦略産業クラスター計画）を、次の4つの見方で表示します。種別、検索語句、追加時期で絞り込めます。

- マトリックス：都道府県 × ジャンルの件数
- ネットワーク図：自治体（都道府県・市区町村）とジャンルのつながり
- 連携候補：同じジャンルで複数の都道府県が計画を出しているものと、複数の都道府県の計画に登場する企業。呼びかけ文の下書きをコピーできます
- 一覧：計画・概要資料・企業リストへのリンク

ジャンルは `docs/data/genres.json` の正規表現で、分野・品目・計画名から自動で付けます。分類を変えたいときはこのファイルを直してください。

企業・団体名は、各計画の「企業リスト」PDFの表から `scripts/extract_companies.py`（pdfplumber を使用）が読み取り、`docs/data/companies.json` に保存します。毎日の実行では、新しく追加された計画と、PDFが差し替えられた計画だけを取得し直します。法人番号（ない場合は表記をならした社名）が同じものを同一の企業として扱い、複数の都道府県の計画に登場する企業をネットワーク図と「同じ企業が関わる地域」の表に出します。

## 自動では変わらないデータ

`docs/data/saitaku.json`（採択結果）、`budget.json`（予算額）、`watch.json`（今後の注目点）は手で更新します。新しい採択結果や予算資料が検知されたら、これらを直してください。

## 初回設定

1. Settings → Pages で、Source を「Deploy from a branch」、Branch を `main`、フォルダを `/docs` にします。
2. Settings → Actions → General → Workflow permissions が「Read and write permissions」になっていることを確認します。
3. Actions タブから「Daily update」を手動で1回実行し、官公庁サイトを取得できるか確認します。

## ローカルでの実行

```
python -m unittest discover -s tests -v
python scripts/update.py
python -m http.server -d docs 8000
```

Python 3.9 以降。`update.py` とテストは追加パッケージ不要、`extract_companies.py` だけ `pip install pdfplumber` が必要です。

## 監視対象を増やす

`config/sources.json` に1行足します。`page` はダッシュボードの「毎日確認するページ」（`docs/data/pages.json`）の `id` です。

## 出典

内閣府地方創生推進事務局（chisou.go.jp）、内閣官房地域未来戦略本部事務局（cas.go.jp）の各ページ。令和9年度概算要求の額のみ民間記事による二次情報です。
