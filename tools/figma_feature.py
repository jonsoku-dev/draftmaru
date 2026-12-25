#!/usr/bin/env python3
"""Route feature intent to reviewed next steps; never executes a Figma operation."""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import json
import re
import shlex

from workspace_recipes import design_recipes
import platform_setup
from figma_api_inventory import load, search
from design_intent import requires_figma_first

MEMO = 'skills/draftmaru/references/figma-feature-routes.md'
DOCS = 'https://developers.figma.com/docs/plugins/api/figma/'


def feature(identity, aliases, kind, steps, prerequisites, recipe=None, editor=None):
    return dict(id=identity, aliases=aliases.split('|'), kind=kind, next_steps=steps,
                prerequisites=prerequisites, recipe=recipe, editor=editor)


def sdk(identity, aliases, editor, scope, review_graph=False, workspace_menu=None, requires_file_key=False):
    steps = [
        f'python3 -B tools/figma_sdk_project.py init NEW_SDK_DIR --editor {editor} --recipe {identity}',
        'npm --prefix NEW_SDK_DIR install --ignore-scripts --no-audit --no-fund',
        'python3 -B tools/figma_sdk_project.py check NEW_SDK_DIR',
        'python3 -B tools/figma_sdk_project.py build NEW_SDK_DIR',
    ]
    if review_graph and requires_file_key:
        steps = [
            'python3 -B tools/design_type_review_graph.py --file-key FILE_KEY --page-id PAGE_ID --out .draftmaru/type-review-graph.json',
            f'python3 -B tools/figma_sdk_project.py init NEW_SDK_DIR --editor {editor} --recipe {identity} --review-graph .draftmaru/type-review-graph.json',
            *steps[1:],
        ]
    elif review_graph:
        steps[0] += ' --review-graph GRAPH_JSON --node NODE_ID'
    prerequisites = ['Scope: ' + scope,
        'Use a new directory; review src/code.ts before running anything in Figma.',
        'Initial npm installation needs network or cached packages. Typechecking does not prove runtime support.',
        'Create a separate Figma development plugin, copy its issued ID into manifest.template.json and save as manifest.json.',
        'Import the built manifest in the matching editor/mode, run only with authorized scope, and inspect actual results.']
    if requires_file_key:
        prerequisites.insert(1, 'The recipe requires the explicitly selected file key and existing page ID; its generated graph binds both before compilation.')
    if workspace_menu:
        result = feature(identity, aliases, 'flow-recipe', [
            f'python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key {identity} --title "{identity}" --kind native-edit -- --recipe {identity} --file-key FILE_KEY --page-id PAGE_ID',
            f'python3 -B tools/figma_control.py run --workspace WORKSPACE --key {identity} --operation apply --file-key FILE_KEY --page-id PAGE_ID --expected-revision PREPARED_REVISION',
            'Inspect the saved example receipt in Codex.',
        ], ['Open the registered relay in the authorized Design file and start the local control service.',
            'Scope: ' + scope,
            'Use the current file and page returned by context. Reopen the same plugin if the prepared generation changed.'],
            recipe=identity, editor=editor)
        result['sdk_fallback'] = {'next_steps': steps, 'prerequisites': prerequisites}
        return result
    return feature(identity, aliases, 'sdk-recipe', steps, prerequisites, recipe=identity, editor=editor)


DESIGN_REVIEW = feature('design-review',
    'design review|annotation|annotations|specification board|prototype|프로토타입|주석|화면기획도|화면 기획도|화면 명세|화면설계서',
    'flow', [
        'python3 -B tools/route_design.py --prompt-file BRIEF --work new-ui --exclude LANES --destination figma',
        'Build the design system and shared components before the editable states. Link annotations, the specification board and prototype transitions with return paths on the same Design page.',
        'python3 -B tools/design_actions.py verify-native-review --manifest MANIFEST --readback ACTUAL_FIGMA_READBACK',
        'For combined app development, present the verified version and wait for explicit approval in Codex. Run admit-implementation before app setup or edits.',
    ], ['Follow the resolved scope and draft protocol. Use an authorized Design file and the current review manifest.',
        'Check actual native values and prototype playback. A Smart Animate example cannot verify this flow.'])

OPS_MEMO = 'skills/draftmaru/references/design-ops.md'
OPS_RUN = ['python3 -B tools/design_ops.py check DOCUMENT_JSON',
           'python3 -B tools/design_ops.py run DOCUMENT_JSON --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID --out-dir OUT_DIR']


