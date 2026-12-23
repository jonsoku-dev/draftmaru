# Create and edit on the Figma Design canvas

The user tells Codex which screen to make or what to change. Codex makes the change on the open Figma Design page: it checks a JSON document, sends it as a signed plan, then checks the values and images it reads back. The plugin does not have to be reopened for each document.

The scope is Figma Design (`editorType: ["figma"]`). The feature uses no Computer Use and no host hook. The panel stays a viewer, with no chat, approval or task buttons.

See the [guide](../../docs/guide.md#design-operations) for use, the [capability list](../../docs/figma-capabilities.md) for coverage and the [skill reference](../../skills/figma-flow/references/design-ops.md) for the steps Codex follows.

## Requirements

- **REQ-OPS-01** — From one JSON document, Codex creates and edits layers, auto layout, fills and effects, text, vectors, components, styles, variables, prototypes, motion and handoff information in Figma Design. Operations and values follow a closed contract. Arbitrary JavaScript is not accepted.
- **REQ-OPS-02** — Every writable member of the pinned Plugin API declaration is classified as an operation, a property, a read, or an exclusion with a reason. Work that only the Figma editor can do is listed with its reason.
- **REQ-OPS-03** — One document is applied as one unit. After a failure partway, restore the previous values and report anything that could not be restored. Do not overwrite a value the user changed in the meantime. When operations cannot be reverted one by one, use Figma's undo only after confirming that nothing else changed. Otherwise report the operations that remain.
- **REQ-OPS-04** — A repeated run keeps exactly one copy of each layer, component, variant and slot that has a `key`, and of each style, variable and property that has `ifExists`. A component stays single in the file even when the run is on another page.
- **REQ-OPS-05** — Read the page structure, selected layers, values, images, and the styles, variables and components of the file. Reads do not change the file. An apply result contains the path of its image file.
- **REQ-OPS-06** — `design-ops` and `design-look` plans keep their signature, file and page scope, expiry and single run. A write with no answer stays `uncertain` and blocks the next write to that file until its receipt is read.
- **REQ-OPS-07** — From a brand color, create readable color, type and spacing systems, components with their states, and screen documents. Check the results against rules. Turn fixes that can be computed into documents.
- **REQ-OPS-08** — Composition rules follow `surface_kind`. Report placeholder text. New critique records use v3 and give a disposition reason for every warning. Recorded v2 critiques are checked with the rules of their time.
- **REQ-OPS-09** — Handle canvas requests in this order: look, decide, gather material, check, run, check the image, fix, report. Fix at most three times. Canonical sync, pinned edits and developer handoff keep their existing paths and checks. A small edit that changes only values of a few existing layers ends after the readback and image check. Screens and components still need the handoff check. `completion` in the result says which case applies.
- **REQ-OPS-10** — Commands do not change the installation folder, and do not create or run stored Python bytecode outside it.

## Acceptance criteria

These criteria are checked with a fake Figma and local commands.

- **AC-OPS-01** — Every operation and property in the contract runs, and the value read back equals the request. A difference is reported in `mismatches`. The record of calls received by the fake Figma decides whether an operation ran.
- **AC-OPS-02** — Without Figma, `check` reports every error in document order with its location. It warns about overlapping grid cells and layout guides that do not fit the frame. A document with errors is not sent.
- **AC-OPS-03** — No member is unclassified, and the readable capability list equals the generated result.
- **AC-OPS-04** — A failure at any operation returns the document to its previous state, and `failed.at` points to the location in the source document.
- **AC-OPS-05** — A different `expect` value stops the run before any write. A value another person changes during the run is kept and reported.
- **AC-OPS-06** — Running theme, kit and screen documents twice creates no copies and no value differences.
- **AC-OPS-07** — `look --outline`, `--node` and `--list` return results. `run` saves images of the changed layers to `--out-dir`. The output never contains image data.
- **AC-OPS-08** — A plan runs only once. An altered or expired plan, and a plan for another file or source, is rejected.
- **AC-OPS-09** — A write that timed out blocks the next write. `look --reconcile`, read on the page where the plan ran, releases only that plan. `absent` and `running` are accepted only in the same session or after the plan expires. If the page was deleted, the page list releases the plan. A write applied after its command was cut off stays in the status, and the same document is not accepted again. Only one write runs at a time in a file.
- **AC-OPS-10** — `--payload-file` rejects symbolic links, pipes, world-writable files and files over the limit. Stored plans and results keep to their count and size limits.
- **AC-OPS-11** — For brand colors of different lightness, text contrast meets WCAG, and every component and screen document converts without errors.
- **AC-OPS-12** — A good example always scores higher than a bad one. Applying a fix document removes its finding.
- **AC-OPS-13** — The preview measures sizes with Figma's auto layout rules. Without a browser it creates only HTML and says so.
- **AC-OPS-14** — Product, form and table screens get no campaign findings. A discarded draft scores lower than the adopted one. Hashes of v2 critiques still match.
- **AC-OPS-15** — Canvas edits and design system requests route here, and the example documents in the skill convert without errors.
- **AC-OPS-16** — Commands run without `-B` also leave no `.pyc` files and do not look for bytecode in the temporary folder.

## Acceptance in real Figma

These criteria are not verified yet. The linked tests check the same behavior with a fake Figma and do not replace real acceptance.

- **AC-OPS-LIVE-01** — Run representative operations of each group in a real Figma Design file, and check the values read back and the render.
- **AC-OPS-LIVE-02** — In real Figma, a failure partway returns the document to its previous state and does not disturb the user's undo history.
- **AC-OPS-LIVE-03** — On a real plugin connection, read the receipt of a write whose connection dropped and confirm the result. Do not reopen the plugin between documents.
- **AC-OPS-LIVE-04** — A designer looks at the image of a screen drawn by real Figma and judges its quality.

## Out of scope

- Work the Plugin API does not offer, such as publishing a library, setting an overlay position and switching OpenType features. The [capability list](../../docs/figma-capabilities.md) gives each reason.
- `applied` means that the values were applied. It does not replace user approval, the native handoff check or a design review.
- Previews and check scores support a decision. They do not replace a real Figma render or a designer's judgment.

## Evidence

Every acceptance criterion, code and test in the canonical graph is `unverified`. Passing local tests do not raise a status. A status changes only when a receipt and an image from a run in a real file are linked. [Canonical graph](graph.json)
