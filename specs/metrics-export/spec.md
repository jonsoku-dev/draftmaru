# Local metrics and optional export

This contract covers metrics on the user's computer, rework diagnosis and optional export. The hub in `figma_control.py` and the adapters in `tools/metrics/` collect, store and send them. The Figma plugin keeps `networkAccess.allowedDomains: ["none"]` and stays a viewer that the user opens. [Feature graph](graph.json)

## Principles

- **Local by default.** Task runs and quality events go into a size-limited journal in the workspace. Pull and external sending are each turned on explicitly. An existing `enabled: false` is respected, and nothing is recorded while it applies.
- **Adapters on both sides.** Sources (`operations`, `live_changes`, `workspace`, `quality`, `benchmark`), Pull formats (`prometheus`, `json`) and Push sinks (`http-json`, `otlp-http`, `jsonl-file`, `statsd-udp`) implement separate ports: `SourceAdapter`, `PullAdapter` and `PushSinkAdapter`.
- **Headless use.** The `figma_control.py metrics` CLI sets up, tests, takes snapshots, flushes, diagnoses (`doctor`) and waits (`watch --until-ready`) with non-interactive JSON or NDJSON. Live gauges show the plugin state remotely: `figma_flow_plugin_online`, `figma_flow_plugin_last_seen_age_seconds`, `figma_flow_plugin_runtime_current`, `figma_flow_uncertain_operations`, `figma_flow_active_operation_age_seconds` and `figma_flow_profile_needs_setup`.

## Requirements

- `REQ-METRIC-01` — With default or explicitly disabled settings, `/control/*` endpoints and `readiness()` behave as before. Pull is turned on separately.
- `REQ-METRIC-02` — Source, Pull and Push adapters are registry ports, so a new collector or source needs no change to the core.
- `REQ-METRIC-03` — Manage layered settings on each computer: defaults in `~/.config/figma-flow/metrics.json`, overridden by `$WORKSPACE/metrics.json`. Files have owner-only `0600` permissions. Secrets are references to an environment variable or file (`${ENV_VAR}`, `file:/path`). Settings reload while running.
- `REQ-METRIC-04` — Each sink has its own bounded queue, retries and circuit breaker and fails open. An outage or timeout of an external API never delays or blocks Figma control.
- `REQ-METRIC-05` — Without Computer Use, diagnose and wait for the plugin connection, runtime match and blocked state with the CLI (`init`, `enable`, `disable`, `add-sink`, `test`, `snapshot`, `flush`, `doctor`, `watch`), the feature router (`figma_feature.py`) and live gauges.
- `REQ-METRIC-06` — Build a manual diagnostic report (`figma-flow-feedback-v1`) for one interval that the user starts and ends, from the difference in the cumulative values of `/metrics/json` of the running `serve`. An allowlist limits the shared fields. Every export gets a new `report_id` (UUIDv4). A report is sent only when the user explicitly runs the submission to a destination they give. No new default sending or background sharing is added.
- `REQ-METRIC-07` — Respect an explicit stop in any settings layer, and store task and quality totals locally by default. Keep file and page IDs, and the screen and layer names, sizes and visible text of accepted results, as limited local context with detected secrets masked. Configure Slack Incoming Webhook and REST destinations per workspace with secret references, and send validated summary reports explicitly.
- `REQ-METRIC-08` — Find rework signals in the evidence of accepted results: valid range, omissions, fallback rendering and confirmed runs. Provide observations per version and candidates for reproducible checks, so that the next review can check the same problem.

## Acceptance criteria

