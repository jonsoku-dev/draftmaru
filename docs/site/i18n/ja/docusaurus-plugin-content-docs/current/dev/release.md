---
title: リリースの準備と配布物の検証
slug: /dev/release
sidebar_position: 4
description: バージョンの正本、リリース ZIP とチェックサム、実際のインストールを検証する手順です。
---

公開権限を持つメンテナーが、候補バージョンの Git コミット、アーカイブ、インストール後の実行環境を順に確認します。正式な手順は[開発とリリース](https://github.com/jonsoku-dev/figma-flow/blob/main/CONTRIBUTING.md)を参照してください。

1. ルートの `plugin.json` にバージョンを設定し、`python3 -B tools/plugin_manifest.py --write` で Codex 用のマニフェストを生成します。README のインストールタグと CHANGELOG の項目を照合します。
2. 候補ツリーで影響を受けるチェックと新規インストールを検証します。
3. チェックを通過した `main` のコミットに注釈付きタグを付けます。`tools/release_archive.py` で対応するリリース ZIP と SHA-256 チェックサムをリポジトリの外に生成します。[コントリビューションガイド](https://github.com/jonsoku-dev/figma-flow/blob/main/CONTRIBUTING.md#버전과-github-release)
4. 前の安定版タグとの変更ファイル一覧（`.files`）と統合 diff（`.diff`）を作成します。Git の履歴なしで ZIP を受け取った派生版も、変更内容を読んで選んで反映できます。
5. GitHub Actions の結果を確認します。ZIP・チェックサム・変更一覧・diff を GitHub Release に添付し、ZIP とチェックサムをダウンロードし直してハッシュを確認します。公開済みのタグとファイルは保持し、配布物を変更する場合は新しいバージョンを使います。

## 実際のインストールを確認する {#verify-installed-build}

復元できる旧インストールのコピーとワークスペース全体を保管します。対象環境で置き換えが済んだインストールだけを解除します。Figma の固定登録は、同じ ID とパスで新しいビルドに更新します。

サーバーを新しい `installedPath` から起動し、認証済みの Figma ランタイムが返す `version`、`implementation`、`generation` を候補の値と照合します。最後にレイヤーを 1 つ読み取り、Figma で開いているドキュメントと実際の読み取り値を比べます。[インストールの置き換えと実行環境の確認手順](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#install-replacement)
