---
name: figma-flow-skin
description: "Create or check a custom Figma Flow pixel room or seasonal accessory skin ZIP. Use only on an explicit room, background or event skin creation request, in any language."
---

# Make a background or an event skin

Use this only when the user asks for it explicitly. For product use, apply the [startup check](../../docs/installation.md#automatic-startup). Use only the requested image and local files. Do not send or publish photos, names or metadata. Answer in the user's language.

1. **Choose the kind.** Follow the place and season that the user wants. A background file changes only the room. A skin also puts an accessory on the cat. For a new animal, use the [pet studio](../figma-flow-pet/SKILL.md).
2. **Prepare the background.** Use the available built-in image generation or an image from the user. It is an opaque 4:3 PNG, with 400 × 300 as the reference size.
   - Do not draw text or interface elements. Leave a bright, empty floor at the bottom center.
   - Place the laptop at (42, 86), the filing cabinet at (362, 100), the ball of yarn at (30, 263) and the cushion at (360, 260). See the [reference background](../../library/panel-design/pets/room.png).
3. **For an event skin, draw one head accessory** on a transparent 64 × 40 PNG. A larger image with the same ratio also works. Align the bottom center with the top of the head and leave about 18% empty at the bottom. Do not draw a cat, paws, a tail or text. The skin sits on the silhouette of the chosen pet.
4. **Check in the [background studio](studio.html).** Open the background and the optional accessory, and look at the overlap. Open the saved ZIP again and confirm that the same image and kind come back. For a standalone HTML file, inline the [shared checker](../../library/panel-design/petPack.js) and studio.js into the script tags, in that order.
5. **Hand over the ZIP** and tell the user to open **Settings → Rooms & skins → Import**. Check that the cat and its name stay, that the accessory does not cover the eyes while running or napping, and that removing it restores the original background. Report only the environment that you really ran. Do not install a hook or another plugin.