def ops_steps(group):
    """The canvas path for one kind of layer work: read the operations, then check and run a document."""
    return [f'python3 -B tools/design_ops.py catalog --group {group}', *OPS_RUN]


ROUTES = [
    DESIGN_REVIEW,
    feature('design-ops', 'design ops|design-ops|canvas|canvas edit|canvas editing|draw|edit layers|create screen|create a screen|캔버스|그려|그리기|화면 만들|화면 수정|화면 추가|레이어 수정|레이어 편집|화면 작성|キャンバス', 'flow',
            ['python3 -B tools/design_ops.py look --outline --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID',
             'python3 -B tools/design_patterns.py list',
             *OPS_RUN],
            ['Read ' + OPS_MEMO + ' first: look, decide, theme/kit/pattern, check, run, look at the PNG, revise.',
             'The registered plugin is open on the target page and the control service runs. The plugin does not reopen between documents.',
             'Open each PNG that the run saved. A status of applied proves the values, not the design.']),
    feature('design-system', 'design system|design systems|ui kit|component kit|디자인 시스템|디자인시스템|ui 키트|デザインシステム', 'flow',
            ['python3 -B tools/design_ops.py look --list styles,variables,components --workspace WORKSPACE --file-key FILE_KEY --page-id PAGE_ID',
             'python3 -B tools/design_kit.py list',
             'python3 -B tools/design_kit.py build FAMILY --brand HEX > DOCUMENT_JSON',
             *OPS_RUN],
            ['Reuse the variables, styles and components that the file already has. Build only the families that the product needs.',
             'Colors, type and spacing without components come from design_craft.py theme and ops. See ' + OPS_MEMO + '.',
             'Publishing the library stays in the Figma editor.']),
    *(sdk(row['id'], '|'.join(a for a in row['aliases'] if a not in DESIGN_REVIEW['aliases']), row['editorType'], row['description'], row.get('reviewGraph', False),
          row.get('workspaceMenu'), row.get('requiresFileKey', False))
      for row in design_recipes()),
    feature('live-design-changes', 'figma edit sync|watch figma|live design changes|피그마 변경 감지|피그마 수정 감지|피그마 역동기화|피그마 변경 동기화|역방향 싱크', 'flow',
            ['python3 -B tools/figma_control.py changes --workspace WORKSPACE --file-key FILE --page-id PAGE',
             'python3 -B tools/figma_follow.py --workspace WORKSPACE --file-key FILE --page-id PAGE --inspect-task KEY --inspect-revision REV --notify-current-chat'],
            ['Open the registered Design plugin on the target page. Notifications are bound to the receiving Codex thread.',
             'After a gap, obtain fresh native values. Keep local-to-graph import reviewable unless clean paired publishing was explicitly enabled.']),
    feature('alignment-audit', 'alignment audit|check alignment|gridlines|정렬 검사|정렬 검수|기준선 검사|整列チェック', 'flow',
            ['For the registered viewer: python3 -B tools/relay_alignment.py --out NEW_DIR',
             'For a local Design source: node tools/alignment_audit.mjs --url LOCAL_URL --rules RULES.json --out NEW_DIR',
             'For a Figma page: run the signed selection-info with explicit --geometry-node-id IDs, then run python3 -B tools/figma_alignment.py check --help.',
             'Compare matched before/after report.json files with python3 -B tools/alignment_compare.py --before BEFORE --after AFTER --out REVIEW.html.'],
            ['Choose intended related edges and the owning source. Treat missing geometry as unverified.',
             'Preserve authoring IDs and optical exceptions. Report the measured deltas and check the same rules after edits.']),
    feature('web-design', 'editable web design|web to figma|웹 화면 변환|편집 가능한 웹 화면', 'flow',
            ['Measure the rendered browser page with tools/web_design_capture.js.',
             'python3 -B tools/web_design_source.py --capture CAPTURE_JSON --assets ASSET_INDEX --id GRAPH_ID --title TITLE --out NEW_GRAPH_JSON',
             'python3 -B tools/native_edit.py web-design --graph NEW_GRAPH_JSON --file-key FILE_KEY --page-id PAGE_ID --out NEW_PLAN_JSON',
             'Prepare NEW_PLAN_JSON as a native-edit task, apply in the registered workspace and compare the native preview and readback.'],
            ['Use an authorized rendered page, local pinned image bytes, and a chosen Design destination. See docs/web-design-capture.md.']),
    feature('native-app-verify',
            'native-app-verify|native app verify|네이티브 앱 검수|앱 검수|apk 검수|ipa 검수|ios 앱 검수|안드로이드 앱 검수',
            'flow',
            ['python3 -B tools/native_app_verify.py init --platform android --out APP_SPEC.json',
             'python3 -B tools/native_app_verify.py run --spec APP_SPEC.json',
             'python3 -B tools/native_app_verify.py run --spec APP_SPEC.json --approve APPROVAL_SHA256 --out NEW_RESULT_DIR',
             'python3 -B tools/native_app_verify.py verify --result NEW_RESULT_DIR/result.json --spec APP_SPEC.json'],
            ['Run inside a dedicated iOS Simulator or Android Emulator verified by tools/platform_setup.py; no Computer Use or host hooks are used.',
             'Inspect the proposed spec, binary SHA-256 and target device before passing --approve. See docs/guide.md#native-app-verify.',
             'Exit code 3 and the status unverified mean that a check did not run. Report what unobserved names as not checked, never as passed.']),
    feature('device-farm',
            'device farm|multi device|multi-device|디바이스 팜|멀티 디바이스|에뮬레이터 매트릭스|시뮬레이터 매트릭스',
            'flow',
            ['python3 -B tools/device_farm.py plan --manifest MATRIX.json',
             'python3 -B tools/device_farm.py run --workspace WORKSPACE --manifest MATRIX.json --approve APPROVAL_SHA256 --out NEW_FARM_REPORT.json'],
            ['Use only approved local emulators, simulators, or loopback CDP targets without Computer Use or host hooks.',
             'Inspect the expanded target matrix and approval_sha256 before passing --approve.',
             'Exit code 3 and the status unverified mean that a check did not run. Report what unobserved names as not checked, never as passed.']),
    feature('design-device-diff',
            'design device diff|device diff|디자인 구현 비교|디바이스 비교|시안 구현 대조|디자인 검수 비교',
            'flow',
            ['python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit --key ASSETS --title Assets -- --plan EXPORT_PLAN_JSON',
             'python3 -B tools/figma_control.py run --workspace WORKSPACE --operation read --key ASSETS --file-key FILE --page-id PAGE --expected-revision REVISION',
             'python3 -B tools/asset_exchange.py save --workspace WORKSPACE --operation-id RECEIPT --task ASSETS --file-key FILE --page-id PAGE --expected-revision REVISION --out OUTPUT_DIR',
             'python3 -B tools/design_device_diff.py compare --workspace WORKSPACE --figma-json FIGMA_FRAME.json --device-json DEVICE_OBS.json --figma-png OUTPUT_DIR/frame.png --device-png DEVICE.png --out DIFF.json',
             'python3 -B tools/design_device_diff.py waive --workspace WORKSPACE --fingerprint FINGERPRINT --status platform-variance --reason REASON',
             'python3 -B tools/design_device_diff.py verify-signoff --workspace WORKSPACE --receipt SIGNOFF.json'],
            ['Export baseline frame PNG via signed native-edit asset_exchange export read + asset_exchange.py save, then compare measured Figma Design geometry/tokens against observed device view trees and screenshots.',
             'Review any fix-required findings or platform variance waivers before generating a release sign-off receipt.',
             'Exit code 3 and the status unverified mean that some layers, values or pictures were not compared. Report what unobserved names as not checked, never as passed.']),
    feature('prototype-journey',
            'prototype journey|flow journey|프로토타입 여정|플로우 자동 테스트',
            'flow',
            ['python3 -B tools/prototype_journey.py compile --input FIGMA_DOC.json --out JOURNEY.json',
             'python3 -B tools/prototype_journey.py export-spec --journey JOURNEY.json --platform ios --target-id ios-main --device SIM_UDID --bundle-id BUNDLE_ID --port AGENT_PORT --out MATRIX.json'],
            ['Compile Figma Design flowStartingPoints and reactions into bounded deterministic verification journeys.',
             'Execute the exported matrix only after approving target build digests.']),
    feature('verification-studio',
            'verification studio|device studio|검수 스튜디오|비교 뷰어',
            'flow',
            ['python3 -B tools/device_review_studio.py render --workspace WORKSPACE --report DIFF_REPORT.json --out REVIEW_STUDIO.html'],
            ['Present inspection findings, overlay toggles, and sign-off controls using verified Figma Design and device receipts.']),
    feature('live-token-preview',
            'live token preview|token hot preview|라이브 토큰 프리뷰|토큰 실시간 반영',
            'flow',
            ['python3 -B tools/live_token_bridge.py diff --before BEFORE_TOKENS.json --after AFTER_TOKENS.json',
             'python3 -B tools/live_token_bridge.py emit --workspace WORKSPACE --tokens AFTER_TOKENS.json'],
            ['Emit loopback token preview overlays locally without mutating external Figma files or host hooks.']),
    feature('graph-review', 'review board|graph review|검토 보드|근거 그래프', 'flow',
            ['python3 -B tools/native_edit.py graph-review --graph GRAPH_JSON --node NODE_ID --file-key FILE_KEY --page-id PAGE_ID --out NEW_PLAN_JSON',
             'Prepare the reviewed plan as a native-edit task in the registered workspace and inspect a fresh native read.'],
            ['Select authorized graph records and an existing Design page.']),
    feature('motion-timeline', 'motion|timeline|keyframe|모션|타임라인|키프레임', 'flow',
            [*ops_steps('motion'),
             'python3 -B tools/figma_api_inventory.py search figma.motion'],
            ['Use the native Motion UI for playback and for what the catalog lists as editor-only.',
             'Motion is beta; verify editor/node support and actual playback/export.']),
    feature('variables', 'variables|variable|tokens|변수|토큰|dtcg|변수 바인딩', 'flow',
            ['Read local main and instance IDs in the registered workspace and preview a scoped adoption plan.',
             'python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit --key TOKENS --title Tokens -- --plan PLAN_JSON',
             'Review the pinned plan in Codex. Apply, read and compare effective values at the exact revision.'],
            ['To create or edit collections, modes, variables and bindings on the canvas, use design_ops.py catalog --group variables and the design-ops route. The steps here are for a plan pinned to a revision.',
             'Use adoption for first binding, theme for one frame and variableedit for an existing value.',
             'Stop on an unsupported field or scope. Never create a new plugin for this operation.']),
    feature('layout', 'auto layout|layout guides|layout guide grid|오토 레이아웃|레이아웃 가이드', 'flow',
            [*ops_steps('layout'),
             'python3 -B tools/figma_api_inventory.py search layoutMode',
             'python3 -B tools/figma_api_inventory.py search layoutGrids'],
            ['Auto layout GRID and layout guide grids differ; inspect existing node geometry and constraints before editing.']),
    feature('media', 'image|svg|video|export|이미지|비디오|내보내기', 'flow',
            ['python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit --key ASSETS --title Assets -- --plan PLAN_JSON',
             'python3 -B tools/figma_control.py run --workspace WORKSPACE --operation read --key ASSETS --file-key FILE --page-id PAGE --expected-revision REVISION',
             'python3 -B tools/asset_exchange.py save --workspace WORKSPACE --operation-id RECEIPT --task ASSETS --file-key FILE --page-id PAGE --expected-revision REVISION --out OUTPUT_DIR'],
            ['To place an image, SVG or video while drawing, use the design-ops route (image, svg and video operations). The steps here are for file exchange with a receipt.',
             'Pin exact nodes and filenames. SVG, PNG, JPG and PDF export use the running plugin; GIF/video export is unavailable in this route.',
             'For a local SVG, PNG or JPEG, prepare a scoped place read before insertion or replacement. See docs/asset-exchange.md.']),
    feature('discover', 'discover|discovery|readback|inspect document|문서 읽기|전체 읽기|디스커버리', 'flow',
            ['python3 -B tools/graph_sync.py discover --file-key FILE_KEY --page-id PAGE_ID --out NEW_TASK_DIR',
             'python3 -B tools/figma_control.py run --workspace WORKSPACE --key TASK_KEY --file-key FILE_KEY --page-id PAGE_ID --expected-revision TASK_REVISION --operation read'],
            ['Use exact file/page IDs and a new output directory.',
             'Discovery prepares a task; import/run its plugin or use a compatible running Draftmaru workspace.',
             'Control run additionally requires the signed task key, workspace and expected revision.']),
    feature('native-edit', 'native edit|bounded edit|네이티브 수정|제한 수정', 'flow',
            ['python3 -B tools/native_edit.py prepare --plan PLAN_JSON --out NEW_TASK_DIR'],
            ['Prepare an explicit plan pinned to current observations; review it before running the generated plugin.']),
    feature('components', 'component properties|component|components|variant|variants|컴포넌트|배리언트|컴포넌트 소스|컴포넌트 속성 만들기', 'flow',
            ['python3 -B tools/design_system.py --input SOURCE_JSON --out NEW_PREVIEW_DIR',
             'python3 -B tools/figma_bridge.py --input SOURCE_JSON --reviewed-sha256 REVIEWED_SHA256 --out NEW_PLUGIN_DIR'],
            ['To create or edit components on the canvas, use design_kit.py or design_ops.py catalog --group components and the design-ops route. The steps here are for a graph-owned component source.',
             'Source authoring: use your own declared component/property payload under docs/component-property-authoring.md; the design-component-properties route is a bundled demonstration.',
             'Review the source and preview, provide its real SHA-256, then run the plugin in authorized Design context.',
             'Compilation does not prove native property values; read definitions/references and instance values afterward.']),
    feature('design-context', 'design context|design to code|디자인 문맥|디자인 투 코드|구현 문맥', 'flow',
            ['python3 -B tools/graph_sync.py discover --file-key FILE_KEY --page-id PAGE_ID --out NEW_TASK_DIR'],
            ['Run the scoped discovery with the registered Draftmaru plugin and inspect actual readback plus the native canvas.',
             'Use exact file/page/node IDs; readback is implementation context, not generated-code acceptance.']),
    feature('code-connect', 'code connect|코드 커넥트|컴포넌트 매핑', 'official-api',
            ['Configure the local Code Connect CLI using https://developers.figma.com/docs/code-connect/ and review local mapping files.'],
            ['Exact component URL, repository component and supported framework are required.',
             'Publishing requires an explicitly configured credential, eligible plan/seat and user authority.']),
    feature('team-library', 'team library|library import|팀 라이브러리|외부 라이브러리|라이브러리 가져오기', 'flow',
            ['python3 -B tools/asset_library.py resolve FIGMA_FILE_URL --name COMPONENT_NAME',
             'python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --kind native-edit --key LIBRARY --title Library -- --plan PLAN_JSON'],
            ['Look up an accessible published component or component set, or supply the exact published key to a signed find plan.',
             'Key import is explicit. To use a library from Assets, enable it in Figma; verify the returned main and variant after placement. See docs/asset-exchange.md.']),
    feature('library-publish', 'publish library|library publish|라이브러리 발행|라이브러리 게시', 'interactive',
            ['Open the source library in Figma and review the Publish changes dialog.'],
            ['Requires library access and explicit publication authority; local components are not already published.']),
    feature('branch', 'branch|merge|브랜치|병합', 'interactive',
            ['Open the exact branch URL and use the product review/merge UI.'],
            ['Distinguish main and branch keys, check plan/access and obtain authority for merge.']),
    feature('comments', 'comment|comments|댓글|답글', 'interactive',
            ['Use the native Figma Comments UI for the exact file/node.',
             'python3 -B tools/figma_rest_inventory.py template getComments',
             'python3 -B tools/figma_rest_inventory.py curl getComments --path file_key=FILE_KEY'],
            ['REST requires a configured credential, minimum endpoint scopes and file access; sending a comment requires explicit authority.']),
    feature('widget', 'widget|위젯', 'widget-project',
            ['python3 -B tools/figma_widget_project.py init NEW_WIDGET_DIR',
             'npm --prefix NEW_WIDGET_DIR install --ignore-scripts --no-audit --no-fund',
             'python3 -B tools/figma_widget_project.py check NEW_WIDGET_DIR',
             'python3 -B tools/figma_widget_project.py build NEW_WIDGET_DIR'],
            ['Use a new directory and review src/code.tsx before inserting anything in Figma.',
             'The scaffold is a Widget API project with a separate manifest, not a Plugin project; obtain a Widget ID from Figma and use it in manifest.json.',
             'Compilation checks pinned Widget and Plugin declarations; it does not verify insertion, collaboration, or runtime behavior.',
             'Import and insert only in an authorized Figma Design document. See docs/figma-widget.md.']),
    feature('rest', 'rest|webhook|version history|scim|웹훅|버전 기록|조직 관리', 'official-api',
            ['python3 -B tools/figma_rest_inventory.py search QUERY',
             'python3 -B tools/figma_rest_inventory.py template OPERATION_ID',
             'python3 -B tools/figma_rest_inventory.py curl OPERATION_ID --help'],
            ['Search the pinned catalog, then supply the real operation ID and required path/query/body inputs when exporting a request. The curl command only prints a reviewed command; it does not make a request.',
             'Explicitly configure the exact official REST endpoint and credential; check minimum scopes, file/admin access, plan and rate limits. REST is not generic canvas node CRUD.']),
    feature('metrics-export', 'metrics|metric|observability|prometheus|otlp|statsd|dogstatsd|telemetry|메트릭|매트릭|지표|관측|모니터링', 'flow',
            ['python3 -B tools/figma_control.py metrics list-adapters',
             'python3 -B tools/figma_control.py metrics improve --workspace WORKSPACE',
             'python3 -B tools/figma_control.py metrics destination --help',
             'python3 -B tools/figma_control.py metrics doctor --workspace WORKSPACE',
             'python3 -B tools/figma_control.py metrics watch --workspace WORKSPACE --until-ready',
             'python3 -B tools/figma_control.py metrics flush --workspace WORKSPACE'],
            ['PC-local history is enabled by default; pull endpoints and forwarding require separate configuration.',
             'Configure per-PC sinks (http-json, otlp-http, jsonl-file, statsd-udp) and pull endpoints (prometheus, json) in WORKSPACE/metrics.json or ~/.config/draftmaru/metrics.json (0600); Figma plugin networkAccess remains none.']),
    feature('auto-refactor', 'refactor|auto-refactor|auto refactor|clean up figma|messy file|hardcoded|autolayout convert|리팩토링|자동 리팩토링|파일 정리|하드코딩 제거', 'flow',
            ['python3 -B tools/figma_refactor.py diagnose --readback READBACK_JSON',
             'python3 -B tools/figma_refactor.py plan --readback READBACK_JSON --file-key FILE_KEY --page-id PAGE_ID --out REFACTOR_PLAN_JSON',
             'python3 -B tools/figma_workspace.py prepare --workspace WORKSPACE --key auto-refactor --title "Auto Refactor" --kind native-edit -- --plan REFACTOR_PLAN_JSON',
             'python3 -B tools/figma_control.py run --workspace WORKSPACE --key auto-refactor --operation apply --file-key FILE_KEY --page-id PAGE_ID --expected-revision REVISION',
             'python3 -B tools/figma_refactor.py verify --plan REFACTOR_PLAN_JSON --readback POST_READBACK_JSON'],
            ['Operates inside an existing authorized Figma Design page only; capture discovery readback before planning and run `prepare` + post-apply `verify`.',
             'Take POST_READBACK_JSON with figma_control.py plan-run --kind fast-read --persist. Exit code 3 and the status partial mean that the read lacks fields of the plan. Report what unobserved names as not checked, never as matched.',
             'Promotes repeated paint/padding/radius literals to Variables, extracts repeated freeform blocks into ComponentSets/Instances, and converts non-overlapping freeform frames to Auto Layout / GRID.',
             'Refuses overlapping children or drifted literals rather than corrupting freeform layout stacks.']),
    feature('live-acceptance', 'live accept|live-acceptance|acceptance|desktop accept|real figma|실환경|실제 피그마|데스크톱 인수|라이브 검증', 'flow',
            ['python3 -B tools/figma_live_accept.py check-env --workspace WORKSPACE',
             'python3 -B tools/figma_live_accept.py template --out ACCEPTANCE_REPORT_JSON --workspace WORKSPACE',
             'python3 -B tools/figma_live_accept.py run --workspace WORKSPACE --with-fast-read --out ACCEPTANCE_REPORT_JSON',
             'python3 -B tools/figma_live_accept.py verify-evidence --report ACCEPTANCE_REPORT_JSON'],
            ['Checks real Figma Design desktop readiness (`setup_status`, control server, live session with `current-self-reported` runtime) without mocking or forging pass/observed states.',
             'When live Figma Desktop is closed or unreachable, emits `blocked` / `action-required` guidance honestly; `verify-evidence` requires SHA-256 readback files on disk and real `native-started` journal phases.',
             'Strict Figma Design boundary: refuses placeholder keys, synthetic readbacks, or unverified `observed` claims.']),
    feature('design-quality', 'design quality|aesthetic quality|anti-slop|design gate|디자인 품질|미학 품질|안티 슬롭|품질 게이트', 'flow',
            ['python3 -B tools/design_quality.py --layout LAYOUT_JSON --expert --aesthetic'],
            ['Inspects senior Figma structure, contrast ratios, density/hierarchy bounds, and Anti-Slop quantitative quality gates on a normalized layout readback.',
             'Use `--strict` in automated release gates when warnings should fail the check.']),
    feature('token-code-scope', 'token code scope|css diff proposal|css proposals|토큰 코드 범위|css 제안|토큰 영향 분석', 'flow',
            ['python3 -B tools/token_code_scope.py --project PROJECT_DIR --before BEFORE_DESIGN_JSON --after AFTER_DESIGN_JSON --css-proposals'],
            ['Analyzes actual bound HTML/CSS consumers for changed design tokens and optionally emits non-destructive `--css-var` diff proposals without altering unapproved source files.',
             'Requires a pinned `graph.json` and `bindings.json` inside PROJECT_DIR; pass `--apply` only to preimage-pinned generated CSS files.']),
    feature('figma-daemon', 'figma daemon|v2 daemon|unix socket daemon|피그마 데몬|소켓 데몬', 'flow',
            ['python3 -B tools/figma_daemon.py serve --workspace WORKSPACE'],
            ['Runs the persistent Draftmaru v2 local control daemon for WORKSPACE over loopback HTTP and optional Unix socket.',
             'Requires an already configured private workspace; Figma plugin `networkAccess` stays disabled.']),
]