- `AC-METRIC-01` — With default settings, explicitly disabled settings or Pull turned off, `/metrics` and `/metrics/json` return `404`. This is compatible with `readiness()` and `/control/*` snapshots.
- `AC-METRIC-02` — The privacy mode (`strict` by default, `hashed` or `scoped`) blocks, hashes or allows `file_key`, `page_id`, `task_key`, `user_id`, tokens and home paths. A secret never appears in diagnosis, test or error output.
- `AC-METRIC-03` — The Pull adapters (`prometheus`, `json`) follow the `control-token`, `bearer-secret` or `none` authentication policy and render the live gauges, counters and histograms. A request with an `Origin` header gets `403` in every mode, so no web page can read the metrics.
- `AC-METRIC-04` — The Push adapters (`http-json` with mapping, `otlp-http`, rotating `jsonl-file`, `statsd-udp` with DogStatsD tags) send with `include_sources` and `exclude_metrics` routing and require HTTPS, except to localhost.
- `AC-METRIC-05` — Even when an external collector is down or slow or the queue is full, the control calls `poll` and `result` succeed. `figma_flow_metrics_queue_dropped_total` and `sink_health` record the state.
- `AC-METRIC-06` — `metrics doctor`, `watch --until-ready`, `flush`, `snapshot`, `test`, `POST /metrics/ingest` and `POST /metrics/flush` follow the policy for `serve` online and offline. Collecting read-only gauges changes no workspace file.
- `AC-METRIC-07` — The manual report covers exactly one interval and only allowlisted fields.
  - **Interval.** `metrics feedback-start` and `feedback-end` count only the difference within one `serve` process (`instance`). A restart is marked `interval: process_restart` and a decreased counter `counter_reset`; both leave out task, change and delivery numbers. An offline hub is never replaced with zeros.
  - **Contents.** The report has the schema, the plugin ID and version, `report_id`, `period`, `interval`, result counts per task, cumulative histograms of `queue_ms`, `plugin_ms` and `e2e_ms`, optional `os_family` (`--include-os`), kinds of change, detection gaps and local delivery totals. It has no file, page or task key, sink ID, path, token or free text.
  - **Period.** `period` has `start` and `end_exclusive` in UTC as `YYYY-MM-DDTHH:MM:SSZ`, or with six decimals as `YYYY-MM-DDTHH:MM:SS.ffffffZ`. An export writes the time each snapshot read its counters with six decimals and adds no one-second correction, so consecutive intervals do not overlap. An equal start and end is rejected.
  - **Preview and submit.** `metrics.feedback.validate_report` uses the same rules as the collector. `feedback-preview` prints the exact bytes of the file. `feedback-submit` sends those bytes. It retries on 429, 5xx and network errors with the same `report_id` and body, does not retry on 409 and does not follow redirects. A file whose bytes differ from the exported form is refused for preview and submit.
  - **Live changes.** Live changes and detection gaps are counted once per row newly saved in the journal. `connection_restarted`, `cursor_epoch_changed`, `listener_unavailable`, `session_rollover` and `native_overflow` that occur in one batch are each counted. Older `unavailable` reports can still be read.
- `AC-METRIC-08` — Without any setup, allowed events of Figma task results are kept in the owner-only journal of the workspace. Rotation and failure isolation do not change control. After an explicit opt-out, no new record is written, and a lookup leaves the bytes of the existing journal unchanged.
- `AC-METRIC-09` — Slack and REST destinations are saved, looked up and deleted by name. A send preview uses no network. An explicit send gives Slack a fixed summary, and gives REST the original bytes of the validated report with the same retry key. The output never shows a secret reference or a destination URL.
- `AC-METRIC-10` — The same Figma result is counted once even when it arrives again. The rework rate uses confirmed results, and unconfirmed ones are shown separately. When the same evidence appears two or more times, it is linked to a synthetic fixture and test in the repository, and a read-only candidate report is created.
- `AC-METRIC-11` — Keep the file and page ID of accepted tasks, and the screen and layer names, sizes and text of read results, as limited local context. Mask control tokens and detected credentials before writing. Context cleanup runs outside the locks of the workspace and the metrics hub. Older local rows stay readable. Existing summary reports and named external delivery never contain local context.

## Make a manual report

```sh
python3 -B tools/figma_control.py metrics set-pull --workspace "$WORKSPACE" --enabled true --auth control-token --format json
python3 -B tools/figma_control.py metrics feedback-start --workspace "$WORKSPACE" --out "$REPORT_DIR/start.json"
# Run the work to reproduce in Figma.
python3 -B tools/figma_control.py metrics feedback-end --workspace "$WORKSPACE" --start "$REPORT_DIR/start.json" --out "$REPORT_DIR/report.json"
python3 -B tools/figma_control.py metrics feedback-preview --report "$REPORT_DIR/report.json"
python3 -B tools/figma_control.py metrics feedback-submit --report "$REPORT_DIR/report.json" --url "$COLLECTOR_URL" --header 'Authorization=Bearer ${FEEDBACK_TOKEN}'
```

- `start.json` holds only allowlisted cumulative values, the process `instance` and the `plugin_version` that the running hub read when it started. Do not share it. It must be owner-only, within the size limit and valid against the allowlist.
- A result file never overwrites an existing file, even with concurrent runs.
- `plugin_version` in the report is the version of the running hub from `/metrics/json`, not of the CLI.
- A CLI error exits with 2 and prints `{"error": ...}` with what to do, for example when the local `serve` is not running, needs a restart, would overwrite a file or gets an invalid report. A failed submission reports only `timeout`, `bad_http_response` or `connection_failed` and `failed_attempts`.
- `figma_flow_operation_queue_ms` and `figma_flow_operation_plugin_ms` have a `state` label that separates rows by result.

## FR-001

Blocking page IDs in an interval report does not depend on the time of creation. At 12:13 UTC, an allowlisted report with a normal timestamp must pass, and the same report with a page ID added must be refused.
