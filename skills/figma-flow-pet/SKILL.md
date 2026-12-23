---
name: figma-flow-pet
description: "Make, inspect, or locally preview a personal Figma Flow pixel pet from a description, a supplied photo, or transparent pose sheets. Use only for explicit pet creation or repair requests, in any language."
---

# Make a personal pixel pet

Run this only when the user calls it explicitly. Follow the [startup check](../../docs/installation.md#automatic-startup) of the installation and the scope that the user allowed. Do not put photos or nicknames in a real Figma document. Run synthetic development checks offline. Answer in the user's language.

1. **Decide the look.** From the photo or description, decide the silhouette, fur pattern, eyes, tail, paw pad color and number of limbs. For several pets, keep each pattern and motion separate. If the photo shows only a face, say that the body and tail are guesses. Give a random first name that the user can reroll or change. Show only the name on screen. Do not export the original photo or the name.
2. **Make three transparent PNG sheets.** Use the available built-in image generation to draw one consistent character, in the order below. If the user supplies pose sheets, check those first. Leave out the photo's background, text and personal details.
3. **Load the sheets in the [pet studio](assets/studio.html).** Open it locally and choose each file.
   - Every sheet is a 3×3 grid, row by row from the top left.
   - Center the drawing in its cell and leave every edge transparent. Do not draw text, borders, ground shadows or frame numbers.
   - If the margins differ between drawings, check each pose and align it to a 144×156 cell.
   - Put feet that touch the ground on one baseline. Leave more space below at the top of a jump.

| Sheet | Row 1 | Row 2 | Row 3 |
| --- | --- | --- | --- |
| Face | front, half closed, eyes closed | ears up, worried, head tilt | being petted, paw up, greeting |
| Run | gather to the right, leap, stretched in the air | reach front paws, land, shift weight | gather back paws, push again, prepare to jump |
| Activity | rise, top of the jump, land | focus, head up, magnifier | lie down, doze, sleep |

4. **Inspect all 27 drawings enlarged, and play all 12 motions.**
   - A cat has two front and two back paws. When both front paws hold something, only the two back paws remain below. In a side view, follow a hidden leg through the frames before and after.
   - A Bengal has black paw pads. For other breeds follow the user's reference.
   - Look for cut ears or tails, extra limbs, a shifting center of gravity, a wrong left or right direction, a visible loop seam and size changes.
   - Fix the sheet and load it again. The structure check does not judge anatomy.
5. **Export and hand over.**
   - Select the review box only after you really checked, then export the pet ZIP. Open it again with "펫 열기" (Open pet) in the same studio, and check the motions and renaming.
   - Give the user the pet file and the studio folder together. For a single HTML file, replace the two script tags, in order, with the contents of the [shared checker](../../library/panel-design/petPack.js) and the bundled studio.js.
   - In the registered workroom, open the ZIP with **Choose a pet → Import**. Keep the original before you replace an existing personal pet.

Do not add a separate plugin, hook, external script, automatic publication or global installation. Playback uses no network and no sound.