# A request in plain words names a thing on the canvas and an action, not a feature.
CANVAS_THING = re.compile(
    r'\b(?:screens?|pages?|frames?|layers?|buttons?|cards?|icons?|texts?|titles?|headings?|headlines?|labels?|copy|fonts?|colou?rs?|spacing|padding|gaps?|'
    r'margins?|corners?|radius|shadows?|backgrounds?|modals?|dialogs?|menus?|navs?|navigation|navbar|tab ?bars?|tabs?|headers?|footers?|sidebars?|sections?|'
    r'heroe?s?|banners?|forms?|inputs?|fields?|lists?|tables?|images?|pictures?|photos?|illustrations?|logos?|components?|variants?|variables?|styles?|'
    r'dashboards?|landing|posters?|charts?|dark mode|themes?|wireframes?|mockups?|layouts?|grids?)\b|'
    r'화면|페이지|프레임|레이어|버튼|카드|아이콘|텍스트|문구|글자|글씨|글꼴|폰트|제목|라벨|색|간격|여백|모서리|그림자|배경|모달|팝업|다이얼로그|메뉴|내비|네비|탭|'
    r'헤더|푸터|사이드바|섹션|히어로|배너|폼|입력|목록|리스트|표|이미지|사진|그림|일러스트|로고|컴포넌트|배리언트|베리언트|변수|스타일|대시보드|랜딩|'
    r'포스터|차트|그래프|다크 ?모드|테마|시안|목업|와이어프레임|레이아웃|그리드|'
    r'画面|ページ|フレーム|レイヤー|ボタン|カード|アイコン|テキスト|文言|文字|フォント|タイトル|見出し|色|余白|間隔|角丸|影|背景|モーダル|ダイアログ|メニュー|'
    r'タブ|ヘッダー|フッター|セクション|バナー|フォーム|リスト|一覧|表|画像|写真|イラスト|ロゴ|コンポーネント|バリアント|変数|スタイル|ダッシュボード|'
    r'ポスター|グラフ|ダークモード|テーマ|レイアウト')
