#!/usr/bin/env python3
"""Screen patterns as design-ops documents: real screens from kit components, for a phone, a tablet or a desktop.

Every pattern has two or more compositions (``--variant``) and content in English, Korean and Japanese that can be
replaced with ``--content``: a set from ``library/design-ops/patterns/sets`` by name, or a file with any part of
``library/design-ops/patterns/<en|ko|ja>.json``, where lists replace the whole list. Pictures are drawn pots by default.
A product with ``"scene"`` shows a drawn landscape or a page of software instead, and ``"art": {"scene": NAME}`` does so for
the large pictures. For photos give ``"images": {"loaf": "loaf.jpg"}``, then use the
name as ``"image"`` of a product (and in ``"views"`` for two more pictures of it) and in ``"art"``, which replaces a
standing piece or the brand's mark: ``{"jar": "loaf", "mark": "logo"}``. ``\\n`` in a title is a line break for narrow lines.

An empty list leaves out the part of the page that it fills, such as ``"classes": []``. ``"sections": {"landing": ["Opening", "How it works"]}``
keeps only these parts of a screen, in this order; a wrong name prints the ones there are. A note on stderr counts the texts and
pictures that still come from the sample business.

The document holds the tokens, the components it uses and the screen; layers have keys, so running it again updates
the same screen.
"""
from __future__ import annotations

import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
import copy
import json
from pathlib import Path

import design_pattern_product  # noqa: F401  (registers its patterns)
import design_pattern_public  # noqa: F401  (registers its patterns)
from design_craft import default_prefix
from design_kit import SURFACES, chosen_options, command_words, placed, shared_options
from design_kit_core import LOCALES, Kit
from design_pattern_base import PATTERNS, PHONE, Screen
from design_pattern_content import in_place, left_out, merge, refilled, sample_note, without

CONTENT = Path(__file__).resolve().parents[1] / 'library' / 'design-ops' / 'patterns'
WIDTHS = (390, 768, 1440)
OLD_KEYS = 'if Draftmaru 4.3.0 or earlier built this screen in Figma, and parts were already left out of it, delete that screen before you run this document; its layers have other keys and would be mixed into other sections'
NARROWEST, WIDEST = 320, 1920
# Regular exists under this name in every family; bold serif cuts are named differently from family to family.
SERIFS = {'latin': 'Newsreader', 'ko': 'Noto Serif KR', 'ja': 'Noto Serif JP'}


def content_sets():
    return sorted(path.stem for path in (CONTENT / 'sets').glob('*.json'))


def untranslated(content):
    """Parts of the text that ``content`` leaves in the language of the kit."""
    return [key for key in json.loads((CONTENT / 'en.json').read_text(encoding='utf-8')) if key not in content and key not in ('images', 'art', 'clock', 'sections')]


def build(name, **options):
    """Design-ops document of one screen."""
    return compose(name, **options)[0]


