---
title: Codex に作業を依頼する
slug: /user/workflows
sidebar_position: 3
description: Figma Design の読み取り、デザイン候補の選択、変更の監視と作業結果の確認方法です。
---

## 対象と許可する操作を指定する {#scope-and-targets}

Design タブで **Figma Flow** を開き、対象のレイヤーを選びます。Codex への依頼にはファイル、ページ、読み取りまたは変更の範囲を含めます。複数の Design ファイルを開いている場合、Codex はタブごとの接続を確認し、該当するファイルを選びます。同じファイル内の作業は順番に処理されます。

| 目的 | Codex への依頼例 |
| --- | --- |
| 選択中のレイヤーを確認する | 「オンボーディングファイルのログインページで、選択中のボタン 1 つの位置と大きさを読み取ってください。キャンバスは変更せず、実際の読み取り結果を教えてください。」 |
| 方向性が決まった画面を制作する | 「このデザインシステムで予約確認画面を 1 案作ってください。対象の Design ファイルとページを先に確認し、完成したフレームと対応する画面仕様を見せてください。」 |
| 複数の方向性を比較する | 「同じ要件で予約確認画面を 2 案作って比較してください。レビュー画面と候補 ID を見せてください。私が 1 案を選んだら、制作の準備を進めてください。」 |
| デザインからアセットを書き出す | 「このページで選択したカードだけを PNG に書き出してください。ファイルごとの寸法と書き出し結果を確認してください。アプリの画像は比較結果を見てから置き換える対象を選びます。」 |

方向性が明確なら 1 案で進めます。比較を依頼すると、Codex は現在の候補を提示し、選択を待ちます。作業中に変更の範囲を広げる場合は、新しい対象を指定してください。Figma ファイルの権限は引き続き適用されます。[アセット交換の詳しい手順](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/asset-exchange.md)

## 現在のページの変更を監視する {#watch-live-changes}

> 開いている Design ページの変更を監視してください。変更されたプロパティの現在値を読み取り、グラフのプレビューを見せてください。今の Codex の会話にも通知してください。ローカルファイルへの反映は別に依頼します。

監視中は対象ページ、プラグインパネル、ローカルサーバー、監視プロセスを起動した状態にします。イベントには、変更されたノードとプロパティ名が記録されます。現在値は署名付きの読み取り作業で改めて確認します。Codex の会話への通知を依頼すると、変更件数、所定のプロパティ名、ローカル受領記録のパスがキューに入ります。`queued` はキューで通知を受け付けた状態です。

接続が切れたりページが変わったりすると、イベントを受信できない区間が生じることがあります。現在値を読み直してプレビューを確認してください。監視を終えるときは Codex に停止を依頼し、状態が `stopped` になることを確認します。[変更監視の仕様](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/live-change-sync/spec.md)

## 作業結果と受領記録を確認する {#check-results-and-receipts}

Codex に**作業 ID、最終状態、実際の読み取りファイルの確認結果**を尋ねます。受付直後は実行結果がまだありません。アセットの作業では項目ごとの状態も確認します。デザインの承認と Web との一致は、該当する案と計測結果を見て別途判断します。

Web 画面を Figma に取り込んだ後は、適用時の受領記録 `layout_drifts` に `reason` が残っていないか確認し、実際の `read` 結果で `inspect-flow --require-text-geometry` を実行してテキストの重なり・整列ずれ・はみ出しを点検します。[生成時のテキスト配置の確認手順](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#generation-text-layout)

:::caution
キャンバスへの書き込みが `uncertain` の場合は、再実行する前に現在のページを読み取り、反映された内容を確認します。該当する受領記録と作業 ID を残してください。
:::

## マルチデバイス実装比較とスタジオ (v2.0) {#multi-device-verify}

iOS Simulator、Android Emulator、ループバック WebView CDP の実行結果を Figma Design フレームと直接照合するには、`figma_feature.py route "device farm"` または `"design device diff"` で手順を確認します。承認ハッシュでマトリックス実行を固定したうえで、3階層比較（トークン色差 CIEDE2000・フォント・タッチターゲット／キーボード遮蔽・OS クローム除外 SSIM）、非破壊キャンバスオーバーレイ（`[Figma Flow · Device Verify]`）、リリース署名レシートを生成できます。[マルチデバイス検証ガイド](https://github.com/jonsoku-dev/figma-flow/blob/main/docs/guide.md#device-design-verify) · [仕様とグラフ](https://github.com/jonsoku-dev/figma-flow/blob/main/specs/device-design-verify/spec.md)