CANVAS_ACTION = re.compile(
    r'\b(?:create|make|build|draw|design|redesign|add|insert|put|place|change|edit|update|modify|move|resize|rename|recolou?r|replace|swap|fix|improve|align|'
    r'tidy|clean up|remove|delete|duplicate|copy|connect|link|merge)\b|'
    r'만들|만드|그려|그리|디자인|추가|넣어|넣고|바꿔|바꾸|변경|수정|고쳐|고치|개선|교체|옮겨|옮기|이동|맞춰|맞추|정렬|정리|키워|키우|줄여|줄이|크게|작게|굵게|배치|'
    r'지워|지우|삭제|없애|빼 ?줘|복제|복사|병합|연결|적용|꾸며|'
    r'作|描|デザイン|追加|入れて|変え|変更|直して|直す|修正|編集|改善|入れ替え|置き換え|移動|揃え|整え|大きく|小さく|太く|配置|消して|削除|複製|つなげ|適用')
# Features that such a request can mention in passing; the canvas operations cover all of them.
CANVAS_PARTS = {'design-ops', 'design-system', 'components', 'design-component-properties', 'variables', 'layout', 'design-grid', 'design-shapes',
                'media', 'motion-timeline', 'design-motion'}

# Aliases that a sentence about a design also uses in their everyday sense.
EVERYDAY_WORDS = {'rest', 'widget', '위젯', 'metrics', 'metric', '메트릭', '지표', '모니터링', 'merge', '병합', 'comment', 'comments', '댓글', '답글'}


