---
title: ローカルで変更を検証する
slug: /dev/local-development
sidebar_position: 3
description: 変更の担当領域と影響を受けるチェックを調べ、Figma Design で実際の結果を確認します。
---

コマンドはリポジトリのルートで実行します。Node のバージョンは `.nvmrc` に合わせます。Python の依存関係はリポジトリ外の仮想環境にインストールします。Figma Flow パネルの npm プロジェクトは `panel-ui/` にあります。[コントリビューションガイド](https://github.com/jonsoku-dev/figma-flow/blob/main/CONTRIBUTING.md)

## 流出チェックのフックと基本チェック {#publish-guard-and-checks}

```sh
git config core.hooksPath .githooks
python3 -B tools/publish_guard.py tree
python3 -B tools/maintenance.py check
```

最初のコマンドで、コミットとプッシュの前に流出チェックを実行するフックを有効にします。残りの二つは、追跡ファイルの個人パス・トークン・内部記録パスとコードの境界を検査します。

## パネルをビルドし、隔離した環境でテストする {#build-and-isolated-tests}

パネルのソースを変更した場合は生成物を作り直し、ソースと合わせて差分を確認します。

```sh
npm --prefix panel-ui ci --ignore-scripts
npm --prefix panel-ui run build
git diff -- figma-bridge/assets
```

仮想環境で必要な Python テストと Node の契約テストを実行します。`test_env.py` はコマンドごとに一時 XDG 設定を用意します。リポジトリのルートで実行し、シェルのエイリアスの影響を避けるため `command grep` や仮想環境の `python3 -B` を明示的に使ってください。

```sh
python -m pip install -r requirements-optional.txt
python3 -B tools/test_env.py python3 -B -m unittest discover -s tests
python3 -B tools/test_env.py python3 -B tools/graph_governance.py test-other-suites
```

パネルのグラフ、実装、検証ポリシーを変更した場合は、`python3 -B tools/graph_governance.py verify --base origin/main` のように比較対象を指定して一括チェックを実行します。`origin/main` は実際に基準とするコミットやブランチに置き換えます。[保守時の検証手順](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/maintenance-verification.md)

## 実際の Figma で受け入れ条件を確認する {#verify-in-figma}

1. テスト専用の Design ファイルとワークスペースを使います。候補バージョンと、Figma が読み込んだ実装、世代を確認します。
2. Computer Use とフックを無効にした標準の利用条件で操作します。パネルは実際の表示、テーマ、キーボード操作、エラー時の状態を確認します。Figma の作業は実行結果のノード値と照合します。
3. 静的チェック、自動テスト、ブラウザーでの観察、Figma Desktop での観察をそれぞれ記録します。任意のテストで実データが不足した場合は理由を記録し、判定後に今回の検証が作成した一時ファイルを片付けます。
