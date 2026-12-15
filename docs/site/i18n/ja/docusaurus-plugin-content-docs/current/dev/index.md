---
title: 開発者ガイド
slug: /dev
sidebar_position: 1
description: Figma Flow のコード構成、ローカル検証、リリース、文書の自動取得について説明します。
---

Figma Flow の変更は、実際の Figma Design での利用場面と、正本となるグラフの受け入れ条件に結び付けます。初めて変更する機能では、リポジトリの[製品方針](https://github.com/jonsoku-dev/figma-flow/blob/main/CONSTITUTION.md)と[機能仕様一覧](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/README.md)で該当する仕様を探します。

- [構成と実行範囲](./architecture.md)で Codex、ローカルリレー、Figma ホスト、グラフの役割を確認します。
- [ローカルで変更を検証する](./local-development.md)で影響範囲の分析、ビルド、実行による検証を始めます。
- [リリースの準備と配布物の検証](./release.md)で候補 ZIP の出所と、実際にインストールされたバージョンを確認します。
- [AI ツールに文書を渡す](./llm-access.md)で言語別の文書インデックスと全文を探します。
