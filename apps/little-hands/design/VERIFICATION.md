# Little Hands verification record

This page records what was tested, on what, and what is still open. The first part covers version 0.27.0. The last part covers the reserve button on 2026-11-13. It does not certify a release or installation. Totals and SHA-256 values are in the [QA summary](native-qa-summary.json). Figma IDs, file keys, personal paths, raw readbacks, and secrets are not published.

R7 and R8 are two imports of the same 44 screens. R8 is the delivered one, and R7 is an archived earlier page.

## R8: import and check

| Read from Figma | R8 |
| --- | --- |
| Nodes | 4,820 (30,278,208 bytes) |
| Screens, groups | 44, 2 |
| Main components, sets, instances | 24, 2, 494 |
| Variables, collections | 69, 1 |
| Prototype links and return links checked by getter | 312 and 110 |
| Targets with a linked description | 536 |
| Opacity overrides | 0 |

- The importer and the verifier passed. Creation took 485.154 seconds. A second run of the same packet took 15.502 seconds and kept the page and all 4,820 nodes. The two times measure different work, so do not compare them as a benchmark.
- Compared with R7, the positions and sizes of all 3,171 product layers are identical. The clipping of 550 frames and the links of 314 nodes with reactions are also the same.
- Both component sets match their 12 declared variants. Their properties are only TEXT and Visual. The absence of BOOLEAN and INSTANCE_SWAP properties does not show that these can be created. That is future work in NF-01.
- In the static prototype, 14 steps were played. On desktop they run from the public home through sign-in, session, review, and confirmation to rescheduling and cancellation. On mobile, the operator screen scrolled down and its table scrolled right and back. Not all 312 links were played, and Figma did not run sign-in or bookings.
- The version history in Figma shows a named 0.27 version. A local `.fig` backup has 2,767,296 bytes. No separate download through the remote API was made.

## R7: import, reads, and prototype

- R7 has 4,818 nodes (30,103,016 bytes) and the same numbers of screens, components, instances, variables, links, and described targets as R8, except for the groups. Of the 494 instances, 492 are screen controls and 2 are in the palette. The review report passed. Its scope is exploratory, and no person approved it for production.
- No instance overrides `fills`, `fontName`, `fontSize`, or `letterSpacing`. Other fields were not counted.
- Desktop and mobile prototypes went from the public home to sign-in and back. The mobile operator dashboard scrolled to the table and sideways to the last column and back. Other links were not played.
- A full read through the panel returned the same 4,818 nodes with 76 fields and 69 variables.
- A summary read of width and height returned all 4,818 nodes with no difference from the full read. It is marked incomplete. Import and pairing refused it, wrote no file, and left the graph unchanged. A full read afterward was complete again.
- The panel, the Markdown and JSON downloads, and the clipboard had the same content (2,464 characters). An earlier clipboard check returned an empty value.
- Three instances of one main component keep their own text property and visible text.
- After the prototype was used, the check passed again on the same page. The backup has 2,100,822 bytes.
- A repeated run took 14.99 seconds, kept the page and all nodes, and passed the check.
- The panel showed current and outdated revision pins. At 320 px the text list opened with Enter, moved the focus to its heading, and did not overflow. At 560 px the diagram fit without overflow.

## Editing experiments

**Copied component set.** These changes were made on a copy, not on the original.

- Five instances were created. Three share one main component and keep their own text and widths of 180, 240, and 300.
- A text color change on the main component reached those three instances and kept their text and widths. The color was restored. The variable bindings of the copy had been removed on purpose.
- With longer Korean text, the parent grew from 360 to 420 and the FILL instance from 340 to 400. The height stayed 48. Everything was then restored.

**Archived R7.** A person set the opacity of one instance to 0.9. A repeated run kept the override and all components and instances. After the value was set back to 1, the check passed, but Figma still marks the field as overridden.

## App, browser, and package

