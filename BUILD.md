# ビルドツールの使い方

## ローカルで作る

Python 3.12 の仮想環境で、リポジトリ直下から実行します。既定の素材は fetch_plex.py に記載した版です。

```sh
python -m pip install -r requirements.txt
python fetch_plex.py
python build_all.py --family "Compl Sans JP Condensed" --prefix ComplSansJP-Condensed
```

素材は sources、生成した8ウェイトの TTF は build に入ります。字形を調整するには次のコマンドで demo.html を作り、ブラウザで開きます。書き出した params.json をリポジトリ直下に置き、最後のビルドコマンドを再実行してください。

```sh
python demo.py --jp sources/IBMPlexSansJP-Regular.ttf --latin sources/IBMPlexSansCondensed-Regular.ttf --params params.json
```

## GitHub Actions で配布する

Actions では JP・Condensed・SC の各パッケージの最新安定版を取得します。使用した版は配布 ZIP 内の sources.json に記録されます。

- 試作するには、Actions → Build fonts → Run workflow を選び、タグを空欄にして実行します。生成物は Artifacts の fonts から取得できます。
- リリースの下書きを作るには、main を選び、未使用のタグ（例 v1.000）を指定して実行します。次のようにタグをプッシュしても下書きができます。

```sh
git tag v1.000
git push origin v1.000
```

自動公開は既定で無効です。有効にする場合は Settings → Secrets and variables → Actions → Variables に次のリポジトリ変数を登録します。

```text
PLEX_AUTO_RELEASE=true
```

毎日、日本時間の午前6時17分に更新を確認します。初回は v1.000、以後は素材の版が上がった場合に限り、検査に合格した版を自動採番して公開します。下書きが残っている場合は停止します。比較に使うため、リリース本文の素材の版一覧は残してください。

公開リポジトリで60日間活動がないと、GitHub が定期実行を無効にします。その場合は Actions から [ワークフローを再度有効にします](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)。
