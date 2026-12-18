# 開発者ガイド

> Figma Flow のコード構成、ローカル検証、リリース、文書の自動取得について説明します。

Figma Flow の変更は、実際の Figma Design での利用場面と、正本となるグラフの受け入れ条件に結び付けます。初めて変更する機能では、リポジトリの[製品方針](https://github.com/jonsoku-dev/figma-flow/blob/v1.16.14/CONSTITUTION.md)と[機能仕様一覧](https://github.com/jonsoku-dev/figma-flow/blob/v1.16.14/specs/README.md)で該当する仕様を探します。

- [構成と実行範囲](/ja/dev/architecture.md)で Codex、ローカルリレー、Figma ホスト、グラフの役割を確認します。
- [ローカルで変更を検証する](/ja/dev/local-development.md)で影響範囲の分析、ビルド、実行による検証を始めます。
- [リリースの準備と配布物の検証](/ja/dev/release.md)で候補 ZIP の出所と、実際にインストールされたバージョンを確認します。
- [AI ツールに文書を渡す](/ja/dev/llm-access.md)で言語別の文書インデックスと全文を探します。
