# Turn a SaaS carousel into an editable Figma prototype

Figma Flow measures a list of center-snapping cards in the browser and creates state frames and prototype links in Figma Design. Designers edit the layers of each card. Planners play the flow from the same starting point. Developers check card IDs and transition targets in the graph. [Guide](../../docs/guide.md) · [observation input format](../../docs/web-carousel-input.md) · [canonical graph](graph.json)

## How it works

1. A local Node command opens the Chromium the user installed. In an isolated profile, the CLI records the four states the browser actually showed with their PNGs, the source images, and the touch and autoplay behavior, then calls the Python compiler. It needs no Computer Use, hook, official Figma MCP or API token.
2. The source graph owns the order, the screen and touch area of each state, the initial state, the 5,000 ms timer, the manual and timed edge rules, the target of each input and the hashes of the observations. A prepared task fixes the chosen Figma file and page and the graph hash. A normal static import keeps using the existing screen contract.
3. The plugin creates one top-level frame per state from real Figma text, images, vectors and frames. A drag starts in the right half of the measured rail and moves left, or starts in the left half and moves right. Dragging the page outside the rail does not change the page.
4. Each frame has its autoplay time, and each drag area has its neighbor target and direction. A graph edge that stays in the same state at either end of the rail creates no navigation. A repeated apply compares existing states, edited interactions and the flow start.
5. Read the task again in the existing file and check the start frame and native links in the panel. Measure real input and the time the next card appears in presentation mode separately.

## Observed on a real SaaS template

| Input | Browser | Figma Design presentation |
| --- | --- | --- |
| Swipe left on the first card | Card 1 → card 2 | Moves between the same two cards |
| Swipe right on the second card | Card 2 → card 1 | Returns to the first card |
| Swipe left on the last card | Stays on card 4 | Stays on the same frame |
| Wait without input | Autoplays in order; the first card follows the last | Card 3 → card 4 → card 1 |

The browser ran with mobile touch emulation (390 × 844 CSS px, DPR 1). Figma was checked with mouse drags in the presentation player of a separate, signed-in Chrome. In a sample with the 5,000 ms timer, the fourth card appeared 5.03 seconds after the third, and the first card at 9.96 seconds in total. These numbers belong to that one playback.

The prototype plays the measured states, their order, input in both directions and the edge behavior. The web's dynamic progress bar and native scroll inertia are not reproduced with the same timing or path.
