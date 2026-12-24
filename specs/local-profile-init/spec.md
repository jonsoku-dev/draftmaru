# Automatic profile detection in Figma Design

In an open file, the registered plugin reads the account, file, page, editor and mode by itself. The user asks for work without entering a plan or seat in Codex or the panel. [Relay contract](../codex-relay/spec.md) · [requirements and checks](graph.json) · [run policy](../../library/figma-profile/policy.json) · [product scope](../../CONSTITUTION.md)

## What is observed and stored

| Data | Source | Use |
|---|---|---|
| User ID and name | `currentUser`, with the `currentuser` permission in the manifest | The user ID separates settings. The name is stored with it, and is not shown or sent anywhere. |
| File key and name, page ID and name | The open Design file and page | The file key and page ID are compared with the task scope. |
| Editor, mode, Plugin API version, plugin ID | The running Figma Plugin API | Confirms Design default mode. |
| Plugin version, published generation, implementation hash, run command, language | The registered runtime and panel | Records the environment at observation time. |
| Plan and seat | A valid setting that remains for the same user and file | Both are `unknown` when there is no record. |

The User object that Figma exposes has no field for plan, billing state, seat or file write permission. The user ID only separates settings. Never infer permission from a name, photo, color or session ID. [Figma User](https://developers.figma.com/docs/plugins/api/User/) · [Figma clientStorage](https://developers.figma.com/docs/plugins/api/figma-clientStorage/) · [Plugin API types](https://github.com/figma/plugin-typings/blob/master/plugin-api.d.ts)

`figma.clientStorage` is separate for each plugin ID. The profile is stored there under the user ID and file key. A plan or seat that the user set, or confirmed as unknown, in an earlier version is restored only in that file. User input and automatic observations are stored under separate keys. Detection updates only observed values and their time, and never creates `:settings` or `confirmedAt`. The profile is not copied to the canonical design graph, canvas or run history. The `sessions`, `context` and `profile` commands of `figma_control.py` print the user ID, the plan and the seat, so these reach the chat. [What the plugin reads, stores and sends](../../PRIVACY.md)

## Deciding what may run

1. If account information is late on the first run, wait briefly and read again. If the user ID, file key or page ID is missing, hold edits. The relay evaluates again by itself when the account appears or the lookup recovers.
2. Only `undefined` from local storage means that there is no record. Design default mode is then ready automatically. A storage error, an invalid value or an unsupported version cancels an existing editable state. A setting that exists only in the session never allows edits.
3. `designRead` covers what the current editor can read. `designEdit` allows production requests only in Design default mode, with a confirmed profile and a seat of `unknown` or `full`. Existing `view`, `collab` and `dev` limits stay.
4. Read the settings again before sending an edit. Check the account and current scope again after the run starts. If the account, file or mode changed, stop the request. A real edit needs a signed task, the target file and page, the current revision, the approved scope and Figma permission.
5. `devHandoff` is guidance based on settings and observations. `devInspect` turns on only in actual `dev/inspect`. Seat information in Design never turns on features of another editor.

The compatibility fields `needsSetup` and `profile_confirmed` show whether detection is ready. While it is unconfirmed, `setup-status` returns the read-only `inspect-profile` diagnosis for that session. Detection never calls the management path of approved local limits.

## Acceptance criteria

| ID | What to check in Figma Design |
|---|---|
| PROFILE-01 | With empty storage and a confirmed account and file, request a signed design task without an input screen. Do not create a confirmation record. |
| PROFILE-02 | Reopening a limited file applies its limit. A limit does not move to another account or file. A damaged setting or storage error allows only reads. |
| PROFILE-03 | When the account changes, or another window switches to read-only, stop sending edits. Reads and the current state stay available while the profile is unconfirmed. |
| PROFILE-04 | Do not infer editor mode or paid permissions from plan or seat alone. Check the published manifest, policy, UI build and actual Figma behavior separately. |