def canvas_request(query, found):
    """The route of a plain create or edit request, or None when the query names a feature of its own."""
    if not found <= CANVAS_PARTS:
        return None
    if 'design-system' in found:
        return 'design-system'
    return 'design-ops' if CANVAS_THING.search(query) and CANVAS_ACTION.search(query) else None


def matches(query, alias):
    if re.search(r'[가-힣]', alias):
        return alias in query
    return re.search(r'(?<![a-z0-9_])' + re.escape(alias) + r'(?![a-z0-9_])', query) is not None


def route(query, catalog=None):
    query = ' '.join(query.casefold().split())
    if not query:
        raise ValueError('Feature query must not be empty')
    base = {'schema': 'draftmaru-feature-route-v1', 'query': query, 'execution': 'not-executed',
            'reference': MEMO, 'runtime_acceptance': 'unverified'}
    requested = platform_setup.targets(query)
    if requested and not requires_figma_first(query):
        setup = {name: platform_setup.inspect(name) for name in requested}
        steps = [f'python3 -B tools/platform_verify.py {name} --large' for name in requested]
        if any(name in ('ios', 'android') for name in requested):
            steps.append('python3 -B tools/native_app_verify.py run --spec APP_SPEC.json')
        return {**base, 'status':'routed', 'environment':setup,
                'routes':[feature('platform-review', 'platform review', 'flow',
                    steps,
                    ['Read the proposed sample, design and build identity. Require exact approval before interaction.'])],
                'next_action':next((row['next_action'] for row in setup.values() if row['next_action']),
                                   'Review the local verification request and current build.')}
    exact = [DESIGN_REVIEW] if requires_figma_first(query) else [row for row in ROUTES if query == row['id'] or query in row['aliases']]
    candidates = exact or [row for row in ROUTES if any(matches(query, alias) for alias in row['aliases'])]
    everyday = {row['id'] for row in candidates if {alias for alias in row['aliases'] if matches(query, alias)} <= EVERYDAY_WORDS}
    if not exact and (plain := canvas_request(query, {row['id'] for row in candidates} - everyday)):
        candidates = [row for row in ROUTES if row['id'] in {plain, *everyday}]
    if candidates:
        return {**base, 'status': 'routed' if len(candidates) == 1 else 'ambiguous',
                'routes': candidates, 'next_action': 'Review prerequisites and substitute real values in next_steps.' if len(candidates) == 1
                else 'Choose one route ID and rerun; no operation has been executed.'}
    result = search(catalog if catalog is not None else load(), query, limit=0)
    result['rows'].sort(key=lambda row: query not in [row['name'].casefold(),
        (row['owner'] + '.' + row['name']).casefold(), *[path.casefold() for path in row.get('routes', [])]])
    result['rows'] = [{key: row[key] for key in ('owner', 'name', 'signature', 'routes', 'documented_editors', 'required_permissions', 'source_url') if key in row}
                      for row in result['rows'] if not row.get('restricted_access')][:10]
    result['declarations'] = [{key: row[key] for key in ('name', 'kind', 'line') if key in row}
                              for row in result['declarations'][:10]]
    # Do not present undocumented/private declaration-only hits as an executable route.
    found = bool(result['rows'] or result['declarations'])
    return {**base, 'status': 'api-catalog' if found else 'unknown', 'routes': [],
            'catalog': result, 'next_steps': [f'python3 -B tools/figma_api_inventory.py search {shlex.quote(query)}'],
            'prerequisites': ['Catalog presence proves declarations only. Review editor/mode/permissions and source docs before writing a plugin.'],
            'official_plugin_api': DOCS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('route')
    command.add_argument('query', nargs='+')
    commands.add_parser('list')
    args = parser.parse_args(argv)
    try:
        result = route(' '.join(args.query)) if args.command == 'route' else {'routes': ROUTES, 'execution': 'not-executed', 'reference': MEMO}
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f'figma-feature: {error}\n')


if __name__ == '__main__':
    main()
