"""Regenerate the standalone card preview from the reviewed consumer mapping."""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parent


def color(value):
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError('Card colors must be six-digit hex values')
    return value


def render():
    mapping = json.loads((ROOT / 'cards.json').read_bytes())
    pin = mapping['graph']
    if pin['path'] != 'graph.json':
        raise ValueError('Expected the example graph.json pin')
    raw = (ROOT / 'graph.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin['sha256']:
        raise ValueError('Review the changed graph before updating its SHA-256 in cards.json')
    graph = json.loads(raw)
    nodes = {row['id']: row for row in graph['nodes']}
    cards = []
    for row in mapping['consumers']:
        node = nodes[row['screen']]
        label = next(element['text'] for element in node['elements'] if element['id'] == 'title')
        image = row['path']
        size = label['fontSize']
        if not re.fullmatch(r'assets/[a-zA-Z0-9_-]+\.(?:svg|png|jpe?g)', image):
            raise ValueError('Expected a local card image under assets/')
        if type(size) not in (int, float) or not 0 < size <= 512:
            raise ValueError('Invalid card title font size')
        name = escape(label['characters'])
        style = f'background:{color(node["layout"]["background"])};color:{color(label["color"])}'
        cards.append(f'<article data-card="{escape(row["id"])}" style="{style}">'
                     f'<img src="{image}" alt="" width="64" height="64">'
                     f'<h2 style="font-size:{size}px">{name}</h2></article>')
    title = escape(graph['title'])
    return f'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root{{font-family:system-ui,sans-serif}}main{{max-width:680px;margin:10vh auto;padding:24px}}h1{{font:500 42px Georgia,serif}}section{{display:flex;gap:16px;flex-wrap:wrap}}article{{flex:1;min-width:180px;padding:24px;border:1px solid #a8b8a9}}img{{display:block;width:64px;height:64px;object-fit:contain}}
</style>
<main><h1>{title}</h1><section>
''' + '\n'.join(cards) + '\n</section></main></html>\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='Update the file-openable index.html')
    options = parser.parse_args()
    page = ROOT / 'index.html'
    try:
        content = render().encode()
        if options.write:
            page.write_bytes(content)
        elif page.read_bytes() != content:
            raise ValueError('The preview is stale. Run render.py --write.')
    except (OSError, ValueError, KeyError, StopIteration, TypeError) as exc:
        parser.exit(1, f'{exc}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
