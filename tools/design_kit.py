#!/usr/bin/env python3
"""Component kit as design-ops documents: tokens from one brand colour, vector icons and more than 60 families with all their states.

Each document stands alone: variables, text and effect styles, the icons it needs, the component sets and a documentation
sheet in light and dark. Every layer has a key, so running a document again updates the same layers.
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import itertools
import json
from pathlib import Path

from design_craft import VOICES
import design_kit_blocks  # noqa: F401  (registers its families)
import design_kit_controls  # noqa: F401  (registers its families)
import design_kit_surfaces  # noqa: F401  (registers its families)
from design_kit_core import FAMILIES, Kit, col, frame, row

SURFACES = ('product', 'marketing', 'data', 'mobile')
SCRIPTS = ('latin', 'ko', 'ja')
SHEET = 1480  # wider than any documentation sheet, with room next to it


def _matrix(kit, name, mode):
    """Every variant as an instance in a labelled table; the last axis runs across."""
    axes, sample, cell = kit.axes[name], kit.samples.get(name), FAMILIES[name]['cell']
    *down, across = list(axes) or ['']
    columns = axes.get(across, [''])
    # Wide components read better below each other, with their label above.
    per_line = max(1, min(len(columns), 1040 // cell))
    lead = 136 if down else 0
    rows = []

    def instance(chosen):
        if kit.path(name, chosen) not in kit.made:
            return None
        values = sample(**{axis.lower().replace(' ', '_'): value for axis, value in chosen.items()}) if sample else None
        made = kit.use(name, values, **chosen)
        # Inverse components are made for a band in the brand colour, dialogs for a dimmed page; on the plain sheet they would not show as they are.
        ground = 'band/fill' if 'Inverse' in chosen.values() or name == 'button-inverse' else 'overlay/scrim' if name == 'dialog' else None
        return row('Ground', made, gap=0, justify='center', padding=kit.d(24 if name == 'dialog' else 12), radius=kit.d('radius/8'), fill=kit.c(ground)) if ground else made

    def label(text, width):
        return row('Label', kit.text(text, 'body/sm', 'text/secondary', w='fill'), gap=0, w=width)

    stacked = per_line < len(columns)
    if across and not stacked:
        rows.append(row('States', frame('Corner', size=[lead, 1]) if lead else None, *(label(value, cell - 16) for value in columns), gap=kit.d(16), padding=[0, 0, kit.d(4), 0]))
    for values in itertools.product(*(axes[axis] for axis in down)):
        chosen = dict(zip(down, values))
        if not any(kit.path(name, {**chosen, **({across: value} if across else {})}) in kit.made for value in columns):
            continue
        # Next to each other an empty place keeps the columns; below each other it would only be a hole.
        shown = [value for value in columns if not stacked or kit.path(name, {**chosen, across: value}) in kit.made]
        lines = [shown[at:at + per_line] for at in range(0, len(shown), per_line)]
        for at, line in enumerate(lines):
            cells = [col(value or 'Component', label(value, cell - 16) if stacked else None, instance({**chosen, **({across: value} if across else {})}), gap=kit.d(8), w=cell - 16) for value in line]
            rows.append(row(' / '.join(values) or 'Variants', label(' / '.join(values) if at == 0 else ' ', lead) if lead else None, *cells, gap=kit.d(16), align='start' if stacked or not down else 'center'))
    sheet = col(f'Specimen, {mode.lower()}', kit.text(mode, 'label/md', 'text/secondary'), *rows, gap=kit.d(20), padding=kit.d(32), radius=kit.d('radius/12'), fill=kit.c('bg/surface'))
    if mode == 'Dark' and len(kit.theme['modes']) > 1:
        sheet['modes'] = {'craft.color': 'Dark'}
    return sheet


def sheet(kit, name, **place):
    """Documentation of one family: what it is for and every state in both modes."""
    meta = FAMILIES[name]
    kit.need(name)
    modes = [_matrix(kit, name, mode.capitalize()) for mode in kit.theme['modes']]
    return {**col(f'{meta["title"]} / documentation', col('Intro', kit.text(meta['title'], 'heading/xl'), kit.text(meta['about'], 'body/lg', 'text/secondary', w=640), gap=kit.d(8)), *modes,
                  gap=kit.d(32), padding=kit.d(64), fill=kit.c('bg/canvas')), '_as': f'kit.sheet/{name}', **place}


def placed(at, right=0):
    """Coordinates only for a place that someone asked for: without them new frames go beside the existing work and moved ones stay."""
    return {} if at is None else {'x': at[0] + right, 'y': at[1]}


def build(name, *, at=None, kit=None, **options):
    """Design-ops document of one family: its documentation at ``at`` and its component set in the Components frame beside it."""
    if name not in FAMILIES:
        raise ValueError(f'Unknown family {name!r}; use one of {", ".join(FAMILIES)}')
    kit = kit or Kit(**options)
    kit.add(sheet(kit, name, **placed(at)))
    return kit.document(kit.home(**placed(at, SHEET)), [f'kit.sheet/{name}'])


def _place(text):
    try:
        x, y = (float(part) for part in text.split(','))
    except ValueError:
        raise argparse.ArgumentTypeError(f'expected X,Y such as -100,0, got {text!r}') from None
    return x, y


def command_words(argv=None):
    """The command line with ``--at -100,0`` as one word: argparse takes a value that starts with a minus for an option."""
    result = []
    for word in sys.argv[1:] if argv is None else argv:
        if result and result[-1] == '--at':
            result[-1] = f'--at={word}'
        else:
            result.append(word)
    return result


def shared_options(parser):
    """Options of the kit and of the screen patterns."""
    parser.add_argument('--brand', default='#2E6A57', help='brand colour (default %(default)s)')
    parser.add_argument('--exact-brand', action='store_true', help='keep the brand colour on buttons; their label turns dark where white cannot be read')
    parser.add_argument('--script', default='latin', choices=SCRIPTS)
    parser.add_argument('--voice', default='plain', choices=VOICES, help='; '.join(f'{name}: {voice["about"]}' for name, voice in VOICES.items()))
    parser.add_argument('--prefix', help='name before every collection and style (default: Kit and the surface)')
    parser.add_argument('--single-mode', choices=('light', 'dark'), help='collections with this colour mode only, for a file whose Figma plan allows one mode (Starter)')
    parser.add_argument('--at', type=_place, metavar='X,Y', help='place on the page (default: to the right of the work that is there; a frame of an earlier run stays where it is)')


def chosen_options(args):
    return {'brand': args.brand, 'script': args.script, 'prefix': args.prefix, 'voice': args.voice, 'exact_brand': args.exact_brand, 'modes': (args.single_mode,) if args.single_mode else ('light', 'dark')}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='design_kit.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='print the families with their purpose')
    make = commands.add_parser('build', help='print the document of one family, or write all of them')
    make.add_argument('family', help='a name from "list", or "all" together with --out')
    make.add_argument('--surface', default='product', choices=SURFACES)
    shared_options(make)
    make.add_argument('--out', type=Path, metavar='DIR', help='write FAMILY.json into this folder')
    args = parser.parse_args(command_words(argv))
    if args.command == 'list':
        print(json.dumps([{'family': name, 'title': meta['title'], 'group': meta['group'], 'about': meta['about']} for name, meta in FAMILIES.items()], ensure_ascii=False, indent=1))
        return 0
    names = list(FAMILIES) if args.family == 'all' else [args.family]
    if args.family == 'all' and not args.out:
        parser.error('"all" needs --out DIR')
    try:
        for name in names:
            kit = Kit(surface=args.surface, **chosen_options(args))
            document = json.dumps(build(name, kit=kit, at=args.at), ensure_ascii=False)
            if args.out:
                args.out.mkdir(parents=True, exist_ok=True)
                (args.out / f'{name}.json').write_text(document + '\n', encoding='utf-8')
            else:
                print(document)
        for note in kit.theme['notes']:
            print(f'note: {note}', file=sys.stderr)
    except (OSError, ValueError) as problem:
        print(f'error: {problem}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
