# Assign design work from a prompt

Run the router on the current request from the plugin root. In a continued chat, pass the design source, languages, media and prohibitions that were set earlier with `--context`. `--prompt-file` and `--context-file` read from files.

```sh
python3 -B tools/route_design.py --prompt 'Design a bingo campaign and build an app from that design. Players collect tickets to enter a draw.' --work new-ui --exclude none --destination figma
python3 -B tools/route_design.py --prompt 'Create cinematic key art, a custom logo, harbor stamps and a collectible boarding pass for a Japanese mobile game campaign.' --context 'Support Korean and Japanese. Implement the Figma design exactly. Work locally without the Figma MCP.' --work new-ui --exclude none --destination figma
python3 -B tools/route_design.py --prompt 'Reuse the existing images and keep the font. Review only the motion.' --work other --exclude images,typography
python3 -B tools/route_design.py --prompt 'Only research the original sources of logo and icon skills.' --work research
```

<a id="state-the-decisions"></a>

## State the decisions

You understand the sentence of the user; the router only looks for words. Read the request in its conversation, then always state what you understood. Give `--prompt` the exact words of the user: the plan keeps both, in `prompt` and `stated`.

| Option | State |
| --- | --- |
| `--work` | `new-ui` for a new or redesigned screen, page, app or site, also for "I need a login screen". `other` for an edit, an asset or a review. `research` for recommendations only. `hold` if the user stopped the work. |
| `--exclude` | Every lane that the user leaves out or keeps as it is: `logo`, `icons`, `images`, `typography`, `motion`. `none` if there is none. |
| `--destination` | `figma`, or `local` only if the user excluded Figma or asked for local HTML or code. |
| `--forms` | The campaign forms that the user chose, as in `2` or `1,3`. `all` or `none` are also possible. |

A stated value wins over the words. For a value that is missing, the router uses a suggestion from the words, which can be wrong. Read `unclear` in every plan. An entry for a missing value names the option that states it: `--exclude` as soon as the words name a logo, icons, images, fonts or motion, and `--forms` for every answer that is not a bare number, a form name or "all". An entry for a stated value says that the words differ from it, or quotes a sentence with a word such as "cancel". Read that part of the request again, and ask the user if you are still not sure. A plain request to stop holds even with `--work new-ui`.

New UI and redesigns start at the [direction and review step](direction-selection.md): `direct` if one direction is concrete, `compare` if the user asked for a comparison. If the direction is unclear, look at the existing design and the request first. Then follow [fonts first and real review](design-review.md). Read the originals of Impeccable and of the web taste skill where it applies. Create the needed game roles only after real image generation. Reusing one image across widths for the same action is fine; different actions or sections each need their own purpose. If the text of a generated title or button grows, the frame around it and the content below must move with it. Routing alone gives no permission to run anything and is no evidence.

If the request includes both design and app development, check `figma_approval_before_app` and follow [design and development together](direction-selection.md#design-and-development-together). Without a request for a comparison, make one draft in Figma. Keep an explicit local-only, research or hold request within its scope. For that draft also check:

- After reading the existing design system, define colors, type, spacing and shared components first. Each state screen uses real component instances and linked variables.
- Connect annotations, the screen plan and the prototype on the same Design page. For the bingo example, check joining, getting a ticket, draw available or not enough tickets, the draw result and the return. Write the conditions for scrolling and animation in the plan and record the real playback.
- Verify the actual read with `verify-native-review`. Show the user the page, the plan and the prototype start link together, and wait for approval of that version.
- With the record of that later approval, run `admit-direct` for one draft or `select` for a comparison. `python3 -B tools/design_actions.py admit-implementation --selection SELECTION --graph GRAPH --brief BRIEF` must pass before you create the app project or change code.

If the Figma route is selected, pass `--review-destination figma` to the draft command, and to `precheck-direct` if you run it. Before you ask for a selection, `figma_direction_review` verifies the annotations, palette, variables, prototype transitions and returns on the real candidate pages. After the selection, `native_semantic_handoff` is required, whatever the wording (`SSOT` or not) and transport (local or MCP). For both the standard bundle and custom work, do the [native capture, expected contract, bindings declaration and check commands](local-design-audit.md#required-native-handoff-check), and deliver the generated screen specification and receipt. This Figma gate does not apply to a purely local path.

With `--out NEW_DIRECTORY`, the router keeps its result and the campaign check plans of the matching categories. The CLI reads cues in the text to choose the order of work, references and checks. The agent compares that with the meaning of the current brief and the available skills, then runs the chosen path. For a research-only request, return the recommended material.

| Request | Apply |
| --- | --- |
| Cinematic game introduction | Decide the key art crop, the contrast of the title and the action of the first screen. |
| Strong logo or symbol | Design a custom letterform and a small one-color symbol. After the selection, generate real source images from the same pinned game concept, and check the origin and the actual size in use. |
| Icons for controls | Make editable vector components. Check the grid, stroke width, and the use, size and touch area of each role. Do not use raster images, icon fonts or emoji. |
| Collectible stamps, boarding pass | Make stamps of different materials, and compare the chosen combination with the real output. |
| KO/JA typography | Separate headings, UI and printed numbers. Measure the real regional glyphs and line breaks. |
| Every Figma design | Complete only after native annotations on real screens and controls, component instances in use and variable bindings are read back and verified against the expected contract. This holds with or without `SSOT` wording, for local and MCP. |
| Implement Figma exactly | Read the real native nodes and exports of that document before web work starts. |

The evidence list is in [design-routes.json](../../../library/design-routes.json), with the kind and limits of each source: public skills by their authors, official platform and design guidelines, and real cases. Keep the distinctions that the request makes between download and image generation, logo and UI icon, keep and change. If several directions fit, assign to each surface the one it needs; do not mix them all on one page.

## Compare inputs in the browser

Run `python3 -B tools/serve_design_routes.py` from the plugin root and open the printed local address. It calls the same router as the CLI, without stated decisions, and shows what the words leave open. The page only shows the assignment; the work itself runs on the chosen path from the `$draftmaru` request to the agent. `--port` sets the local port.

## Choose campaign forms, one or several

```sh
python3 -B tools/campaign_forms.py
python3 -B tools/route_design.py --prompt 'All of 1, 2 and 3' --context 'Make a game web campaign: 1 anniversary event, 2 launch reveal, 3 participation promotion' --work new-ui --forms all
python3 -B tools/route_design.py --prompt 'Make only the launch reveal campaign' --work new-ui --forms 2
```

If the user answers the list with "2번이요" or "the first and the last", pass `--forms 2` or `--forms 1,3`. The three forms set the information structure and the target action. Wait for a selection between drafts only if the user asked for a comparison. Each row of `campaign_forms` has the section order, content, asset scope, main CTA and real checks.

- **Anniversary or event:** hero → program, music, gallery → event action.
- **Launch or reveal:** world and characters → a real teaser → pre-registration or install.
- **Participation or promotion:** benefits, rewards and rules first → participation → earned result → share or save.

Keep every form that was requested, and verify the purpose, assets and actions of each separately. Do not call a still picture with a play button a real teaser, and do not reduce all forms to one small game.
