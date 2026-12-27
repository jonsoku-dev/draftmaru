# Draftmaru 4.4.4

Draftmaru compares the picture of a design with a screenshot of the running app in less time. The result is the same as in 4.4.3. The [changelog](CHANGELOG.md) lists every change.

## Who should update

Update if you compare designs with screenshots from a device, a simulator or a browser. If you only draw screens, edit Figma files or import web pages, nothing changes for you.

Use the [one update command](docs/installation.md#updates), then reopen the panel in Figma when the setup page tells you. Your plans, plugin ID and workspace stay the same.

## What is faster

The [device comparison](docs/guide.md#device-design-verify) cuts both pictures into tiles of 8 by 8 pixels and scores each tile that changed. A screen repeats its background and its letters, so many of these tiles are the same. Before 4.4.4, each one was scored again. Now each different pair of tiles is scored once and the answer is used again. Tiles without a change are also skipped sooner.

| Compared pictures | 4.4.3 | 4.4.4 |
| --- | ---: | ---: |
| Phone screen, nothing changed (360 × 720) | 6.2 ms | 3.4 ms |
| Changed badge and button (600 × 900) | 32.4 ms | 8.8 ms |
| Phone screen, another layout (360 × 720) | 97.1 ms | 34.7 ms |
| Large phone screen, changed scroll bar (1170 × 2532) | 90.2 ms | 42.3 ms |
| Desktop screen, inverted colors (1200 × 760) | 579 ms | 111 ms |

These are medians of 20 runs of the picture comparison alone, with Python 3.13.7 and Pillow 13.0.0 on an Apple M4 Pro. Both versions took turns in one process. Without Pillow, 4.4.4 was 1.7 to 4.6 times as fast on the same pictures. The time to take the screenshot and to read the design from Figma does not change, so a whole review gets shorter only by the time saved here. That depends on the size of the pictures and on how much changed.

## Same result

Similarity, marked areas, counts and the heat map are equal to 4.4.3 to the last digit. 4.4.3 and 4.4.4 gave the same result in more than 46,000 comparisons of random pictures, with and without Pillow. They also agreed on 61 pairs of real Chrome screenshots at phone and desktop sizes, and 4.4.4 was not slower on any of them. The tests now also compare the result with a plain count of every pixel.

## What was tested

Every check of the repository passes on the released commit: the unit tests, the browser tests, the tests with Codex and Claude Code, and the coverage limits. Most of them use a simulated Figma.

## Known limits

- The pictures in the table are examples from this repository and generated pictures. No screenshot of a real device and no picture from a real Figma file was measured.
- A picture with many different tiles needs up to about 4 MB more memory.
- Masks that hide most columns of every tile, such as many thin stripes, can take 1.5 to 1.8 times as long as before. Masks for system bars, text and list rows are faster than before.
- The [limits of 4.4.3](https://github.com/jonsoku-dev/draftmaru/blob/v4.4.3/RELEASE_NOTES.md#known-limits) for changes that someone makes during an edit still apply.
- Nobody has run this version on a real Windows computer.