def compose(name, *, brand='#2E6A57', surface=None, script='latin', width=None, variant=None, content=None, mode='light', heading=None, prefix=None, voice='plain', modes=('light', 'dark'), exact_brand=False, at=None):
    """``(document, notes)`` of one screen; the notes say what a person should know before showing it."""
    if name not in PATTERNS:
        raise ValueError(f'Unknown pattern {name!r}; use one of {", ".join(PATTERNS)}')
    meta = PATTERNS[name]
    variant = variant or next(iter(meta['variants']))
    width = width or meta['width']
    if variant not in meta['variants']:
        raise ValueError(f'{name} has no variant {variant!r}; use one of {", ".join(meta["variants"])}')
    if not NARROWEST <= width <= WIDEST:
        raise ValueError(f'The width must be between {NARROWEST} and {WIDEST}')
    if mode not in ('light', 'dark', 'both'):
        raise ValueError('The mode must be light, dark or both')
    tones = ('light', 'dark') if mode == 'both' else (mode,)
    if not set(tones) <= set(modes):
        raise ValueError(f'collections with the mode {", ".join(modes)} only cannot show a {mode} screen')
    sample = json.loads((CONTENT / f'{LOCALES[script]}.json').read_text(encoding='utf-8'))
    words = merge({**sample, **({'status': {}} if (content or {}).get('status') else {})}, copy.deepcopy(content or {}))  # Statuses have names of their own.
    if unknown := set(words['sections']) - set(PATTERNS):
        raise ValueError(f'sections has no screen {", ".join(sorted(unknown))}; use one of {", ".join(PATTERNS)}')
    gone, empty = left_out(name, words, content, sample)
    # Screens show up to eight products; a shorter list repeats.
    if words['products']:
        words['products'] = [words['products'][at % len(words['products'])] for at in range(max(8, len(words['products'])))]
    # Working screens on a phone take the mobile sizes: 16 px in fields and 48 px targets.
    surface = surface or ('mobile' if width < PHONE and meta['surface'] == 'product' else meta['surface'])
    face = heading or (SERIFS[script] if meta['serif'] and voice == 'plain' else None)
    fonts = {'heading': {'family': face, 'styles': {'600': 'Regular', '700': 'Regular'}}} if face and not heading else {'heading': face} if face else None
    if fonts:
        fonts['body'] = {'latin': 'Inter', 'ko': 'Noto Sans KR', 'ja': 'Noto Sans JP'}[script]
    # Another heading face must not restyle the screens that share the surface.
    if prefix is None and face:
        prefix = f'{default_prefix(surface)} {face if heading else "serif"}'
    def new_kit():
        return Kit(brand, surface, script, prefix=prefix, fonts=fonts, voice=voice, modes=modes, exact_brand=exact_brand)
    kit = new_kit()
    views = []
    for step, tone in enumerate(tones):
        try:
            page = Screen(kit, words, width, meta['title'], sections=words['sections'].get(name), gone=gone)
            screen = meta['variants'][variant](page)
            if page.sections:
                raise ValueError(f'{name} is one piece at this width; "sections" cannot rearrange it')
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as problem:
            if not content or type(problem) is ValueError and not empty:
                raise
            if empty:
                raise ValueError(f'this screen needs at least one row in {" or ".join(empty)}; the pattern "states" shows an empty list') from problem
            raise ValueError(f'the content does not have the shape of {LOCALES[script]}.json ({type(problem).__name__}: {problem}); keep the keys and the number of parts in each row') from problem
        if gone:
            screen = without(screen, gone)
        if gone or words['sections'].get(name):
            # A kit of its own, so that components of the parts that are left out stay out of the document.
            screen = in_place(screen, meta['variants'][variant](Screen(new_kit(), refilled(name, words, content, sample), width, meta['title'])))
        screen['_as'] = f'screen/{name}/{variant}/{width}/{tone}'
        views.append(screen['_as'])
        screen.update(placed(at, step * (width + 80)))
        if tone == 'dark':
            if len(modes) > 1:
                screen['modes'] = {'craft.color': 'Dark'}
            screen['name'] += ', dark'
        kit.add(screen)
    document = kit.document(kit.home(**placed(at, len(tones) * (width + 80))), views)
    used = json.dumps(document['ops'])
    images = {key: path for key, path in words['images'].items() if f'"$image": {json.dumps(key)}' in used or f'"image": {json.dumps(key)}' in used}
    if images:
        document['images'] = images
    shown = [*kit.body, *(op for op in kit.library if op.get('as') in kit.pictures)]
    return document, [*kit.theme['notes'], *([OLD_KEYS] if gone or words['sections'].get(name) else []), *filter(None, [sample_note(name, shown, content, sample)])]


def main(argv=None):
    parser = argparse.ArgumentParser(prog='design_patterns.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='print the patterns with their variants')
    make = commands.add_parser('build', help='print the design-ops document of one screen')
    make.add_argument('name', metavar='NAME')
    make.add_argument('--surface', choices=SURFACES, help='default: what suits the pattern')
    shared_options(make)
    make.add_argument('--width', type=int, help='390, 768, 1440 or any width from 320 to 1920')
    make.add_argument('--variant', help='composition, see "list"')
    make.add_argument('--mode', choices=('light', 'dark', 'both'), help='colour mode of the screen (default: light)')
    make.add_argument('--heading', metavar='FAMILY', help='font family for headings')
    make.add_argument('--content', metavar='SET|FILE', help='content set from "list", or JSON that replaces parts of the content')
    args = parser.parse_args(command_words(argv))
    if args.command == 'list':
        rows = [{'pattern': name, 'title': meta['title'], 'surface': meta['surface'], 'variants': list(meta['variants']), 'width': meta['width']} for name, meta in PATTERNS.items()]
        print(json.dumps({'patterns': rows, 'widths': WIDTHS, 'content': [f'library/design-ops/patterns/{locale}.json' for locale in LOCALES.values()], 'sets': content_sets()}, ensure_ascii=False, indent=1))
        return 0
    try:
        place = CONTENT / 'sets' / f'{args.content}.json' if args.content in content_sets() else args.content and Path(args.content)
        content = json.loads(place.read_text(encoding='utf-8')) if place else None
        if place and not isinstance(content, dict):
            raise ValueError('the content must be an object')
        if content and isinstance(content.get('images'), dict):
            if wrong := [key for key, path in content['images'].items() if not isinstance(path, str)]:
                raise ValueError(f'images.{wrong[0]} must be the path of a picture')
            # Paths count from the content file; the document may be written anywhere.
            content['images'] = {key: str((place.parent / path).resolve()) for key, path in content['images'].items()}
        if content and len(content) > 8 and untranslated(content):
            # A file with most of the text is a language of its own; what it misses would show up in another one.
            print(f'note: the content has no {", ".join(untranslated(content))}; screens show the text of the kit there', file=sys.stderr)
        mode = args.mode or args.single_mode or 'light'
        document, notes = compose(args.name, surface=args.surface, width=args.width, variant=args.variant, content=content, mode=mode, heading=args.heading, at=args.at, **chosen_options(args))
        for note in notes:
            print(f'note: {note}', file=sys.stderr)
    except (OSError, ValueError) as problem:
        print(f'error: {problem}', file=sys.stderr)
        return 1
    print(json.dumps(document, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
