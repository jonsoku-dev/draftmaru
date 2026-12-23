# Collecting user-submitted reports

A user exports local work observed in Figma Design as a diagnostic report, looks at it and submits it. From the weekly summary of approved projects and plugins, a maintainer picks problems to reproduce. [Local report](../metrics-export/spec.md) · [Graph](graph.json)

## Requirements

- `REQ-FEEDBACK-01` — Accept only registered schemas and allowed fields. Bind submit and read permission to a project and plugin.
- `REQ-FEEDBACK-02` — Acknowledge a retried report only after it is stored, and count it once. Record the same ID with different content as a conflict.
- `REQ-FEEDBACK-03` — In weekly summaries by version, task and result, show the number of reports, completed count and denominator, latency distribution, detection gaps and delivery results. Mark incomplete periods, overlapping observation periods, different buckets and small samples.

## Acceptance criteria

- `AC-FEEDBACK-01` — Over real local HTTP, validate the schemas of two producers separately. Block data of another plugin or project and any submit or read beyond the role. Reject path and free-text fields.
- `AC-FEEDBACK-02` — A submission whose response was lost is kept once even when it is sent again after a restart. The same content with a new ID is kept as a second report. An ID conflict is not stored as a second report.
- `AC-FEEDBACK-03` — The same input and query range give the same weekly JSON. When observation periods overlap, show the number of reports and exclude those observations from latency and completion totals. Buckets with different boundaries are not merged.

## Run it locally

1. Create two random bearer tokens in a dedicated folder. Give one to the submitter and one to the maintainer. Store only their SHA-256 values in an owner-only JSON file. Replace the example values with the fingerprints of the real tokens.

   ```json
   [
     {"project_id":"example","plugin_id":"figma-flow","role":"submit","token_sha256":"<64 lowercase hex characters>"},
     {"project_id":"example","plugin_id":"figma-flow","role":"read","token_sha256":"<64 lowercase hex characters>"}
   ]
   ```

2. Set the parent folder to mode 0700 and the grants file to 0600, then start the collector.

   ```sh
   python3 -B tools/feedback_collector.py --database "$STATE/reports.db" --grants "$STATE/grants.json"
   ```

   The collector listens only on 127.0.0.1 and prints its port when it starts. Reports are kept for 30 days by default; change this with `--retention-days`. Original reports and retry detection expire together. Expiry is applied while the collector runs.

3. Preview a file with the [local report CLI](../metrics-export/spec.md), then submit it to `POST /v1/plugin-reports` on the collector's port. The submit permission must match the plugin in the report.

   | Response | Meaning |
   | --- | --- |
   | 201 | Stored |
   | 200 | The same report was already stored |
   | 409 | Same ID, different content |
   | 422 | Schema error |

   HTTP JSON events have a different meaning. Convert them into a report with a fixed period, ID and allowed totals before you send them to this API.

4. With the read permission, call `GET /v1/plugin-reports/weekly?plugin_id=figma-flow&start=2026-12-01`. The start date is in UTC and the query covers seven days. The bearer token decides the project.

## Reading the summary

- The number of reports counts unique submissions, not installs or users. When periods of the same schema and version overlap, duplicate observations and observations from different users cannot be told apart without an install identifier. These reports, and reports that cross the week boundary, are counted separately and left out of totals.
- The denominator of a result rate is the included completed count of the same task. P50 and P95 latency show the upper bound of a bucket. Only cumulative buckets with the same boundaries are added. A distribution with fewer than 20 samples shows no percentile. A percentile in the open last bucket is null.
- The summary also shows how many reports carry detection gaps and delivery state. Rejection, duplicate and conflict counters use the **received date**, not the observation period. An anonymous request is never assigned to a guessed project.
- A maintainer reproduces a failure or gap in `review_candidates` with a public, synthetic test and then keeps it as a regression test. The list does not decide patches or releases.

To add another producer, register a validator for its schema in the code that sets up the local server: `create_server(..., adapters={(plugin_id, schema): validate})`. The validator returns the standard report structure with only allowed fields and rejects errors with `ValueError`. Register only code that the operator approved. A request body cannot choose a validator or an access scope.
