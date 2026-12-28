# Changelog

Each entry follows the [changelog format](CONTRIBUTING.md#changelog-format). Speeds compare the same machine before and after the change.

The public history starts at 1.13.0. Commits, tags, PRs and Releases of 1.12.0 and earlier are not public. The entries for 1.9.1 to 1.12.0 describe those changes so that you can judge them without the commits. Versions up to 1.9.0 are not listed.

## 4.5.0 · 2026-12-28

The last version from this repository. It removes the simplifications that earlier versions left on purpose, and lets one command make another repository the home of Draftmaru.

- Areas: startup check · tools · panel · docs · tests
- Changes:
  - **Added** `tools/set_home.py OWNER/REPO`. It makes your repository the original: installs are then compared with its releases and updated from it. The [handover guide](docs/handover.md) has the steps, also for a private repository, and lists the limits that remain with their reasons.
  - **Added** the attribute `data-element-id`, with which any app can mark its elements for the live comparison with Figma. Before, only the example app could be compared.
  - **Fixed** the loss of an edit that someone makes while a batch runs. When a batch failed after an operation that only the undo of Figma can take back, such as deleting a layer, it could overwrite text, places and instances that someone had just changed.
  - **Fixed** variables for a width or height that had no effect. Figma keeps the size of a side that hugs or fills. The side now becomes fixed first. Component kits bind the sizes of their instances again.
  - **Fixed** the design check for slanted layers. It took the box around such a layer for the layer itself, and reported overlaps that nobody sees. The offline preview also measures layers inside a slanted frame.
  - **Fixed** the value of a variable that points to another collection: it now uses the mode that is set for that collection.
  - **Improved** the design check of text. It takes the place of the letters and the number of lines from Figma, not from an estimate.
  - **Fixed** the capture of web pages with several open dialogs or popovers. They now lie in the order in which the browser shows them. Plain buttons and fields of the dark color scheme get their colors, and a control with a radius of 0 gets the border of its CSS.
  - **Fixed** the size of a PDF page whose box or rotation comes from the page tree.
  - **Fixed** two defects of the browser that captures pages: a stop signal now closes every open browser, and a long `TMPDIR` on Linux no longer prevents its start.
  - **Fixed** a program that went on after a time limit or an interruption. On macOS, a child that a program started in that moment missed the signal, in 6 of 1,080 tries. This concerns generated apps and tests, and the maintainer tools.
  - **Fixed** generated tests in a temporary folder that does not allow programs to start.
- If you patched your copy: design operations now set `layoutSizingHorizontal` or `layoutSizingVertical` to `FIXED` when they bind that side to a variable and you do not name it. To move your copy to its own address, use `tools/set_home.py` instead of editing the files.

## 4.4.8 · 2026-12-28

A web import no longer gives up while Figma still works, and an answer that comes late still counts.

- Areas: panel · tools · docs · tests
- Changes:
  - **Fixed** imports that ended as `uncertain` after 120 seconds although Figma was still working. The panel now says every 10 seconds that the task runs, and the wait goes on for up to one hour.
  - **Fixed** the loss of a late answer. macOS almost stops Figma while the screen is locked, and the wait can still end then. The answer that comes after you unlock the screen now settles the write, as long as nobody has read the page back before. The error names this cause.
  - **Fixed** the wait after Figma started the plugin again in the middle of a task. The task now ends as `uncertain` when the new start reports, and the error says why.
  - **Fixed** a result that was lost when the local server did not answer once. The plugin now sends it up to three times, and the server takes it once.
  - **Fixed** the loss of a layer that someone put inside a new frame when a run failed. After a failed web import the frame stays with it. After a failed design import, direction review, component family or refactor, the layer moves to the page and keeps its place. A copied layer with a Draftmaru mark also stays.
  - **Fixed** the text of a component label with several styles. When an update failed, the label got only one of them back.
  - **Fixed** the capture of web pages: a capital letter no longer appears inside a word such as `<b>Hel</b>lo`, an open dialog inside a web component is found on the back of a flip card, and an SVG picture without `.svg` in its address keeps its border.
  - **Fixed** the start check of a maintainer review. It crashed when the workspace held a direction review, because such a task has no Figma file until it runs.
  - **Improved** the device comparison: when an Android device had several languages, the result now names those that you must add again.
  - **Improved** the web import, which digests an unchanged frame only once.
- If you patched your copy: `figma_control.py` accepts a result after the deadline for a write that is still `uncertain`.

## 4.4.7 · 2026-12-28

A web import keeps what people do on the page meanwhile, and the start in Codex no longer waits for a download that Draftmaru does not need.

- Areas: panel · installation · docs · tests
- Changes:
  - **Fixed** the loss of imported frames. When someone changed one imported frame during the last read, the import removed all other new frames, styles and variables. Everything now stays, and the error names the changed frame.
  - **Fixed** a web import that failed because someone had only moved an imported frame. A repeated import also accepts the moved frame. This needs a new mark on imported frames, so 4.4.6 and older versions see a frame of this version as edited, and keep it.
  - **Fixed** a wrong success of the web import. A change to the blend mode, auto layout, size limits, grids or variable mode during the last read is now reported.
  - **Fixed** a preserved frame that lost its variables and styles when a web import failed. They now stay with the frame. A style or variable that nothing uses can stay behind too.
  - **Fixed** the loss of layers after a failed design import or direction review. A top layer without a Draftmaru mark now stays, and the new page stays with it. A layer that someone put inside a generated frame is still removed with that frame.
  - **Fixed** the wait of about 20 seconds at every start in Codex 0.180.0, which downloaded its remote plugin catalog first.
  - **Fixed** a setup and an update that waited without end when a codex command did not answer. They now stop after 300 seconds and say so.
  - **Fixed** four defects of the maintainer tools: a stopped check left a locked worktree, a stopped test left temporary folders, the check failed under `nohup`, and the tests of a full disk damaged seven coverage files.
- If you patched your copy: None

## 4.4.6 · 2026-12-27

Placing assets, syncing tokens and the device overlay no longer lose or hide a change that someone else makes while Draftmaru works.

- Areas: panel · docs · tests
- Changes:
  - **Fixed** a wrong success when assets are placed. When someone changed a placed layer while the run was still checking it or placing a later item, the item was reported as `ok`. The run now fails, gives this item the status `conflict`, and names the layer and the field. The change stays.
  - **Fixed** the removal of a placed layer after an error. It also removed a layer that someone had just edited, and a layer whose neighbor someone had only moved. An edited layer now stays, and a moved neighbor is no error.
  - **Fixed** a lost list. When the open page changed in the middle of a batch, the error did not say which layers were already placed. The receipt now lists every item.
  - **Fixed** a wrong success of the token sync. A variable that someone changed during the last read of the components was reported as synced, and a sync marker that someone else had written was replaced. Both are now reported as a conflict and stay.
  - **Fixed** the device overlay. When Draftmaru replaced or cleared it, it also deleted layers that a person had put on it. These now move to the page and keep their place.
- If you patched your copy: None

## 4.4.5 · 2026-12-27

When someone changes the page while an operation reads it at the end, the operation now says so. Before, it reported the changed value as applied.

- Areas: panel · tools · docs · tests
- Changes:
  - **Fixed** a wrong success. After their last write, the cleanup of an existing page (refactor), theme, adoption of variables, prototype flow, platform review, component lab, component families, graph review board and web import read the whole page. A change of a value that they had just written, made during this read, was reported as applied. The operation now fails, names the layer or the variable, and keeps the changed value. Other edits in the same moment, such as a moved frame or a new layer beside it, still count as success. Only the web import still fails when someone moves an imported frame. After the conflict, read the page again before the next edit.
  - **Fixed** the way back of the prototype flow. It now also removes the starting point that it added, unless someone renamed it.
  - **Fixed** the graph review board, which reported `rolled-back` for a board that stayed on the page because the read after it failed.
  - **Changed** `figma_refactor.py verify`. With `--apply-result`, it lists each conflict of the apply as `apply-conflict` and fails.
- If you patched your copy: the comparison is in the new file `figma-bridge/native_last_read.js`, which `tools/native_edit.py` puts into every plan.

## 4.4.4 · 2026-12-27

Comparing the picture of a design with a screenshot of the running app takes less time and gives the same result.

- Areas: tools · tests
- Changes:
  - **Changed** the picture layer of the device comparison (`tools/design_device_diff.py`). It scores tiles that look the same only once, because a screen repeats its background and letters. The similarity, the marked areas and the heat map stay the same to the last digit.
  - **Metrics delta** for `diff_visual_frames`, median of 20 runs with Pillow: a 600 × 900 picture with a changed badge and button 32.4 ms to 8.8 ms, an unchanged phone screen 6.2 ms to 3.4 ms, another layout of that screen 97.1 ms to 34.7 ms, a 1170 × 2532 screen with a changed scroll bar 90.2 ms to 42.3 ms, and a 1200 × 760 screen with inverted colors 579 ms to 111 ms. Without Pillow these were 1.7 to 4.6 times as fast. A picture with many different tiles needs up to about 4 MB more memory.
  - **Added** a test that compares the result with a plain count of every pixel, with and without Pillow.
- If you patched your copy: the loop of `diff_visual_frames` in `tools/device_diff_imaging.py` moved into `_diff_tiles` and `_score_tile`. The function takes the same arguments and returns the same fields.

## 4.4.3 · 2026-12-27

When a layer or a field is not one that the exact edit (`native-edit`) can change, the refusal now names the command that can. It also no longer reports success for a text that someone moved to another component while the edit was still reading the page.

- Areas: panel · skills · tools · docs · tests
- Changes:
  - **Fixed** a dead end of the exact edit. It changes the font size, font family, color, side padding and corner radius of a local main component and of the text in it. For any other layer, such as a normal frame, an instance or a text directly on the page, it stopped without a way forward. `claude-haiku-5-5` gave up there in one of its two editing runs of the [model benchmark](docs/model-benchmark.md). The refusal now names `tools/design_ops.py run`. A refused plan changes nothing in Figma. A refusal for another reason, such as a color that comes from a style or a text with mixed fonts, still names no command.
  - **Fixed** the message for a text plan without the ID of its component. It now says to set `main_id` for text inside a local main component, to leave it out for fields of the component itself, and to use `tools/design_ops.py run` for other text. A field that the exact edit does not support, such as the words of a text, gets the list of supported fields.
  - **Fixed** a false success. When someone moved a text to another main component during the last read of the page, the edit reported it as applied. It now checks the component and the value of each text again after that read. When one no longer fits, it stops, restores its other edits and reports the conflict.
  - **Added** details to that conflict. It leaves the moved text alone, shows the value that the text has at that moment, and names the variable or style link that the edit removed. It says that the text can still have the new value, so read the page again before the next edit.
  - **Changed** the font check before a text edit. It looks for each font once per text layer and no longer copies the whole font list. Each layer still gets a fresh list, so a font that disappears between two layers stops the whole edit before the first change.
  - **Metrics delta** for 32 text edits with a simulated 2,048-font catalog was 2.056 ms to 1.417 ms median including readback. See [measurement scope](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.3/RELEASE_NOTES.md#font-validation).
  - **Changed** the skill and the [guide](docs/guide.md) to say which edits belong to `native-edit` and which to `design_ops.py`.
  - **Changed** the [model benchmark](docs/model-benchmark.md) to 48 runs on 4.4.2, and corrected in the entry of 4.4.2 below how often `gpt-6-luna` finds Draftmaru.
  - **Added** 12 tests: refused layers, plans with a wrong ID or field, a font that disappears, text that moves before the write, during the read after it and during a rollback, and a result folder that another run makes first.
- If you patched your copy: None. The plan format did not change. If your code compares the text of a refusal, note that the messages in `figma-bridge/native_edit.js` and `tools/native_edit.py` have new words, and that a conflict can have the new field `removed_links`.

## 4.4.2 · 2026-12-26

Small Codex models now find Draftmaru by themselves in most cases when a request names Figma. On Linux, the tests of generated apps run again with a Codex from npm.

- Areas: skills · tools · docs · tests
- Changes:
  - New entry skill `read-and-edit-open-figma-file`, which only leads to the main skill. Codex 0.176.0 and newer shows a model the names of the skills without their descriptions, and the name `draftmaru` does not say that it works in Figma. `gpt-6-luna` answered that it has no connection to Figma. With 4.4.0 it drew and edited in the [model benchmark](docs/model-benchmark.md), but it did not find the skill in either request to only look at the page. With the new name it opened it in 18 of 18 requests to draw or edit, and in 118 of 149 requests to only look at the page or to import a web page. When it still says that it has no connection, name the skill with `$draftmaru`. (This entry in the release said 0 of 30 before and 48 of 48 after. The 48 were not measured with the installed plugin, and the kinds of the 30 were not recorded.) `$draftmaru` works as before, and Claude Code does not list the entry.
  - Skills `python-modular-architecture` and `verify-change-invariants`: Codex opened them for ordinary Python work in other projects. It now opens them only when you name them.
  - Tests of generated apps on Linux: with a Codex from npm, no test ran. Its launcher did not find Node, and its sandbox made Node drop the output of the tests, which Draftmaru reported as "Node v26.7.0 is too old". A test file that ends before its tests is not reported as an old Node any more either.
  - Recording a carousel on Linux: a swipe to the right went back in the history of the browser, and the recording stopped with "Drag did not settle".
  - Web page import on Linux: a stopped import left files of the browser in the temp folder.
  - `tools/check.py`: three tests failed on a computer whose own Python has no Pillow, although the check installs it.
- If you patched your copy: None

## 4.4.1 · 2026-12-26

A benchmark shows how well the models of Codex and Claude Code work with Draftmaru, and the setup names both hosts.

- Areas: tools · docs · tests
- Changes:
  - [Model benchmark](docs/model-benchmark.md) (`tools/model_benchmark.py`): eight models draw a screen, edit a card and review it in a real Figma file. A program compares the layers before and after each run and writes the table. You start it yourself, because it uses your Codex and Claude plans.
  - Setup page and command: the texts name Codex and Claude Code. They named only Codex, also after an installation in Claude Code.
- If you patched your copy: None

## 4.4.0 · 2026-12-26

A new user now starts with their own work: one command puts a web page into Figma, and Draftmaru suggests a first task from the present project. The example apps are gone. Many defects that lost work, stopped it or reported something false are fixed.

- Areas: plugin core · panel · startup check · skills · tools · library · docs · tests
- Changes:
  - First task (`tools/first_task.py`): ask "Look at what I am working on and suggest a first task". Draftmaru looks at recently changed screen files, the start script, the web servers that run in the project and what you wrote in the last chats about it, and offers up to three tasks. It reads only the chats of the app that you use, on your computer, and starts nothing before you choose. [What it reads](PRIVACY.md)
  - Web import in one command (`tools/import_page.py URL`): it puts a web page, a page on `localhost` or a local HTML file into the open Figma file as a new frame with editable layers. The first run asks you to close the Draftmaru window and open it again, and says where to click. The next command then finishes and gives a PNG of the frame. In Codex, the command runs outside of the sandbox, and the message says how. [How to use it](docs/guide.md#import-page)
  - Web import, what stops it: the command does not accept cookie banners, sign in or get around bot checks. When it recognizes a sign-in, a bot check or an error page in place of the content, it stops and says so. A picture, style sheet or stream that never finishes loading, or a damaged picture, no longer stops it.
  - Web import, whole pages: up to 5,000 layers arrive, where 1,500 used to stop the import. A longer page arrives from the top down to the limit, and the result says how much is missing. A page behind an open pop-up arrives to its end, with the pop-up in the frame. Sections that show only while you scroll arrive too, and so does a page that scrolls in one large inner area.
  - Web import, what is missing: the result lists it with the largest area first, and says what to do next. Places without an editable form in Figma, such as an embedded page or a WebGL canvas, arrive as a picture, as far as about 12 seconds allow. Fonts that Figma does not have are replaced with Inter.
  - Web import, pictures: WebP, AVIF and GIF files and very large pictures are drawn anew, because Figma does not take them as they are. Photos arrive upright. Pictures are scaled down when a page has more than 8 MB of them. A page can have more than 256 pictures. `object-position` and `object-fit` keep the place that the page shows.
  - Web import, looks: several gradients behind one box, gradient text, blend modes, background blur, ovals, striped table rows, star ratings, ticks and knobs of form fields, counters, list numbers, words in SVG charts and more SVG files arrive as the page shows them. Two causes that failed a whole import are fixed: text with a see-through color variable, and a grid with one column.
  - Removed: the example apps Little Hands, Idea Notes, Atlas, Morrow and Paper, with `tools/starter_cta.py` and `tools/run_local.py`, which only served them. `tools/check.py` needs no Docker any more.
  - Refactor command (`tools/figma_refactor.py`), what becomes a component: only blocks whose properties and variables agree in the reading, including the place of inner layers, icon shapes, rotation, blend mode, one-sided borders and mixed text styles. Only the place of the block, and the text and visibility of the layers directly in it, can differ. Other blocks stay as they are, and so do blocks that a link on the page opens. A text gets a new text style only when the style changes nothing else in it.
  - Refactor command, during the run: it stops before it changes anything when a layer changed after the plan, and names the layer. Each new instance is compared with its block, by values and, when Figma gives the pictures in time, by picture. If they differ, the block stays as it was and the result names it. Fixed layers of a scrolling screen stay fixed.
  - Refactor command, check: `verify` fails when an instance shows another value than its block did. It gives `partial` with exit code 3 for fields that the reading does not have. It accepts the fast reading that the guide asks for. A plan for a page with more than about 300 layers can now be prepared. A page reading from an earlier version gives no components and no text styles: read the page again.
  - Your decisions: Codex and Claude Code pass to the planner whether you want a new screen, what to leave out, Figma or local, and which campaign forms. So "skip the icons", "아이콘은 빼고" or "アイコン抜きで" leaves the icons out, and "2번이요" plans one form. If a decision is not stated, the plan names what is open and the option that states it, for example always when a request names a logo, icons, images, fonts or motion.
  - Holds and stops: a brief that mentions a cancel, stop or pause function, such as "Buttons at the bottom: Cancel and Pay", no longer puts the work on hold. A plain stop ends the request, now also in Japanese. When a later message can mean a stop, the check asks once and quotes it.
  - Choosing a direction: a comparison in Figma shows the links of every draft, and your answer is accepted as a message and on a question card. If you stop the work or exclude Figma afterwards, the choice is no longer valid until you choose again. "The design is final" approves a design for app work. More ordinary ways to ask for one design are accepted in English, Korean and Japanese.
  - Brief audit (`tools/audit_brief.py`): it lists every heading, file and line that it skipped because the name looks old, such as "Order history". With `--current` and that name, it checks the rules there.
  - Device runs, app checks and design comparisons have three results: passed (exit code 0) only when every check that was asked for ran, failed (1) when a check found something, and unverified (3) when something could not be checked. The result names what was missing. A web page that answers with an HTTP error fails. A step fails when the app stopped or the home screen is there. A tap that changes nothing within 2 seconds makes the run unverified, and a tap outside the screen is refused. After a run with an agent, theme, text size and language return to their earlier values.
  - Release sign-off: approved only when every target passed. `verify-signoff` judges the targets again, so a receipt of an earlier version with an unobserved target is now unverified. The review page saves each receipt in the `signoffs` folder of the workspace.
  - Test steps made from prototype links find a button by its element ID or by the text in it, also when it is on the screen more than once in the same order as in the design.
  - Token and graph sync: after a token pairing or a repair is applied, the same task can read the page, so the pairing can be finished. `figma_follow.py --apply-clean` takes over a new value of a variable that sets a corner radius, a font family or an instance swap. The result of a native edit names the variable and style links that the edit removed.
  - Asset exchange: an SVG with short colors such as `#fff` can be placed, and an export from a page that the connected plugin watches is accepted.
  - Screens (`design_patterns.py`, `design_craft.py`): a screen that you build again with a part left out no longer mixes its layers, and the run names what stays on the canvas. `design_craft.py theme` and `ops` accept `--single-mode`.
  - Building an app from a draft: when the last check refuses the app, the message names what is missing, and `promote_idea.py --finish` can run again.
  - Setup and startup: with two Figma files open after an update, reopening the plugin in one of them is enough. The setup no longer stops again and again when the installed code differs from the release with the same version number. Updates also finish when they start in the folder of the installed plugin, and no longer leave you without the plugin. When an unfinished write holds back an update, the message says how to settle it. A local copy with its own name or version runs with a notice.
  - Claude Code: the installation guide gives the commands that really update Draftmaru.
  - For maintainers: `main` moves only together with the tag of a release, and the push hook checks it. Codex installs from `main`, so a later commit reached users as other code with the same version. `tools/check.py` also passes when the push hook runs it for a new commit.
  - When you update from 4.3.0, if the plugin is gone afterwards, run the setup command of the [installation guide](docs/installation.md#quick-setup) again. The startup check of 4.3.0 can lose the plugin when it finds the update while it runs inside the folder of the plugin. Your workspace stays.
  - When you update from 4.3.0, if you built a screen with an empty list or with `sections` in 4.3.0 or earlier, delete that screen in Figma before you build it again. Otherwise its old layers are mixed into other sections.
  - When you update from 4.3.0: scripts that read the exit code of a device run, a design comparison, `figma_refactor.py verify` or `verify-signoff` need to handle 3 for unverified.
- If you patched your copy: a starter button plan that an earlier version saved is refused. Component family plans still work. `library/`, `figma-bridge/` and most planners changed, so compare your changes with the `.diff` of the Release.

## 4.3.0 · 2026-12-26

About 370 fixes from a systematic search of the whole repository, and about 30 changes that only remove unneeded code. Nearly every error was reproduced before it was fixed. Most were wrong results and misleading messages. Another large group is commands that did not recover after an interruption or a full disk.

- Areas: plugin core · panel · startup check · skills · tools · library · docs · tests
- Changes:
  - Web import, layout (`tools/web_design_capture.js`): a page is no longer cut off after the first screen when only its body has `height: 100%` and `overflow-x: hidden`. Text, borders and corners in a scaled box arrive at the size that the page shows. Tables with `border-collapse` have lines of the right width. Right-to-left text and placeholders keep their place. An open modal dialog or popover lies on top.
  - Web import, looks: CSS color variables get their real color when they are written as hex, by name, or with percent or angle units. Text with a vertical gradient keeps it. `<pre>` keeps its indentation. A star rating that `::before` or `::after` cuts off shows the right number of stars.
  - Web import, stops: one large shadow, a CSS variable with a dot in its name, an emoji in a label or a picture over 3.3 MB no longer stops the whole import. All pictures and videos of one import together may still have at most 8 MB.
  - Web import, limits: more things that the import cannot draw are now listed. Examples are elliptical corners, which are drawn round, the tick or knob that `::before` or `::after` draws on a checkbox or switch, unevenly scaled boxes and text with a radial gradient.
  - Web import, repeated: a second import no longer overwrites the color variables of the first one.
  - Refactor command (`tools/figma_refactor.py`, `figma-bridge/native_refactor.js`): extraction no longer replaces cards that differ in color, opacity, size, type style or nested text with copies of the first card. It does not compare the place of the layers inside a card, icon shapes, blend modes or borders on one side, so check such cards. A frame gets no Auto Layout when that would move a layer by more than 2 px. Your own variables on corner radii, text fonts and frame sizes stay bound, but a card that becomes an instance takes the bindings of the first card. A failed run restores the size, gaps and padding of frames.
  - Design import (`tools/figma_bridge_handoff.py`, `figma-bridge/code.js`, `figma-bridge/semantic_tokens.js`): components with several variant axes and tokens with modes can be imported. More mistakes are refused before the import starts, with the reason. Some, such as a missing font, still show only in Figma.
  - Component families (`tools/design_system.py`, `figma-bridge/semantic_components.js`): plans that Figma always refuses, such as a family with two axes, are refused when you prepare them. A failed update restores text color and size.
  - `design_ops.py`: a failed batch now also takes back several mode names, shared data keys or motion tracks of one object. A misplaced key of a reaction is an error now. Before, the transition was missing without a message.
  - Drafts and directions: a choice on a question card counts when the card shows the selection prompt or plainly asks which direction to use. A request such as "design an order cancel screen" no longer pauses the work. Plain English and Japanese requests such as "Design a login screen" get the design review. Week calendars, member profiles and onboarding no longer drop content, and more than five tabs are refused with a message.
  - Lint (`tools/design_lint.py`): fewer false findings for layers turned by 90, 180 or 270 degrees and for text with several sizes. The quality gate (`tools/design_quality.py`) breaks Korean, Japanese and Chinese lines more like Figma.
  - Offline preview (`tools/design_preview.py`): it follows Figma more closely for groups, rescaled icons, single corners, and values that are set over a style. A text with a text style still keeps its old size after `rescale`.
  - Review studio: the Figma picture is shown, decisions that are saved at the same time are all kept, and sign-off works after every issue is approved.
  - Device farm (`tools/device_farm.py`): a run now fails when Chrome cannot open the page, when a tap on a named web element does not reach it, and when a check is misspelled. Light and dark runs of one device no longer mix. Ctrl+C ends the run before the next step and gives the device its theme and text size back. With an agent, it sets the light theme and the normal text size.
  - Native app checks (`tools/native_app_verify.py`, `tools/device_farm.py`): on Android, a check fails when the app crashed or is not on the screen after it was opened. Without an agent, the device farm can open an app and save screenshots on a real iOS Simulator. Taps, typing and checks of the content still need an agent.
  - Control server and workspace: most messages of `figma_control.py` name the wrong argument, the busy port or the full disk. An unknown outcome blocks the next write also when the disk was full. A large change journal no longer blocks the workspace.
  - Setup and startup: stopping the automatic Codex update no longer removes the plugin. Setup refuses a busy `--port` before it changes anything. Copies of failed updates no longer pile up.
  - Metrics (`tools/metrics/`): sources and metrics that you exclude stay out of every sink. A stricter privacy mode also applies to the values that the server already holds. Waiting events survive a change of the settings, and `enabled: false` stays off when another setting is wrong.
  - Interrupted commands: most commands that write files leave no half-written file or folder, so you can run them again.
  - Panel: keyboard focus returns after a window of the pet room closes, and a pet name that is too long shows how it will be saved.
  - Bundled documentation (`tools/open_docs.py`): the search field accepts Korean and Japanese typing.
  - Example apps: fixes for orders, drafts, returns, sign-in and class sessions.
  - Coverage (`tools/coverage_check.py`): `tools/check.py` measures which Python and JavaScript lines of the plugin the tests run, also for files that run inside Chrome. It fails when a file gets more than three extra lines without a test. JSX, the example apps and scripts that run only in Figma are not measured.
  - Improvement loop (`docs/improvement-loop.md`, `tools/improvement_loop.py`): how these errors were found. It ends at fixed limits, and Codex and Claude Code can run it again.
  - Not covered: the search ended after five rounds, and the last one still found errors that matter. Seven known findings wait for a decision or another attempt. Among them: some sentences that exclude icons, or that say "not in Figma", are misread, and an answer such as "2번이요" to the campaign form menu selects all forms.
- If you patched your copy:
  - Refresh the workspace once, because the panel code changed.
  - Approve again: a visual difference is now approved for one screen, an overlap for one pair of elements on one screen, and a device farm run only for the exact devices and browsers in its plan.
  - Correct what is refused now: misspelled checks in a device matrix and misplaced reaction keys in a `design_ops.py` document.
  - `tools/runtime_authority.py` and `tools/panel_authority.py` are gone. No command used them.
  - `tools/check.py` installs `requirements-coverage.txt` by itself. To run `tools/coverage_check.py` directly, install it in the test environment.
  - For a running Little Hands deployment, run `deploy/grants.sql` again. Without it, one wrong password makes sign-in fail.
  - The text of this entry was corrected after the release. The `CHANGELOG.md` in the 4.3.0 files claims more than some fixes do.

## 4.2.1 · 2026-12-26

One undo in Figma now takes back one Draftmaru run. Before, it could take back several.

- Areas: plugin core · docs · tests
- Changes:
  - Undo (`figma-bridge/workspace_control.js`): each run that changes the file is now its own step in the undo history of Figma. Before, one ⌘Z after two web imports removed both. The same was true for drafts, the refactor command, imports and device overlays. `design_ops.py` was not affected.
  - Guide (`docs/guide.md`, Clean up an existing page): it now says how to compare the page after an undo, and which read that needs.
- If you patched your copy: refresh the workspace once, because the panel code changed.

## 4.2.0 · 2026-12-25

A second import into the same Figma file no longer fills the style list with copies. The repository has no GitHub Actions any more: one command runs every check on your computer.

- Areas: plugin core · tools · docs · tests
- Changes:
  - Shared styles (`figma-bridge/native_style_token_helpers.js`): web imports and the refactor command use a saved text, effect or grid style again when its values are the same. Drafts do this for effects and grids. Before, each import made new copies, because Figma returns a saved style with rounded numbers and added defaults. A style that you changed is left alone, and the import makes its own.
  - Refactor check (`tools/figma_refactor.py`): after an undo, a style that was in the file before the run no longer counts as left behind.
  - Not covered: copies that earlier imports left in your file stay there.
  - Checks (`tools/check.py`): this new command runs the checks of the workflows and the end-to-end tests on a clean copy of a commit. The `pre-push` hook runs it. The example app is checked with Docker when it changed.
  - Leak check (`tools/publish_guard.py`): a push such as `git push origin "HEAD@{1 hour ago}:refs/heads/x"` is now scanned. Before, a local name with a space skipped the check.
  - Removed: `.github/workflows`, `library/delivery` and `tools/delivery_config.py`. `tools/plugin_manifest.py --write` now also writes the plugin name in `.agents/plugins/marketplace.json`.
  - Not covered any more: no Linux or Windows machine runs the checks, Python and Node are the versions of your computer, and a PR from another person is not checked until someone runs the command on it. The Windows check is now a [list of steps](docs/maintenance-verification.md#windows).
- If you patched your copy: refresh the workspace once, because the panel code changed. Replace `tools/delivery_config.py --write` with `tools/plugin_manifest.py --write`. If you use the reusable workflow `fork-release-lineage.yml`, keep the commit SHA that you pinned, or [run the checker yourself](docs/release-lineage.md#git-lineage). If you want CI in your fork, run `tools/check.py` in a workflow of your own.

## 4.1.0 · 2026-12-25

Imported web pages now keep their icons, colors, fonts and lines, and a pink mark shows what could not be imported. The errors were found by comparing public pages with their imports.

- Areas: plugin core · tools · skill · docs · tests
- Changes:
  - Web import, marks (`figma-bridge/web_design.js`): what cannot be imported gets a pink box in its place, with the reason and the ID in the layer name. All boxes use one shared component. Before, the place was empty and only the import result named it.
  - `design_ops.py look --list not-imported`: Codex and Claude Code read these marks from the open file and tell you what is missing and how to fill it.
  - Web import, icon fonts (`tools/web_design_capture.js`): an icon font is now found by how it draws a word, not only by its name. Before, the icons of Google Fonts arrived as cut words such as `fo`.
  - Web import, linear gradients (`figma-bridge/web_design.js`): a linear gradient behind a box becomes an editable fill. Before, the Bootstrap header lost its color, so its white icons and text could not be seen.
  - Web import, turned icons (`tools/web_design_media.py`): the arrow of an open accordion and other turned SVG icons are now drawn.
  - Web import, links (`tools/web_design_capture.js`): a link around taller `<code>` text no longer stops the whole page.
  - Web import, fonts: when Figma does not have a font, Inter keeps the weight.
  - Web import, shadows: the soft shadow of a box without a fill is left out and listed, because Figma draws it around the icons inside. A shadow without blur becomes a line, unless the page already has the largest number of layers.
  - Web import, fades: a radial gradient to `transparent` no longer turns gray.
  - Web import, SVG logos (`tools/web_design_media.py`): gradient stops such as `.5` are accepted, numbers such as `1.2e-08`, the standard `DOCTYPE` line and simple masks are accepted, and a `filter` in an SVG is left out and listed. Before, the whole logo was missing.
  - Web import, closed `<details>`: the hidden text no longer arrives on top of the page.
  - Web import, wrapped inline backgrounds: each line gets its own background. Before, one box covered the text of both lines.
  - Web import, gaps (`tools/web_design_canvas_crop.py`): `--canvas-id` can now also replace an icon font image.
  - Web import, lists: bullets, numbers and the triangle of `<details>` are now drawn. Before, they were missing without a note.
  - Web import, variable icon fonts: a filled icon stays filled when the page's style sheet gives the font file.
  - Web import, order: an icon placed over a card or an input no longer lies behind it.
  - Web import, links and buttons: a badge or a colored word inside a link keeps its look, and hidden words are no longer shown.
  - Web import, corners: a box can have four different corner radii, and a radius in percent follows the size of the box. Before, the top left radius was used for all corners.
  - Web import, borders of SVG files: an `<img>` with an SVG file keeps its border and padding.
  - Web import, hyphens: a word that the browser splits with a hyphen keeps its two lines.
  - Web import, hints: a placeholder keeps its opacity.
  - Web import, gaps: embedded pages (`<iframe>`) and controls drawn by the browser, such as sliders, are now listed as left out. Invisible skip links are no longer drawn.
  - Web import, radial gradients: the background color no longer covers the gradient.
  - Web import, paint order: an open menu lies over the next section, a glow or a marker line with a negative `z-index` lies behind its card, and a floated picture lies over the backgrounds around it.
  - Web import, buttons: the outline that a button draws with `box-shadow` is kept, the empty box for the click effect of MUI no longer breaks a button, and a label with a line break keeps both lines.
  - Web import, wrapped links: a link or button with two lines of text keeps them. Before, it became one long line that ran out of its card.
  - Web import, rings: several shadow lines around one box arrive in the right order.
  - Web import, pictures: an `<img>` keeps its padding and round border, and an SVG file that has only a `viewBox` keeps its size.
  - Web import, gradients: `oklab`, `oklch` and `color-mix()` colors are converted by the browser. A gradient on a turned box is listed instead of drawn the wrong way.
  - Web import, SVG masks: holes (`evenodd`) and the bounds of a mask are kept.
  - Web import, safety (`tools/web_design_media.py`): a comment can no longer hide a `DOCTYPE` or `ENTITY` in an SVG, and a long broken comment or color no longer stops the command for minutes.
  - Web import, text: underline, strikethrough and italics are kept. Before, links lost their line without a note.
  - Web import, font names (`tools/web_design_capture.js`): the import uses the font that the browser drew, not the first name in the CSS list. The system font becomes SF Pro or Segoe UI when Figma can draw it. The import first draws a sample, because Figma can list a font and draw nothing with it.
  - Web import, replaced fonts (`figma-bridge/web_design.js`): the letter spacing of the replacement brings lines back to the width in the browser. Before, the wider Inter ran into the next word. Lines in Korean, Japanese and other scripts keep their own spacing.
  - Web import, button labels: an empty box inside a button no longer moves the label to the left edge.
  - Web import, plain controls: a button or input without a style of its own gets the thin round border that Chrome shows. Before, it got a thick square one.
  - Web import, submit buttons: the label of `<input type="submit">` is imported. Before, the button was empty and the label was listed as left out.
  - Web import, line breaks (`figma-bridge/web_design.js`): a line that is up to 4 px wider in Figma keeps the line break of the browser.
  - Not covered: the fill of a variable icon font from another site, such as the Google Fonts style sheet, and picture bullets, right-to-left lists and unusual counters. The capture lists them.
- If you patched your copy: refresh the workspace once, because the panel code changed. The hash of `figma-bridge/web_design.js` in `library/figma-api/coverage-baseline.json` changed.

## 4.0.0 · 2026-12-25

Icons from a web page now arrive in Figma with their shape and place. The names of saved data, settings and variables are now the same everywhere: `draftmaru`.

- Areas: all
- Changes:
  - Web import, place (`figma-bridge/web_design.js`): an icon in the middle or at the end of a flex box no longer jumps to the top left. When auto layout would move or resize a layer, the frame keeps the measured positions without auto layout.
  - Web import, missing icons (`tools/web_design_capture.js`): sprites (`<use>`), gradients, clip paths, open shadow roots, icon fonts, `::before` and `::after`, CSS masks and `data:` URLs are now captured. An icon font glyph becomes an image.
  - Web import, wrong icons: a CSS background keeps its size and position instead of filling its box behind the background color. An SVG keeps its line width, round line ends, padding and rotation.
  - Web import, files (`tools/web_design_media.py`): SVG files with `stroke-linecap`, class rules, `style` attributes or `rgba()` colors are no longer refused.
  - Web import, one bad layer (`tools/web_design_source.py`): a frame larger than Figma allows is cut outside the screen, and an SVG that the rules refuse is left out. Before, one of them stopped the whole page. The command lists them in `changed_layers`.
  - Web import, colors: `color(display-p3 …)` and other color spaces are converted by the browser.
  - Web import, gaps (`tools/web_design_canvas_crop.py`): `--canvas-id` now also fills an SVG that has no vector form, from your screenshot.
  - Import result: `last_text` tells `partially-visible` and `outside-viewport` from `missing`. A text that the page itself cuts at the edge is no longer reported as missing. Each font replacement has a `reason`.
  - iOS check (`tools/native_app_verify.py`): a run waits up to 8 seconds for the first drawn screen. The result has `judged` and `blank_screens`, because a passed run without a view tree proves only that the screenshots were saved.
  - `figma_control.py run --operation apply`: when only one of `--plan-sha256` and `--selected-id` is given, the message names the missing one.
  - Not covered: sprites in another file, `text` and filters inside an SVG, closed shadow roots, masks from PNG files, repeated background tiles and gradients over a picture. The capture lists what it left out.
  - Names: schema IDs, plugin data keys, environment variables, metric names, the folder `.draftmaru` in a project and the folders `~/.config/draftmaru` and `~/.local/share/draftmaru`.
  - Daemon (`tools/figma_daemon.py`): binary frames start with `DMBL`.
  - Tokens (`tools/live_token_bridge.py`): generated CSS variables start with `--draftmaru-`.
- Breaking changes:
  - 4.0.0 does not read what 3.1.0 or earlier saved: workspaces, drafts, graphs, settings and pets. Create a workspace with the setup command and register its entry in Figma.
  - The Git history was rewritten, so every commit ID changed and the Releases of 3.x were withdrawn. Clone the repository again. A fork made before 2026-12-25 cannot merge 4.0.0: copy your changes to a new clone.
  - Layers that 3.1.0 or earlier drew stay in your Figma files, but the plugin no longer knows them as its own.
  - Environment variables start with `DRAFTMARU_`. Rename the ones that you set. If your code uses the generated CSS variables, generate them again.
- If you patched your copy: rename the IDs, keys and variables in your own code and data in the same way.

## 3.1.0 · 2026-12-25

Claude Code is now a host with the same standing as Codex. For contributors, the tests are fewer and faster, and CI is one Linux job.

- Areas: plugin core · panel · skills · tools · docs · tests · CI
- Changes:
  - Claude Code (`tools/claude_transcript.py`): a design that you choose in Claude Code is now accepted. Before, only Codex conversations were read, so the way from a draft to the finished design was closed.
  - Claude Code (`tools/promote_idea.py`, `tools/safe_node_tests.py`): builds an app from a draft and runs its tests confined, without Codex.
  - Claude Code (`tools/figma_follow.py`): change notices reach the conversation through its Monitor tool.
  - Claude Code (`claude-status/`): `/draftmaru-status` opens a read-only pane with the open file, page, selection and connection. It is optional.
  - Claude Code (`plugin.json`): the manifest has an icon, links, the supported version and the hosts that the plugin reaches, for the plugin directory of Anthropic.
  - Panel (`figma-bridge/workspace_host.js`): sends the names of the open file and page to the server on your computer, so that the status can show them. See [PRIVACY.md](PRIVACY.md).
  - Tests: 89 test files that repeated other tests, measured speed or checked wording are gone, and so are 205 single cases and the helpers that only they used. A second review put faults into the code where a removal looked risky, and kept 13 tests for that reason.
  - Tests (`tools/run_tests.py`): one command runs all tests, several files at once. It replaces `tools/test_shards.py` and `graph_governance.py test-other-suites`. The files `finalize_*` are now `test_*`.
  - Tests (`tests/e2e_*`): tests that start a real Chrome or Codex have their own prefix and run on your computer only.
  - Push (`.githooks/pre-push`): runs the end-to-end tests on the commit that you push, and stops the push when one fails.
  - CI (`test.yml`): one job on Linux instead of five on macOS, which waited up to two hours for a computer.
  - Docs site (`docs/site/build.mjs`): a build after a version change no longer keeps the links of the old version.
- If you patched your copy: refresh the workspace once, because the panel code changed. The hash of `figma-bridge/workspace_host.js` in `library/figma-api/coverage-baseline.json` changed with it. Set the links under `extensions.com.anthropic` in `plugin.json` to your own. The `sandboxCli`, `panelGovernanceCheck`, `nativeValidationRunner` and `nativeFontShapingFormula` inputs of `library/delivery/graph.json` are gone. `testRunner` names the runner.

## 3.0.1 · 2026-12-24

The panel stays connected during long sessions. In 3.0.0 and earlier, Figma stopped the connection after about 8,800 answers, which is about two and a half hours.

- Areas: panel · canvas · web import · updates · startup check · privacy · docs · tests
- Changes:
  - Panel connection (`panel-ui/src/controlRelay.mjs`): the panel now sends the requests to the server on your computer. Figma never frees the memory of the answers that the plugin itself receives. In a test, 31,584 requests went through one session.
  - Panel connection: an error inside the plugin is now named as such. Before, the panel said that the server had stopped.
  - Canvas (`tools/design_ops.py`): the first picture shows Japanese, Korean and Chinese text in a font that lacks these letters. Before, the letters were blank and the sizes wrong. A script that Figma never draws gives the warning `font-late`.
  - Canvas: `flatten` and `outline-stroke` also wait for these letters. Before, blank letters could be lost.
  - Canvas: a status `applied` stays when a result file cannot be written, a file that is open on two pages is found on the right page, and another screen's components are no longer called unwanted.
  - Partial apply (`tools/control_queue.py`): a long list of `--selected-id` rows no longer blocks the workspace.
  - Web import (`figma-bridge/web_design.js`): waits for the font of letters that the chosen font lacks before it measures text.
  - Updates (`tools/quick_setup.py`, `install.sh`): an update no longer stops because Codex wrote its own record into its clone, because Git changes the address with `insteadOf`, or because two chats update at the same time. An interrupted update can be finished, and an update without a network keeps the marketplace.
  - Setup (`tools/quick_setup.py`): a workspace moves away from a port that another program uses.
  - Daemon (`tools/figma_daemon.py`): has its own port.
  - Privacy: [PRIVACY.md](PRIVACY.md) names the account data that the panel reads. The live acceptance report no longer holds the account ID, plan or seat.
  - Local pages: the device review page and the idea page open only at the address that their command prints. The metrics receiver refuses requests from web pages, and the offline handoff page stays readable for every layer name.
  - Browsers that Draftmaru starts no longer ask for the macOS keychain.
  - Docs: every documented Python command has `-B`, so no cache file blocks the startup check.
- To get the new panel: update, then close the panel in Figma and open it again.

## 3.0.0 · 2026-12-24

Setup keeps its records private, and the lineage check runs again.

- Areas: all
- Changes:
  - Setup command (`tools/quick_setup.py`): makes the state folder readable only by you. Before, after a setup with 2.6.0 or 2.7.0, the startup check could not install the next release and stopped with `package-check-unverified`. `--all-workspaces` brings every registered workspace to the new version.
  - Lineage check (`tools/snapshot_provenance.py`): the reusable workflow no longer stops with a missing module for copies that use a release snapshot. The error came with 2.3.0.
- Breaking changes:
  - New workspaces are in `~/DraftmaruWorkspace` unless you name a folder. Registered workspaces stay where they are.
- If you patched your copy:
  - Records of updates are now in `~/.local/state/draftmaru`.
  - If you use the optional [lineage check](docs/release-lineage.md), pin the workflow and `VERIFIER` to a reviewed commit of `jonsoku-dev/draftmaru`.

## 2.7.0 · 2026-12-24

This version is easier for companies to use, change, sell and pass on. Third-party parts that had a stricter license or no record of their source are replaced or removed.

- Areas: licenses · skills · panel · startup check · example app · docs · tests
- Changes:
  - Pictures: the ten screenshots of Figma and macOS and one illustration without a source record are removed. The setup steps are in words, with the menu names in English, Japanese and Korean. [Installation](docs/installation.md#plugin-id)
  - Design skills (`vendor/skills`): the bundled Unslop skill (CC BY 4.0), its five pictures and its adaptation are removed. The [design review](skills/draftmaru/references/design-review.md) now has its own critique questions and short rules for Korean, Japanese, Chinese and right-to-left text. Saved design review receipts that list `unslop` stay valid.
  - Impeccable is bundled without `reference/ios.md` and `reference/android.md`. The [skill sources](vendor/skills/README.md) name its origin and credit the ten usability heuristics.
  - Booking example (`apps/little-hands`): the database driver is now PyMySQL (MIT) instead of `mysqlclient` (GPL). The app image no longer needs a compiler or a MySQL client library. The MySQL server must offer TLS, which the pinned image does. Django does not officially support this driver. [Database driver](apps/little-hands/README.md#database-driver)
  - License notices: each generated panel and review page carries the MIT license and the notices of the libraries in it, and the generated `code.js` starts with a short notice. SDK projects, widget projects and the platform verifier include the MIT license of Draftmaru. The notices now also name alien-signals, is-plain-object and webpack, and the correct holder of Infima.
  - Bundled documentation: uses the system font. The LINE Seed JP font files are removed.
  - Names and terms: new sections explain that the licenses cover no names, and what the terms of Figma ask of people who pass the plugin on. [Names and trademarks](CONTRIBUTING.md#names) · [Terms of Figma](CONTRIBUTING.md#figma-terms)
  - New pages: [PRIVACY.md](PRIVACY.md) lists what the plugin reads, stores and sends. [SECURITY.md](SECURITY.md) says how to report a security problem.
  - Documentation build (`docs/site`): `domutils` is set to 4.1.2, which fixes six vulnerabilities published on 2026-12-22. The package is used only to build the site and does not ship.
  - Records: the coffee photo names its photographer, Justin Leibow. `plugin.json` and the Claude Code manifest state the license and the repository. The [inventory](docs/oss-inventory.md) covers every picture and font. The campaign library report says that the names in it belong to their owners.
  - Startup check (`tools/startup_host_adapter.py`): a remote marketplace that does not answer no longer holds up each start for two minutes. It is waited for 5 seconds when nothing points to a copy of Draftmaru in it.
- If you patched your copy:
  - `vendor/skills/unslop`, `skills/draftmaru/references/unslop.md`, `docs/images` and `docs/site/static/fonts` are gone. If you keep your own copy of these files, keep their licenses and credits too.
  - The panel generator reads the root `LICENSE` file. Do not remove it.
  - Pass on this version or a later one. Releases up to 2.6.0 still contain the parts that this version replaces.

## 2.6.0 · 2026-12-24

You can now set up and update Draftmaru with one command. A page in your browser shows what is connected and what to do next. All documentation is in English.

- Areas: plugin core · panel · startup check · skills · tools · docs · tests
- Changes:
  - Setup command (`install.sh`, `tools/quick_setup.py`): installs the plugin and the Python packages, creates the workspace, starts the local server and checks the connection. It reuses what exists, so you can run it again at any time. The manual methods stay. [Setup in one command](docs/installation.md#quick-setup)
  - Setup page (`tools/quick_setup.html`, `tools/quick_setup_text.json`): shows the steps and how Codex, the local server and Figma are connected, in the language of the panel (English, Japanese or Korean). If a step is stuck, it gives the reason and prompts to copy into Codex.
  - Update in one step (`quick_setup.py --update`): brings the installed plugin, all registered workspaces and their running servers to one version. It also follows new releases again after the startup check fixed the install to a tag. [Updates](docs/installation.md#updates)
  - Stop the server (`figma_control.py stop`, and a button on the setup page): the server ends only when no task is in progress. Files, workspace and settings stay.
  - Port of a workspace (`figma_control.py enable --port`, `quick_setup.py --port`): an existing workspace can move to another port while its server is off. Before, the command always refused this.
  - Workspace without the **New plugin** dialog (`figma_workspace.py init --new-id`): makes the plugin ID on your computer. `--id-from` still takes an ID that Figma assigned.
  - Startup check (`tools/plugin_startup.py`, `tools/startup_host_adapter.py`): the record file that Codex adds when it upgrades a marketplace no longer counts as a changed file. Before, an unchanged install stopped with `package-difference` after an upgrade.
  - Version tool (`tools/set_version.py`): sets the version in `plugin.json`, the generated manifests, this file and the built documentation, and `--check` lists places that disagree. [Set the version](CONTRIBUTING.md#set-the-version)
  - Python (`tools/host_versions.py`): the commands find the Python of the setup by themselves when `python3` is too old, such as the one of macOS, or has no packages. The setup repairs an environment that was only half made or whose Python was removed. Python 3.13 or newer is accepted, except 3.14.1. [Supported versions](docs/installation.md#versions)
  - Codex version: when a Codex command fails, the message names the version and place of that Codex, and whether it is too old.
  - Windows: a way through WSL2, with Windows paths and the Windows browser. Nobody has confirmed it on a real Windows computer yet. [Windows](docs/installation.md#windows)
  - Update with prepared tasks (`figma_workspace.py refresh`): the tasks are made again in the same step. Before, the startup check published once more, and the panel had to be reopened twice. A task whose input changed or is gone no longer stops the update. It is named and does not run.
  - Old server (panel, `setup-status`, startup check): the panel now says when the local server is the part with another version. Before, it asked you to reopen the panel, which did not help. `setup-status` gives a command that restarts the server.
  - Versions for contributors: Node, PyYAML and Codex accept a range. A Node that is too old is named. Before, the colour token check passed with it without checking.
  - Documentation: rewritten in English and shortened. Installation moved from `docs/guide.md` to [docs/installation.md](docs/installation.md), with every installation method and all steps in Figma. The Figma screenshots are in English, Japanese and Korean.
- If you patched your copy:
  - `docs/migrating/` and the Japanese edition of the documentation site are gone.
  - The installation anchors of `docs/guide.md` are now in `docs/installation.md`.
  - The setup screenshots in `docs/images/` end in `-en`, `-ja` or `-ko`.
  - The panel sends its display language to the local server (`locale` in the relay context). A server of 2.5.0 or earlier refuses this field. The panel then sends no language and asks you to restart the server.
  - `implementation` in the readiness reply of the server is now the hash of all plugin files.

## 2.5.0 · 2026-12-23

Codex draws and edits Figma Design files directly. It covers the operations and properties of the Plugin API, checks its own result, and undoes only its own changes when it fails. The conditions for using this repository as your own plugin are also lower.

- Areas: plugin core · panel · startup check · skills · tools · library · docs · tests · CI
- Changes:
  - Canvas editing (`tools/design_ops*.py`, `figma-bridge/design_ops*.js`, `library/design-ops/**`): one batch can hold screens, components and variants, variables and styles, grids, prototypes, motion, 3D and video export. The [capability list](docs/figma-capabilities.md) says what is and is not supported. If a batch fails, only the values it changed are restored. Work that a person did in the meantime stays.
  - Design kit and screen patterns (`tools/design_kit*.py`, `tools/design_pattern*.py`): create tokens, a type scale, components, and screen patterns in Korean, Japanese and English. `tools/design_lint.py` checks contrast, alignment, spacing, text overflow and names, and gives the value to fix. `tools/design_preview.py` draws the result without Figma.
  - Guidance in the panel (`panel-ui/src/codexGuide.mjs`, `panel-ui/src/CodexPrompt.jsx`): when the connection drops, the server is off, versions differ or a job fails, the pet says what to do and offers a sentence to copy into Codex.
  - Distribution (`CONTRIBUTING.md`, `CONSTITUTION.md`, `tools/plugin_startup.py`, `tools/startup_host_adapter.py`, `.claude-plugin/**`): forking, renaming, selling and publishing in another marketplace need no permission and no proof of lineage. Keep the license notices. An install from elsewhere runs as `ready-unverified-source`. Claude Code can install the plugin. An install registered with `--ref TAG` now stays on that version. Installs pinned with 2.4.0 or earlier move to 2.5.0 once and lose the pin. [How to pin again](docs/installation.md#updates)
  - Safety: the bundled Impeccable and Unslop skills keep only their text, without scripts. `--socket` accepts only a socket in a folder that only its owner can use (mode 0700). It used to change the mode for you. If it is refused, run `chmod 700 FOLDER`. `--auto-allow` does not open a blocked site. Browsers for tests and web capture leave no files in the download folder.
  - Libraries: npm, Python, container, CI and vendored sources moved to the latest stable versions. The [OSS inventory](docs/oss-inventory.md) lists versions, licenses, known vulnerabilities and why some were not raised. `package-lock.json` files are in the repository.
  - Device review (`tools/device_farm.py`, `tools/design_device_diff.py`, `tools/device_review_studio.py`): a test restores the original theme and font size of the device. The orientation axis and unsupported actions are refused instead of being recorded as done. Comparison reads transparent backgrounds and the opacity of stacked fills as Figma does. Web pages are checked after their data has loaded. Signatures made before the control server was set up stay valid. `device_review_studio.py render --workspace` puts saved screenshots in the review page.
  - Token names (`tools/live_token_bridge.py`): name conflicts are checked per output format. A format that cannot be written is skipped with a reason, and the others are written.
  - Workspace names (`tools/figma_workspace.py`): `refresh --alias` and `init --alias` rename an existing workspace. Before, this failed and made the workspace unusable. A workspace that 2.4.0 broke this way is not repaired automatically. In its `identity.json`, set `alias` back to the old name (`null` if it had none), then run `refresh --alias` again.
  - Local server start (preview, review, sync and feedback commands that use `tools/local_endpoint.py`): the computer name is no longer looked up. This removes a wait of more than 30 seconds where that lookup is slow.
  - After an update (`tools/control_setup_cli.py`): if an older control server still runs, the message says to restart it instead of reporting a port conflict.
  - Cleanup: removed functions, checks and documents that nothing used, such as `tools/figma_api_audit.py`, the old partial sync functions and plugin menu paths. Selective graph changes and the `.files` lists on Releases are unchanged.
- If you patched your copy:
  - A plugin installed from a fork, private repository or other marketplace is no longer updated automatically. `latest_tag` only reports a new version. Update through that marketplace. To block on version or tag mismatches and update as before, add `--strict-source` to `require`. It also checks lineage to the original.
  - The old task list and chat panel are gone: `panel-ui/src/Workspace.jsx`, `ChatPanel.jsx`, `GraphPanel.jsx`, `ImportPanel.jsx`, `WorkspaceProfile.jsx`, `figma-bridge/workspace_chat.js`, `figma-bridge/workspace_home.html`, `tools/workspace_chat.py`, and the texts, styles and `library/panel-design/tokens.json` tokens that only they used. The published panel was already only a viewer. `figma_workspace.py init --chat-port` and the paths `/control/history` and `/control/history-detail` are gone too. Read the history with `figma_workspace.py activity` and `history-detail`. You may delete `chat.json` in existing workspaces.
  - The plugin has one more permission, `teamlibrary`. Refresh the workspace, then close and reopen the plugin in Figma.
  - TypeScript is now 7.1.2. `check` and `build` refuse SDK and widget projects made with an earlier version. Create a new project and move your source.
  - Set a company npm registry in `panel-ui/.npmrc`. The root `.npmrc` is gone.
  - Control icons in drafts must be SVG. Replace PNG icons. `asset_batch.py` refuses the `icon` role: remove `--role NAME:icon` and draw icons as vectors in the design.
  - `agent-review.json` of new drafts uses `draftmaru-artifact-critique-v3`, and the quality check is stricter. Recorded v2 critiques stay valid.
  - Metrics export does not follow redirects. Put the final address in `url` in `metrics.json`.
  - The booking example (`apps/little-hands`) moves to Django 6.1 and MySQL 9.7. Mail settings use `MAILERS` instead of `EMAIL_BACKEND`. Back up existing volumes first. A migrated volume cannot be opened with 8.4 again.

## 2.4.0 · 2026-12-20

This release applies 31 findings from testing in a real project, from setup and sessions to refactoring, multi-device review and reports. It also adds the `python-modular-architecture` skill and splits 12 large Python files.

- Areas: plugin core · panel · startup check · skills · tools · library · docs · tests
- Changes:
  - Setup, connection and sessions (`tools/plugin_startup.py`, `tools/figma_workspace.py`, `tools/figma_control.py`, `tools/control_*.py`, `figma-bridge/workspace_host.js`, `panel-ui/src/RelayViewer.jsx`): a damaged marketplace affects only its own check. `--alias` names workspaces that would otherwise look the same (`Draftmaru (<alias>)`). `resolve-port-conflict` handles a port in use. `prepare --preview` shows a plan, `reopen_required` says when to reopen the plugin, and stale task inputs are reported. Active and lingering sessions are listed separately, and `/control/disconnect` ends one. A long socket path falls back to `/tmp`.
  - Approval, layout, bindings, refactoring and acceptance (`tools/design_directions.py`, `tools/design_quality.py`, `tools/draft_foundation_audit.py`, `tools/figma_refactor.py`, `tools/figma_live_accept.py`, `tools/publish_guard.py`, `figma-bridge/native_*.js`): added `precheck-direct`, a warning when one more line of text would cause an overlap (`text-reflow-overlap-risk`), `verify-restore`, `--require-multi-mode`, `seal-round`, `summarize` and `publish_guard.py files`. Size constraints on `TEXT` are refused before a write and keep their literal value. Dynamic plans are saved to disk.
  - Devices, live follow, web import and reports (`tools/prototype_journey.py`, `tools/device_farm.py`, `tools/design_device_diff.py`, `tools/device_review_studio.py`, `tools/figma_follow.py`, `tools/web_design.py`, `skills/draftmaru/scripts/trace_report.py`): added `preflight` commands, `figma_follow.py doctor` and `trace_report.py --serve`. Capture state and DOM observation state are recorded separately. `device_review_studio.py serve` stops on `SIGTERM`. Web import reuses its `Web Components` section.
  - Python modules (`skills/python-modular-architecture/**`, `tools/*.py`): `audit_python_architecture.py` checks for at most 1,200 lines per file, no circular or wildcard imports and top-level `graphDecoding` functions. Twelve files became flat sibling modules.
- If you patched your copy: code moved into 19 new modules: `control_sessions`, `control_queue`, `control_operations`, `control_setup_cli`, `draft_layout_checks`, `draft_bundle_compiler`, `directions_transcript`, `directions_native_review`, `graph_sync_import`, `graph_sync_web_emit`, `workspace_compiler`, `workspace_cli`, `web_design_validation`, `device_diff_imaging`, `startup_host_adapter`, `design_quality_expert`, `ssot_js_lexer`, `design_system_render` and `figma_bridge_handoff`, all in `tools/`. The old modules still export every public name, and the commands are unchanged.

## 2.3.0 · 2026-12-20

The leak check covers UTF-16, UTF-32 and annotated tags. Refactoring can create text, effect and grid styles. Duplicate code moved into shared modules, and several session and file-safety errors were fixed.

- Areas: plugin core · panel · tools · library · skills · docs · tests
- Changes:
  - Leak check (`tools/publish_guard.py`, `.githooks/pre-push`): reads UTF-16 and UTF-32 text, including files with a byte order mark that used to bypass it. `push` also checks the message and tagger of pushed annotated tags. Private terms are still checked only in UTF-8. A scan of the whole tree takes 352 ms instead of 334 ms.
  - Refactoring and styles (`tools/figma_refactor.py`, `figma-bridge/native_refactor.js`, `figma-bridge/native_style_token_helpers.js`): repeated values become a `TextStyle`, `EffectStyle` or `GridStyle`, up to 32, 16 and 16 per run. Added the `draftmaru-pinned-media-v1` schema and four static Plugin API references.
  - Shared modules (`tools/color_values.py`, `tools/native_schema.py`, `tools/secret_patterns.py`, `panel-ui/src/browserUtils.mjs`, `tests/helpers/load_bridge.cjs`): color conversion, native schema checks, secret patterns, browser helpers and the bridge test loader each have one owner.
  - Sessions and files (`tools/native_edit.py`, `tools/figma_control.py`, `tools/private_io.py`, `tools/figma_sync_session.py`, `tools/change_journal.py`, `tools/blob_store.py`, `tools/figma_daemon.py`): fixed atomic staging, a change to a copy of the locked session list, and the state after a wait times out.
- If you patched your copy: the hooks now block tokens and personal paths in UTF-16 and UTF-32 files and tag messages. The internal functions `_scan_with_plan`, `_mark_regex`, `_prepare_scan` and `_wide_candidates` in `tools/publish_guard.py` changed. `library/runtime-limits.json`, `library/schema-ids.json`, `tools/ssot-scan.json`, `tools/maintenance-contract.json`, `library/figma-api/coverage-baseline.json` and `library/figma-recipes/bundle.json` were updated.

## 2.2.0 · 2026-12-20

This release adds a measured visual quality check, multi-mode variables and local styles, automatic refactoring of existing Figma files, and an acceptance runner for real Figma Desktop.

- Areas: plugin core · panel · tools · library · skills · docs · tests
- Changes:
  - Visual quality (`tools/design_quality.py`): `--aesthetic` reports five warnings with suggested fixes: `weak-type-hierarchy`, `text-overcrowding`, `ai-slop-pattern`, `whitespace-imbalance` and `weak-cta-hierarchy`. The default output is unchanged.
  - Design system (`tools/design_adoption.py`, `tools/design_system.py`, `tools/figma_bridge.py`, `tools/graph_sync.py`, `tools/figma_follow.py`, `figma-bridge/semantic_tokens.js`, `figma-bridge/direction_review.js`): up to four variable modes, with a fallback to one mode on the Starter plan; exposed nested instances; reuse and binding of local `TextStyle` and `EffectStyle`; `GridStyle` and two-dimensional `GRID` gaps in live sync; and CSS change proposals (`css_diff_proposals`).
  - Refactoring (`tools/figma_refactor.py`, `figma-bridge/native_refactor.js`, `tools/native_edit.py`): `diagnose`, `plan` and `verify` turn repeated paint, padding and radius values into variables, repeated blocks into components and instances, and free frames without overlap into Auto Layout or `GRID`. A dry run comes first, and undo restores the original.
  - Live acceptance (`tools/figma_live_accept.py`): `check-env`, `template`, `run` and `verify-evidence` check a real session, its journal and the SHA-256 of the readback on disk. Without a connection or with an incomplete journal, the result is `blocked` or `unverified`. It never makes up a journal.
  - Pet room (`panel-ui/src/PetRoom.jsx`): a read-only trophy shelf shows six milestones and a session summary.
- If you patched your copy: check for conflicts in `figma-bridge/*.js`, `figma-bridge/locales/relay.json`, `figma-bridge/assets/*`, the tools above, `panel-ui/`, `skills/draftmaru/` and the schema, limit and baseline files in `library/`. Existing v1 and v2 schemas still work.

## 2.1.2 · 2026-12-19

This release makes the relay, bridge, panel, web capture and Python tools faster. Behavior is unchanged.

- Areas: plugin core · panel · tools · library · docs · tests
- Changes:
  - Relay (`figma-bridge/workspace_host.js`, `figma-bridge/workspace_control.js`): each poll reads the page selection once, and one listener handles page changes.
  - Bridge (`figma-bridge/direction_review.js`, `web_design.js`, `native_semantic_read.js`, `code.js`, `semantic_tokens.js`, `design_adoption.js`): grid styles are reused, and lookups of variables, scopes and overlaps no longer grow with the square of the file size.
  - Panel and capture (`panel-ui/src/PetRoom.jsx`, `panel-ui/src/RelayViewer.jsx`, `tools/web_design_capture.js`): static sprites do not render again, and layout hints are computed only when needed.
  - Python (`tools/design_directions.py`, `tools/figma_draft.py`, `tools/design_quality.py`, `tools/design_system.py`, `tools/web_design.py`, `tools/test_shards.py`): the layout solver runs 9.45 times faster at 40 levels of nesting, and the expert metrics 2.25 times faster. CI shards are better balanced.
- If you patched your copy: check for conflicts in the files above, the panel bundle (`figma-bridge/assets/*`), `library/figma-api/coverage-baseline.json` and `library/figma-recipes/bundle.json`.

## 2.1.1 · 2026-12-19

This patch fixes the two CI failures of 2.1.0. Behavior of the APIs and recipes is unchanged.

- Areas: library · panel · docs · tests
- Changes:
  - Recipe bundle (`library/figma-recipes/bundle.json`): rebuilt so that its hash matches the current `figma-bridge/code.js`.
  - Device farm test (`tests/test_device_farm.py`): checks that drivers run at the same time instead of a fixed time limit that failed on busy runners.
  - Pet room (`panel-ui/src/styles/pets.css`, `library/panel-design/tokens.json`): width follows the container. The panel no longer scrolls sideways when it shrinks from 400px to 320px or when macOS shows classic scroll bars.
- If you patched your copy: only the recipe bundle hash, the pet room assets, two tests and the embedded documentation changed.

## 2.1.0 · 2026-12-19

Generated, reviewed and captured files now use responsive grids, two-dimensional Auto Layout, scoped variables and multi-axis component sets. The pet room shows canvas information and reacts to Codex activity.

- Areas: plugin core · panel · skills · tools · docs · tests
- Changes:
  - Grids and layout (`tools/design_directions.py`, `tools/figma_draft.py`, `figma-bridge/direction_review.js`, `figma-bridge/code.js`): screens get 12 columns from 1024px, 8 from 640px and 4 below, plus a hidden 8px grid, as a `GridStyle`. Containers support `GRID`, wrapping rows and minimum and maximum sizes. With `origin` or `auto_solve`, child coordinates are computed for you.
  - Variables (`figma-bridge/semantic_tokens.js`, `figma-bridge/design_adoption.js`, `figma-bridge/code.js`): each variable gets only the scopes it needs instead of `ALL_SCOPES`, and `WEB` code syntax. Primitive variables that serve only as alias targets are hidden from publishing. Gap, size and stroke weight bindings were added. The Starter plan falls back to one mode.
  - Component sets (`tools/design_system.py`, `tools/figma_bridge.py`): `cartesian_variants` creates variants over several axes in one `ComponentSet`. The palette and the component library are grouped in sections, and screens stay directly on the page.
  - Web import (`tools/web_design_capture.js`, `tools/web_design.py`, `figma-bridge/web_design.js`): CSS variables and flex and grid hints are captured. Auto Layout is applied only where the result stays within 1.5px and nothing overlaps.
  - Quality (`tools/design_quality.py`, `tools/draft_foundation_audit.py`, `figma-bridge/native_semantic_read.js`): `--expert` reports `missing-layout-grid`, `low-autolayout-coverage`, `repeated-uncomponentized-pattern`, `off-8px-grid` and `magic-number-proliferation`. The default output is unchanged.
  - Pet room (`panel-ui/src/PetRoom.jsx`, `panel-ui/src/useRelaySnapshot.js`, `figma-bridge/workspace_host.js`): shows page count, layer count, zoom and focus, and comments on recent Codex activity.
- If you patched your copy: the hashes in `library/figma-api/coverage-baseline.json`, the panel assets in `figma-bridge/assets/` and the embedded documentation were regenerated. Existing v1 and v2 APIs still work.

## 2.0.2 · 2026-12-19

This release makes screen comparison and dynamic plans faster, and merges scattered difference boxes.

- Areas: tools · docs · tests
- Changes:
  - Screen comparison (`tools/design_device_diff.py`): a 1179×2556 comparison with antialiasing noise takes 216 ms instead of 2,082 ms with the standard library, and 163 ms instead of 1,596 ms with Pillow. Touching tiles merge into one box, so one changed button gives 1 box instead of 2,730. Before, the overlay lost pins because of its limit of 64.
  - Dynamic plans (`tools/local_endpoint.py`, `tools/figma_control.py`): `TCP_NODELAY` is on, and the verified code hash is reused. The median round trip is 5.4 ms instead of 28.1 ms.
- If you patched your copy: `visual.diff_boxes` from `diff_visual_frames()` now holds merged boxes, each with a `tile_count`.

## 2.0.1 · 2026-12-19

Signed dynamic plans now run through the control server, without a WebSocket connection and without restarting the plugin.

- Areas: plugin core · tools · docs · tests
- Changes:
  - Dynamic plans over HTTP (`tools/figma_control.py`, `tools/local_endpoint.py`, `figma-bridge/workspace_control.js`, `tools/figma_daemon.py`, `tools/device_review_studio.py`): added `/control/dynamic-plan` and `figma_control.py plan-run` for `fast-read`, `delta-read`, `device-overlay`, `selection-inspect` and `token-preview`. The plugin checks the code hash, expiry, file and page scope, and profile permission before it runs a plan. The daemon and review studio fall back to this path when no WebSocket session exists.
  - Tests: an integration test runs the assembled `code.js` in a Node VM against a real loopback server. It does not cover a real Figma Desktop window.
  - Documentation: fixed broken links in the 2.0.0 release notes and added `plan-run` examples.
- If you patched your copy: the hashes in `library/figma-api/coverage-baseline.json` changed. A v1 `/control/poll` response has the same keys as before unless a dynamic plan is waiting.

## 2.0.0 · 2026-12-19

This release adds a persistent local daemon, plans that run without reopening the plugin, parallel review on simulators and emulators, and a three-layer comparison of design and device. v1 commands, workspaces and panels keep working.

- Areas: plugin core · tools · skills · docs · tests
- Changes:
  - Daemon and fast reads (`tools/figma_daemon.py`, `tools/blob_store.py`, `tools/dynamic_plan.py`, `tools/daemon_rpc.py`, `figma-bridge/native_fast_read.js`): the daemon `draftmarud` uses a WebSocket and a Unix socket, stores large data by SHA-256 in `.control/blobs/`, and sends signed plans. Page reads can return only what changed.
  - Device farm (`tools/device_farm.py`, `tools/framework_adapters.py`, `tools/native_app_tree.py`): runs an approved matrix of targets, themes, font scales, locales and orientations in parallel. It reads SwiftUI, UIKit, Compose, Android View, React Native, Flutter and web trees. Checks of 44pt and 48dp touch targets, keyboard overlap and safe areas are optional.
  - Comparison and sign-off (`tools/design_device_diff.py`, `tools/prototype_journey.py`): compares design values, layout with accessibility, and pixels with system bars masked. Exceptions are stored per fingerprint, and a sign-off is signed. Figma prototype flows become test steps.
  - Overlay, tokens and review studio (`figma-bridge/device_overlay.js`, `tools/live_token_bridge.py`, `tools/device_review_studio.py`): overlays sit beside the original frame and do not change it. Tokens can be previewed as CSS, React Native, SwiftUI, Compose and Flutter.
  - Benchmarks (`tests/benchmark_v2_e2e.py`): in a simulated setup, dispatching a plan takes 0.382 ms (19.95 times faster than v1), and six devices in parallel run 5.60 times faster than one by one. Real Figma Desktop, simulators and devices need their own approved check.
- If you patched your copy: `tools/figma_workspace.py` adds `native_fast_read.js` and `device_overlay.js` to `code.js`. `library/runtime-limits.json`, `library/schema-ids.json`, `library/figma-api/coverage-baseline.json` and `specs/graph-roots.json` have new v2 entries.

## 1.16.26 · 2026-12-18

The control and metrics commands start faster. Output, error messages and public names are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/figma_control.py`, `tools/metrics/cli.py`, `destinations.py`, `feedback.py`, `registry.py`: network, hub, adapter and secret modules load only when a command needs them. `figma_control.py --help` takes 67 ms instead of 112 ms, and `import metrics.cli` 48 ms instead of 89 ms.
  - `tests/test_metrics.py`: closes its listening socket and runs in 1.3 s instead of 4.3 s.
- If you patched your copy: None

## 1.16.25 · 2026-12-18

Fixed an error from 1.16.21: the snapshot check could wait forever on a FIFO or other special file.

- Areas: release packaging · startup check · tools · tests
- Changes:
  - `tools/snapshot_provenance.py`: special files are refused at once with `Unexpected package file type`.
  - `tools/plugin_startup.py`, `tools/graph_governance.py`, `tools/owned_production_workspace.py`: files are opened without blocking, so a file that is swapped for a FIFO cannot hang them either. The whole parallel test suite takes 61 s instead of 170 s.
- If you patched your copy: None

## 1.16.24 · 2026-12-18

Idea promotion is faster. Its safety checks, error order and output are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/promote_idea.py`, `tools/safe_node_tests.py`: files are read once and graph relations are indexed. Validation of a graph with 75 nodes is 3.36 times faster, and snapshot hashing 2.94 times faster. `NaN` and `Infinity` are refused while the JSON is read.
  - `tests/test_promote_idea.py`: shares one stand-in `codex` executable.
- If you patched your copy: None

## 1.16.23 · 2026-12-18

The panel graph check is faster. Its rules, report format and stage order are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/graph_governance.py`, `tools/graph_impact.py`: path patterns are compiled once, and independent stages, test suites and linters run in parallel. `graph_governance.py verify --base HEAD` takes 1.8 s instead of 3.2 s.
- If you patched your copy: None

## 1.16.22 · 2026-12-18

The leak check makes fewer GitHub and Git calls. Its rules, output and settings are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/publish_guard.py`: one `gh api user` call replaces two. The push account is checked before the commits are read, so a missing or signed-out `gh` stops the push at once. The account check takes 437 ms instead of 918 ms, and the hooks warning 17 ms instead of 48 ms.
- If you patched your copy: None

## 1.16.21 · 2026-12-18

Snapshot and release ZIP checks run in memory. Verification rules, hashes and receipts are unchanged.

- Areas: release packaging · startup check · tools · tests
- Changes:
  - `tools/snapshot_provenance.py`, `tools/fork_release_policy.py`, `tools/release_archive.py`: archives are checked without extraction to disk. A missing approval tag fails before an archive is built. On the real repository, the snapshot check takes 119 ms instead of 681 ms, and the ZIP check 91 ms instead of 479 ms. `release_archive.inspect_archive()` was replaced by `fork_release_policy.snapshot_zip_proof()`.
- If you patched your copy: None

## 1.16.20 · 2026-12-18

The leak check scans faster. Its rules, output and exceptions are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/publish_guard.py`: files are filtered as bytes before they are decoded, and identical content is scanned once. `tree` takes 609 ms instead of 886 ms, and `commits HEAD` with 117 commits 1.2 s instead of 1.9 s.
- If you patched your copy: None

## 1.16.19 · 2026-12-18

Four commands start 2 to 4 times faster. Validation and public names are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/figma_draft.py`, `tools/figma_follow.py`, `tools/design_evidence.py`, `tools/traceable_handoff.py`: large modules load only when needed, and starting no longer hashes 415 files. `figma_draft.py --help` takes 58 ms instead of 119 ms.
- If you patched your copy: None

## 1.16.18 · 2026-12-18

Selecting affected tests is faster, and the idea server is thread-safe. Rules and output are unchanged.

- Areas: skills · tools · tests
- Changes:
  - `skills/draftmaru/scripts/ssot.py`: added `check_manifest()`, which returns the report and exit code of `ssot.py check`.
  - `tools/affected_tests.py`, `tools/check_project.py`, `tools/serve_ideas.py`: call `check_manifest()` directly instead of starting processes or redirecting output. A plan takes 123 ms instead of 193 ms.
- If you patched your copy: None

## 1.16.17 · 2026-12-18

Preparing work in a workspace is faster. Validation, schemas and settings are unchanged.

- Areas: startup check · tools · tests
- Changes:
  - `tools/figma_workspace.py`, `tools/plugin_startup.py`: read the control schema without loading `tools/figma_control.py`. `figma_workspace.py prepare` takes 168 ms instead of 331 ms.
  - `tools/input_effect.py`, `tools/metrics/`: load their dependencies only when used.
- If you patched your copy: None

## 1.16.16 · 2026-12-18

Screen specifications, contrast checks and the font pipeline of the booking example are faster. Output bytes and hash checks are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/specification_contract.py`, `tools/specifications.py`: `render_screen_spec()` accepts specifications that were already derived, which is 2.20 times faster.
  - `tools/design_quality.py`: colors, boxes and decoded images are reused within one run. `evaluate()` takes 195 ms instead of 742 ms.
  - `apps/little-hands/design/`: font weights are built in parallel, and repeated work was removed.
- If you patched your copy: None

## 1.16.15 · 2026-12-18

Carousel capture no longer waits for an extra cycle. Autoplay and swipe checks and the output format are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/web_carousel_capture.mjs`: starts the swipe check right after the last autoplay transition when enough time remains. Transition times no longer include the screenshot delay. The carousel test takes 13 s instead of 21 s.
- If you patched your copy: None

## 1.16.14 · 2026-12-18

The maintenance check and the single-source scan are faster. Rules and findings are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/maintenance.py`, `tools/ssot_scan.py`: only the 17 files in `graphDecoding` keep their syntax trees, and JavaScript is scanned as a stream. `maintenance.py check` takes 649 ms instead of 1,035 ms.
- If you patched your copy: None

## 1.16.13 · 2026-12-18

Compiling design systems and planning component families is faster. Rules and output bytes are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/design_system.py`, `tools/figma_bridge.py`, `tools/graph_design_system.py`: removed repeated copies, hashes and scans. Compiling component families is 2.29 to 4.88 times faster.
  - `tools/family_provision.py`, `tools/starter_cta.py`: pinned files are read once. Comparison still separates integers, decimals, booleans and `-0.0`. `prepare()` is about 3 times faster.
- If you patched your copy: None

## 1.16.12 · 2026-12-18

Asset exchange, web media and idea commands start faster. Validation and public names are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/local_endpoint.py` now owns the control receipt helpers, and `tools/web_design_media.py` owns `valid_png`. The old modules still export them.
  - `tools/asset_exchange.py --help` takes 76 ms instead of 179 ms, `tools/promote_idea.py --help` 43 ms instead of 115 ms, and `tools/check_project.py --help` 51 ms instead of 97 ms.
- If you patched your copy: None

## 1.16.11 · 2026-12-18

Publishing a workspace and rendering the offline panel are faster. Output bytes and validation are unchanged.

- Areas: plugin core · tools · tests
- Changes:
  - `tools/figma_workspace.py`: static parts of the generated code are cached. `publish()` is 2.44 times faster.
  - `tools/plugin_panel.py`, `tools/panel_artifacts.py`, `tools/relay_limits.py`: translations, pet images and panel bundles are cached and reloaded when they change. Rendering the home panel is 3.8 times faster.
- If you patched your copy: None

## 1.16.10 · 2026-12-18

Test sharding and hashing in the startup check are faster, and CI shards are better balanced. Rules are unchanged.

- Areas: startup check · tools · CI · tests
- Changes:
  - `tools/plugin_startup.py`: skips `.git` and hashes each file once. Hashing the repository takes 97 ms instead of 464 ms.
  - `tools/test_shards.py`: the four largest suites run in different shards.
- If you patched your copy: None

## 1.16.9 · 2026-12-18

Token scope analysis and sync sessions are faster. Rules and output bytes are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/token_code_scope.py`: reads and masks each CSS file once, and is 1.91 times faster.
  - `tools/apply_figma_change.py`, `tools/figma_sync_session.py`: reuse files that were already parsed. A session is 1.36 times faster.
- If you patched your copy: None

## 1.16.8 · 2026-12-18

Design system resolution and token sync are faster. Rules and output bytes are unchanged.

- Areas: tools · tests
- Changes:
  - `tools/graph_design_system.py`, `tools/graph_sync.py`: removed repeated copies, file reads and searches over all components. An adoption plan for 256 components takes 9.2 ms instead of 13.5 ms.
- If you patched your copy: None

## 1.16.7 · 2026-12-18

Offline token sync, the design graph and graph validation are faster. Rules and output are unchanged. The tag `v1.16.6` has no GitHub Release because its `plugin.json` still said 1.16.5. The tag was not moved, and 1.16.7 replaces it.

- Areas: skills · tools · tests
- Changes:
  - `skills/draftmaru/scripts/graph.py`: text without surrogates is checked with one pattern. Validation of a large graph is 4.02 times faster.
  - `tools/design_graph.py`, `tools/sync_figma_tokens.py`: each file is read once, and an unchanged design is not compiled again.
- If you patched your copy: None

## 1.16.5 · 2026-12-18

Fork and snapshot checks are faster. Rules and settings are unchanged.

- Areas: tools · CI · tests
- Changes:
  - `tools/fork_release_policy.py`: the verifier is loaded once per process, and a version mismatch stops before a temporary repository is created.
  - Tests of snapshots, split catalogs and forks reuse their fixtures and take about 33 s instead of 46 s.
- If you patched your copy: None

## 1.16.4 · 2026-12-18

Fixed a test that could hang or fail on its first run on macOS. Product code is unchanged.

- Areas: CI · tests
- Changes:
  - `tests/test_chromium_pipe_startup.cjs`: the stand-in browser closes its pipes without blocking, and tests share one warmed-up executable. The test takes 9 s instead of 20 s.
- If you patched your copy: None

## 1.16.3 · 2026-12-18

The leak check reads all commits in one Git call. Rules and output are unchanged.

- Areas: tools · CI · tests
- Changes:
  - `tools/publish_guard.py`: `commits HEAD` with 68 commits takes 1.3 s instead of 12.1 s.
- If you patched your copy: the internal helpers `commit_files()` and `commit_metadata()` became `commits_files()` and `load_commit_info()`. Commands and settings are unchanged.

## 1.16.2 · 2026-12-18

Tests and native app checks run faster, and two errors in native app checks were fixed. Settings and commands are unchanged.

- Areas: tools · skills · docs · CI · tests
- Changes:
  - `tools/test_shards.py`: large suites are spread over all shards. The full parallel run takes 72 s instead of 141 s.
  - `tools/native_app_tree.py`, `tools/native_app_verify.py`, `tools/platform_setup.py`: probes and captures run in parallel, and builds are cached. Fixed the matching of Xcode attachment names, and `graph_sync.normalize()` when `variables` is missing.
  - `AGENTS.md` and three `SKILL.md` files are shorter.
- If you patched your copy: check for conflicts in the tools above, `tools/graph_sync.py` and `skills/*/SKILL.md`.

## 1.16.1 · 2026-12-17

Fixed 46 counterexamples that the invariant tests had found. Each one is now a regression test.

- Areas: design graph · plan validation · saved state · startup check · leak check · release packaging · CI
- Changes:
  - Design graph (`tools/graph_design_system.py`, `tools/graph_sync.py`): deep or circular aliases no longer cause a recursion error. Values are compared at Figma's 32-bit precision everywhere. Unpaired brackets in `fontFamily`, very large integers and damaged readbacks are refused. Text length is counted in UTF-16 units, and a `__proto__` key is written safely.
  - Plans (`tools/sync_figma_tokens.py`, `tools/native_edit.py`, `tools/starter_cta.py`, `tools/family_provision.py`, `tools/native_value_paths.py`): numbers outside the safe range of JavaScript are blocked. Starter CTA plans are recomputed from their pinned sources, with a limit of 2,000,000 bytes.
  - Saved state (`tools/private_io.py`, `tools/conditional_publish.py`, `tools/change_journal.py`, `tools/figma_sync_session.py`, `tools/workspace_registry.py`, `tools/snapshot_provenance.py`, `tools/asset_exchange_io.py`): a failed write leaves no empty or cut-off file. A sync session recovers from a crash between two file replacements. Idle streams that still send heartbeats are not dropped. Two links to one workspace count as one. Damaged JPEG tables and empty package folders are refused.
  - Startup check (`tools/plugin_startup.py`, `tools/fork_release_policy.py`): blocks when a newer release tag is listed but cannot be fetched, when `--authority` is invalid, and when a snapshot has different files while the original is out of reach. A local clone with its own changes runs as `ready-unverified-source`.
  - Leak check (`tools/publish_guard.py`): also finds OpenPGP blocks, Windows paths in JSON, home folders with non-ASCII names, tokens in file names and commit messages, and files that start with NUL bytes. An allowed line is used once.
  - Packaging, shards and CI (`tools/release_archive.py`, `tools/test_shards.py`, `tools/delivery_config.py`): the ZIP is built from raw Git data, so local line-ending settings do not change it. Only stable three-number versions are accepted. Every action in a workflow must be pinned to a full SHA. Four suites that CI had missed now run.
- If you patched your copy: check for conflicts in `tools/graph_design_system.py`, `graph_sync.py`, `native_edit.py`, `starter_cta.py`, `conditional_publish.py`, `plugin_startup.py`, `publish_guard.py` and `release_archive.py`.

## 1.16.0 · 2026-12-17

Added a tool that runs, captures and checks any native app in the iOS Simulator or Android Emulator.

- Areas: tools · library · docs · tests
- Changes:
  - Native app check (`tools/native_app_verify.py`, `tools/native_app_tree.py`, `specs/native-app-verify/`): `init`, `run`, `verify` and `report` work without Computer Use or host hooks. You approve the plan by its hash (`--approve`). Checks cover expected and forbidden text and IDs, and elements that are off-screen, empty, clipped or overlapping. In iOS direct mode the view tree is recorded as `unobserved`.
  - `tests/test_interactive_capture_release.py`: the carousel fixture waits 2600 ms again, because 1600 ms ended too early on CI.
- If you patched your copy: check for conflicts in `library/schema-ids.json`, `tools/figma_feature.py`, `specs/graph-roots.json`, `specs/README.md` and `docs/guide.md`. The sample check `tools/platform_verify.py` is unchanged.

## 1.15.1 · 2026-12-17

Local and CI tests run in parallel, and several tools do less repeated work. Features, commands and settings are unchanged.

- Areas: tools · startup check · release packaging · examples · CI · tests
- Changes:
  - `tools/test_shards.py`: added `--workers N|auto`. The four CI shards use it. `--shard` alone still runs in sequence.
  - `tools/figma_workspace.py`: caches source hashes and runs `discover` and `sync` in the same process.
  - `tools/specification_contract.py`, `apps/little-hands/design/source.py`: index the graph once per call.
  - `tools/fork_release_policy.py`, `tools/release_archive.py`, `tools/ssot_scan.py`, `tools/maintenance.py`: make fewer Git calls and parse each file less often.
- If you patched your copy: check for conflicts in the files above and `tools/promote_idea.py`.

## 1.15.0 · 2026-12-17

Commands and repeated checks are faster, unused code is gone, and past bugs have regression tests. Features, commands and the scope of the checks are unchanged.

- Areas: startup check · plugin core · tools · library · panel · tests
- Changes:
  - Command start (`tools/figma_control.py`, `figma_workspace.py`, `local_endpoint.py`, `plugin_startup.py`, `graph_sync.py`, `plugin_panel.py`): modules load only when used. `figma_control.py setup-status` takes 83 ms instead of 178 ms, `figma_workspace.py --help` 57 ms instead of 116 ms, and `plugin_startup.py check` 84 ms instead of 142 ms.
  - `tools/ssot_scan.py` is 1.39 times faster, `tools/publish_guard.py tree` 1.12 times, the sync change list for 1,024 components 1.50 times, and `panel-ui/build.mjs` 1.07 times.
  - Shared helpers: private file access is in `tools/private_io.py`, metrics sending and number format in `tools/metrics/adapters/__init__.py`, and JSON replies in `tools/local_endpoint.py`.
  - Tests: random but repeatable inputs check the startup decision, the leak check filter and the life cycle of control operations.
- If you patched your copy: check for conflicts in the files above. If you used a removed name, move to its replacement:
  - Removed Python names: `workspace_recipes.menu`, `graph_impact.read_git_blobs`, `figma_api_audit.BASELINE_COMMIT` and `BASELINE_TAG_OBJECT`, `native_value_paths.MAX_COLLECTION_ITEMS`.
  - Moved Python names: `write_private_new` and `_write_private_new` to `private_io.write_private_new`; `_atomic_write_private` to `private_io.atomic_write_json`; `metrics.config._read_private_json` to `private_io.read_private_json`; `_format_number` to `metrics.adapters.format_number`; `web_design_media.SVG_TAGS` to `SVG_ATTRS`.
  - Removed JavaScript names: `graphReviewSetFill` (`native_graph_review.js`), `workspaceDetailConflictReasons` (`workspace_host.js`), `_ownedServiceVariable` and the duplicate `safeUnionTag` (`library/figma-recipes/inspection/values.js`), `firstLinearGradient` (`tools/web_design_capture.js`).
  - The hashes in `library/figma-api/coverage-baseline.json` changed.

## 1.14.0 · 2026-12-16

Forks are no longer blocked by the releases of the original, and a local clone with your patches is no longer overwritten. Sync handles decimal tokens at Figma's precision. Several checks are faster.

- Areas: startup check · plugin core · tools · docs · tests
- Changes:
  - Forks in the startup check (`tools/plugin_startup.py`): an install from a fork or private repository is compared only with the tags of that repository. Before, a fork with its own version number was blocked with `upstream-version-mismatch` or `upstream-ancestry-unverified`. Lineage to the original is checked for installs from the original, for snapshot distributions and with `--strict-source`.
  - Local clones in the startup check: a clone whose `origin` is the original is not updated when it has uncommitted changes, untracked files or local commits. `require` reports `ready-unverified-source` with the reason `local-changes`. With `--strict-source` it blocks and overwrites nothing. A clone without changes is updated as before.
  - Decimal tokens (`tools/graph_sync.py`, `figma-bridge/graph_token_sync.js`): numbers are compared at the 32-bit precision that Figma stores. Before, a token such as 12.1 came back as 12.100000381469727, and applying or undoing it failed.
  - Speed: `publish_guard.py tree` takes 0.67 s instead of 3.9 s, `maintenance.py check` 1.5 s instead of 2.5 s, and `figma_control.py setup-status` 0.24 s instead of 0.32 s. Direction review does not process the same preview image twice.
  - Documentation: added the [operating rules of the original repository](GOVERNANCE.md).
  - Removed unused names: `design_directions._requests_figma`, `figma_workspace.chat_config`, `figma_api_audit.CURATED`, `specification_contract.DISPLAY_FIELDS`.
- If you patched your copy:
  - If your automation relied on the lineage check of a fork, add `--strict-source`. If it relied on updating a clone with local changes, clean up the clone or move it to the latest release tag.
  - Check for conflicts in `ensure` (`tools/plugin_startup.py`), `same_value` and `selection_manifest` (`tools/graph_sync.py`) and `graphSyncEqual` (`figma-bridge/graph_token_sync.js`).
  - A pattern that you added to `TOKENS` in `tools/publish_guard.py` needs a third value: text that every match contains. With two values the check stops with an error. With wrong text the pattern is never checked.
  - Call `_opener()` instead of `metrics.feedback._OPENER` or `metrics.destinations._OPENER`. `_docstring_ids` in `tools/ssot_scan.py` is now `_survey`.

## 1.13.0 · 2026-12-15

The original repository was recreated and starts with this commit. The product changes only in the startup check. Internal records and maintenance tools were removed, and what blocked forks and private distribution became optional.

- Areas: startup check · tools · CI · docs · examples
- Changes:
  - History: the first commit is `1c35cfa923f1e40b83c684b8970d0c5fdbac593c`. It does not continue the earlier history, so `git pull` and Sync fork cannot update an older clone or fork. Clone the repository again.
  - Startup check with another broken marketplace: a working Draftmaru is not blocked because another registered marketplace is broken. It blocks when that marketplace also holds an install of the same plugin, and names the command to fix it.
  - Startup check without a source: a ZIP copy, a machine without `git`, and a private or offline network run as `ready-unverified-source`. Use `--strict-source` to require the source. A copy that Codex still loads from a removed marketplace counts as a duplicate. [Startup check](docs/installation.md#automatic-startup)
  - Release tool: `tools/release_archive.py` builds the ZIP. It checks lineage only with `--verify-lineage` or a snapshot marker. [Versions and GitHub Releases](CONTRIBUTING.md#versions-and-github-releases)
  - Leak check: added `tools/publish_guard.py`, its exception list, `.githooks/` (off by default) and `.github/push-accounts.json`. [Leak check](CONTRIBUTING.md#publish-guard)
  - CI: three workflows remain: `test.yml`, `little-hands.yml` and `fork-release-lineage.yml`. `design-contract.yml`, `patch-knowledge.yml` and `reference-guard.yml` are gone.
  - Removed records: `docs/llm-wiki/`, `release/reviews/`, `release/authority.json`, the roadmap folders and dated test reports in `docs/`.
  - Removed tools: Spec Kit, AEL and the design gate (`.specify/`, `.ael/`, `.design-gate/`, `.agents/skills/speckit-*`), `skills/patch-knowledge/`, `major_release.py`, `release_ownership.py`, `reference_distribution_guard.py`, `policy_impact.py`, `replay_optional_tests.py`, `patch_knowledge*.py`, `development_changes.py`, `development_witnesses.py` and their 19 tests.
  - Specifications: each folder keeps `spec.md`, `graph.json` and acceptance evidence. Plans, tasks and research files are gone, and so is `specs/001-design-contract/`.
  - Example app: removed old baselines and captures from `apps/little-hands/design/`. The code and generators are unchanged.
- If you patched your copy:
  - Compared with 1.12.0, 29 files were added, 2,001 deleted and 153 changed. A patch to a deleted file has no place in 1.13.0. For release ZIPs, use `release_archive.py` instead of `major_release.py`.
  - `.gitignore` now ignores `docs/llm-wiki/`, `release/reviews/`, `*roadmap*/`, `.specify/`, `.ael/`, `.design-gate/`, `.local/` and `plan.md`, `tasks.md`, `research.md`, `quickstart.md` and `request.md` in `specs/*/`. Add your own files there with `git add -f`.
  - If your automation expected a block when the source cannot be verified, add `--strict-source`.

## 1.12.0 · 2026-12-15

Added checks of a sample app on web, iOS and Android, first variable bindings and click prototypes in a registered workspace, and safe recovery of a failed prototype. The two fixes prepared as 1.11.5 are included.

- Areas: plugin core · startup check · skills · tools · examples · docs
- Changes:
  - Platform check (`tools/platform_*.py`, `figma-bridge/platform_design.js`, `examples/platform-design/`): a sample booking app runs in a browser, the iOS Simulator and the Android Emulator. Screens and prices are compared step by step. [Guide](docs/guide.md#platform-review) · [Acceptance scope](specs/002-platform-design/acceptance.md)
  - Design adoption (`tools/design_adoption.py`, `tools/component_lab.py`, `tools/design_evidence.py`, `figma-bridge/design_adoption.js`, `figma-bridge/component_lab.js`): binds the first variables to unconnected components and prepares click prototypes. It checks for conflicts with existing reactions and manual edits, and reads the result back.
  - Prototype recovery: if the last read fails after an apply, only the reactions that the plugin wrote are undone. Clicks left by an earlier failure are restored only when the signed record matches the current values. Conflicts are kept in the failure receipt.
  - Decimal numbers: conditions and number variables are compared at the 32-bit precision that Figma stores.
  - Startup check (`tools/canonical_candidate.py`): separates releases from an unreleased candidate that the maintainer approved. A candidate needs `DRAFTMARU_CANONICAL_CHECKOUT`, `DRAFTMARU_REVIEW_REVISION` and `--strict-source`, and is limited to one commit, one test file and an isolated workspace. A difference made only of `__pycache__` is reported as `generated-bytecode`. [Unreleased candidates](docs/installation.md#canonical-checkout)
  - Tests: click and drag receivers run with the Python test that feeds them, so they no longer wait forever.
- If you patched your copy:
  - Check for conflicts in `tools/plugin_startup.py`, `tools/figma_control.py`, `tools/native_edit.py`, `figma-bridge/native_edit.js`, `figma-bridge/web_design.js`, `figma-bridge/workspace_control.js` and `figma-bridge/assets/panels.js`.
  - Switching between two modes (VAR-04) is not verified, because the test plan of Figma allowed one mode. Returning focus to the trigger after an overlay closes (PROTO-05) is partly implemented. The checks used the iOS Simulator and Android Emulator, not physical phones.

## 1.11.5 · 2026-12-14 (no tag or Release)

This version was skipped. Its two fixes shipped in 1.12.0, which follows 1.11.4.

- Areas: tools · panel
- Changes:
  - `tools/chromium_pipe.mjs`: when Chromium does not respond right after it starts, web capture and the alignment check start it again, up to three times. The capture itself runs once.
  - `tools/panel_authority.py`: a failed token check shows the real cause instead of the Node.js version line.
- If you patched your copy: check for conflicts in these two files.

## 1.11.4 · 2026-12-14

Only maintenance tools and CI changed. The product is the same as 1.11.3.

- Areas: tools · CI
- Changes:
  - `tools/patch_knowledge.py`: added `verify-clone`, made results independent of your Git settings, and accepted merge commits with two parents.
  - CI tests run in a parallel matrix (`tools/test_shards.py`, `test.yml`).
  - Tests now fail when a product check is removed.
- If you patched your copy: `.github/workflows/test.yml` and `library/delivery/test.yml.in` changed. Regenerate your CI with `python3 -B tools/delivery_config.py --write`. Do not move `patch_knowledge*`, `patch-knowledge.yml` or `reference-guard.yml`, because 1.13.0 removed them.

## 1.11.3 · 2026-12-13

Fixed text that overlapped although its parent had room, in rows that could not keep the alignment tolerance of ±4px.

- Areas: plugin core · docs
- Changes:
  - `figma-bridge/web_design.js`: when the parent has room, removing a new overlap comes before alignment. The review then reports `text_misaligned`, with the reason in `layout_drifts`. Without room, text stays inside the parent and the overlap is as small as possible.
  - The guide explains text placement and its reasons. [How to check](docs/guide.md#generation-text-layout)
- If you patched your copy: check for conflicts in `figma-bridge/web_design.js` and update its SHA-256 in `library/figma-api/coverage-baseline.json`.

## 1.11.2 · 2026-12-13

Web screens created as Figma layers avoid new overlaps when a font or text length differs from the source.

- Areas: plugin core
- Changes:
  - Text moves within the alignment and spacing tolerance. If there is no room, the review still fails and `layout_drifts` gives the cause. Also fixed the anchor of centered groups and neighbors that stick out of their parent, and made the overlap check faster for 1,500 texts. [How to check](docs/guide.md#inspect-flow)
- If you patched your copy: `figma-bridge/web_design.js` and its hash in `library/figma-api/coverage-baseline.json` changed.

## 1.11.1 · 2026-12-13

The strict check fails when two texts in the same parent overlap although they did not in the source.

- Areas: tools · docs
- Changes:
  - `tools/flow_text_geometry.py`, `tools/review_reports.py`: the report for each screen shows both element numbers and the size of the overlap. It separates a missed nested overlap from an invalid readback. [How to check](docs/guide.md#inspect-flow)
- If you patched your copy: check for conflicts in these two files.

## 1.11.0 · 2026-12-13

Added the pet room to the Figma panel. You can import your own pets, backgrounds and event skins as ZIP files.

- Areas: plugin core · skills · docs
- Changes:
  - `panel-ui/src/PetRoom.jsx`, `library/panel-design/pets/`: choose one of five cats and six backgrounds, and rename the cat. The laptop and the file cabinet show the connection and selection.
  - Import a pet, background or event skin. A skin keeps the current cat and its name, and you can go back to the original background. The skills `skills/draftmaru-pet/` and `skills/draftmaru-skin/` help you make them. [Guide](docs/guide.md#pet-studio)
- If you patched your copy: `library/panel-design/tokens.json` and the panel assets changed. Apply your token changes again and run `node panel-ui/build.mjs`.

## 1.10.0 · 2026-12-13

A request for design and development goes through a design system and a confirmed draft first. Design review, comparison and editable text placement are better.

- Areas: plugin core · skills · tools · CI · docs
- Changes:
  - Design first (`tools/design_actions.py`): build the design system and shared components, then review the screen plan, notes and a clickable prototype. App work starts only after the user confirms a draft. A changed or replaced draft needs a new approval. Approval of the design alone does not start the app.
  - Review and comparison (`tools/flow_comparison.py`, `flow_inspection.py`, `flow_text_geometry.py`, `review_reports.py`): two reads of the same draft show new, remaining and solved problems. The report links to each changed screen and checks click and return paths. [Compare](docs/guide.md#compare-flow) · [Screen plan](docs/guide.md#inspect-flow)
  - Text placement: glyphs are drawn before layout, so the width of currency signs and mixed scripts no longer changes in the first export. Fixed chart labels and titles that left a row with a fractional height. Text without coordinates or outside its parent appears in the review. The same button on several screens links to one component.
  - Profile: a new Figma Design file does not ask for the plan or seat. A change of file or account checks the permissions again.
  - Handoff: you can review an existing project while app work is on hold. Different names of the macOS temporary folder count as the same input. [Guide](docs/guide.md#traceable-handoff)
  - Added Spec Kit, AEL, a design gate and `design-contract.yml` for maintenance. 1.13.0 removed them.
- If you patched your copy:
  - The condition key in `library/figma-profile/policy.json` changed from `initialized` (`confirmed`) to `profileResolved` (`resolved`). Update code that reads it.
  - `library/schema-ids.json` has the new schemas `nativeDirectionReadback` and `webDesignReceipt`. `library/workflow.json`, `figma-bridge/locales/workspace.json` and `figma-bridge/workspace_profile.js` changed a lot.

## 1.9.1 · 2026-12-12

Design preparation reads the same data less often. Results and order are unchanged.

- Areas: plugin core · tools
- Changes:
  - `tools/plugin_panel.py`, `tools/panel_components.py`: panel translations are read once per export. A changed translation applies from the next build.
  - `tools/graph_sync.py`, `tools/graph_design_system.py`: tokens and nodes are not searched repeatedly. The panel and export code share one change list.
  - `tools/api_priority.py`, `design_api_inspect.py`, `figma_api_inventory.py`, `native_api_probe.py`, `native_value_paths.py`: API data is read once per plan.
- If you patched your copy: check for conflicts in these tools.