- 58 backend tests passed on PostgreSQL. The app has since moved to MySQL.
- On staging, a sign-up over HTTP could not give itself staff or superuser rights. The booking page returned 200, the operator page 403, and sign-out 302. No password was typed in a browser for this test.
- The [captures](captures/) hold 22 states on desktop and mobile, 44 files. The main session reported a review of 47 images. This record's author did not look at all of them again. The number of captures is not a measure of accessibility.
- Four package tests passed. A backup was restored into a separate PostgreSQL database, and all rows of 21 tables matched.
- The full test run before the group change had 1,107 Python tests OK with 2 skipped, and 288 of 289 Node tests passed with 1 skipped. It does not cover the final package or CI.

## Trial of graph sync on three colors

This trial used a copied library and temporary external CSS in the Django app. It covered three color fields: brand, navigation, and primary. It is not an adoption of graph sync by the app.

1. Two of three root colors were applied. The third value and the earlier graph marker stayed. Pairing refused this partial state.
2. The last color was applied from a new full read and plan. Pairing then passed.
3. A variable was edited in Figma. Import changed only `navigation/ink`. Five size changes that are not supported were reported and not applied. The value reached the graph and the web, and pairing passed for the three components.
4. All values were restored. The graph is identical to the first one, the temporary CSS is gone, and the photo loads.

## Still open

- The app's full design as a graph with synced styles. At 0.27.0, `graph.json` had no `design_system`.
- Playback of the other prototype links
- Design quality and a person's approval for production
- The full package tests and CI after the group change, and the final commit, installation, and release
- A cloud copy confirmed through the remote API
- Physical iOS and Android devices, and public DNS and TLS
- Acceptance of the 61 earlier regression cases and chat attachments

Do not mark an item as passed without new evidence for the same source and scope.

## Reserve button: from graph to web and Figma, and back

On 2026-11-13, a registered development plugin ran on the component page of the existing Little Hands file. The session detail page came from Django and Gunicorn with PostgreSQL. The scope was the reserve link before sign-in, two instances of one main component, and the color variables of this button.

| Step | Graph SHA-256 | Color in the browser | Read from Figma |
| --- | --- | --- | --- |
| First adoption | `fcd5a360440de3e0f5c734241f94da8a292ebcd86ec967f38edaaedee45d714c` | `rgb(142, 62, 40)` | A separate collection with the base color and an alias. One main component and two instances use it. |
| Color changed in the graph | `979a22705467198e36df8dc8f9fbcfee4f9dabfd34ee2b3cc9a36cc707594aae` | `rgb(119, 57, 37)` | The same variable and alias return the new color, and the same three layers use it. |
| Color changed in Figma and imported | `0ad13ff5eb6b6363712694f37f8d61fd0ec42d564f334aafc6fc75f56b059830` | `rgb(142, 62, 40)` | Read in full, previewed, and applied to the earlier graph. After the CSS was published and the server restarted, a new pairing passed. |

- In each step, `graph_sync.py pair` compared the page's `data-graph-sha`, its color, the Figma bindings, and the web module.
- The 96 original nodes kept their ID, parent, name, position, size, fill, and reactions. Seven nodes were added: a frame, the main component, two instances, and their text. Two repeated runs changed nothing.
- The specification was created again from the 44 captures and points to the last graph.

**Errors found and fixed.** The first run looked up the wrong text key and called a synchronous getter that dynamic pages do not allow. The variable step was refused at first because names with dots were not converted to Figma's slash groups. Work continued on the same nodes after each fix.

**Text fixed afterward.** Both instances had the same placeholder text. They now match the two branches of the Django template: 예약 내용 확인 for members and 로그인하고 예약하기 for visitors. A repeated run changed nothing. The visitor text was also checked in the browser. The member text was compared with the template and the value in Figma. A component handoff pack was then created from the latest read, graph, browser proof, and policy report.

**Not tested.** The file was a draft on a free plan. A Starter team file with three pages, an account with view-only access, and physical devices still need a test.
