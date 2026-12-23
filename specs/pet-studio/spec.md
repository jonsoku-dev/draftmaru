# Pet studio

A user who reviews with the read-only panel in Figma Design can prepare their own character. The studio works on its own and runs only when the user calls it. Personal settings do not change the approval state, profile or documents of the registered workspace. [Graph](graph.json)

- FR-001 · On an explicit call, take three 3×3 PNG sheets and produce 27 poses, 12 actions and one file. Review each pose for duplicate paws that hold a tool, the color of the tail and paw pads, and the ground line.
- FR-002 · Suggest a random name, and let the user ask for another or type one. Do not export the original photo, name or breed to the file. The studio stores the name only in the browser.
- FR-003 · Read user files as data. Check the allowed format, size, transparent margin and active cells. Access no network and no document API.
- FR-004 · The registered Design home opens with the status display and the pet room. By default the top row has two models and the bottom row has three. The remaining place is only for a pet imported from this computer. Read the values saved on the device first and restore the choice and name. The existing relay owns the connection, errors, current document and selection.
- FR-005 · Provide six rooms, background import and skin ZIPs. Event decorations follow the head of the current pet, and removing them restores the previous background. Reduced motion and speech bubble settings do not affect warnings or real connection details.
- FR-006 · Compare messages about pet settings with the current session, request and file context. Do not export personal settings to the profile, task history, remote control payload, Git or user documents.
- FR-007 · The registered studio shows read-only facts in a collapsible bar at the top and in the easel and inspector of the room: current page, number of layers, zoom, and the type, size, position, solid fill and stroke, auto layout and font of the selected layer. The viewer state never contains the text of a layer (`characters`) or a private path.
- FR-008 · Show the history of polls, requests, responses and errors with Codex as a session logbook, speech bubbles, actions that work with the 27 poses, pixel effects and props (easel, snack bowl, task trophy and logbook). The trophy shelf shows read-only badges for the milestones of the session (connection, structure scan, auto layout, component, apply, error-free completion) and a session summary. Every line, motion and display is read-only, with no chat input or second approval, and follows the reduced motion setting.

## Desktop window and iframe checks

- `REQ-PET-QA-SEPARATION` — Test the fixed 400×300 Desktop panel and the 320px Chromium iframe separately. In each, check clicks, state changes, speech bubbles and restoring settings.
- `AC-PET-QA-SEPARATION` — `tests/test_pet_room.cjs` passes the separate `400x300` and `320px` Chromium contract tests. This is not a measurement of the real Figma Desktop window.
