#!/usr/bin/env python3
"""List or plan the three independent campaign forms without executing production."""
if __name__ == '__main__' and not __package__:
    import sys
    sys.dont_write_bytecode = True  # Adds no file to the installed folder, also without -B.
    import host_versions
    host_versions.use_environment()

import argparse
import json
from pathlib import Path
import re

DATA = Path(__file__).resolve().parents[1] / 'library/campaign-forms.json'
PATTERNS = {
    'commemorative-event': r'commemorative|anniversary|기념[·\s-]?(?:행사|이벤트|특설|형)|기념.*행사|주년|행사형|記念|周年',
    'launch-reveal': r'launch[ -]?reveal|출시[·\s-]?(?:공개|형|예고|발표)|출시.*공개|공개형|사전등록|사전예약|신작\s*공개|preregistration|pre.registration|reveal|事前登録',
    'participation-promotion': r'participation[ -]?promotion|참여[·\s-]?(?:프로모션|형|이벤트)|참여.*프로모션|프로모션형|participation|promotional|参加',
}
LEFT_OUT = r'(?:제외|말고|없이|금지|빼(?:고|\s*[줘주]))'


def load(path=DATA):
    data = json.loads(Path(path).read_text())
    if data.get('schema') != 'draftmaru-campaign-forms-v1' or {r.get('id') for r in data.get('forms', [])} != set(PATTERNS):
        raise ValueError('Expected the three versioned campaign form definitions')
    return data


def _suggest(prompt, context, data):
    """The form IDs that the words point to, and whether the wording leaves no doubt."""
    def mentions(text):
        positive, excluded = set(), set()
        for key, pattern in PATTERNS.items():
            for hit in re.finditer(pattern, text, re.I):
                before, after = text[max(0, hit.start() - 16):hit.start()], text[hit.end():hit.end() + 16]
                denied = (re.search(r'(?:not|without|exclude)(?:\s+(?:the|an?))?\s*$', before, re.I) or
                          re.match(r'(?:형|캠페인|은|는|을|를|\s)*' + LEFT_OUT, after))
                (excluded if denied else positive).add(key)
        return positive - excluded, excluded
    current, excluded = mentions(prompt)
    menu, _ = mentions(context)
    by_number = {row['number']: row['id'] for row in data['forms']}
    numbers = {int(n) for n in re.findall(r'(?<!\d)([123])(?!\d)', prompt)}
    excluded.update(by_number[int(n)] for n in re.findall(r'(?<!\d)([123])\s*번(?:은|을|는|\s)*' + LEFT_OUT, prompt))
    numeric_only = re.fullmatch(r'\s*[123](?:\s*[,/+·]\s*[123])*\s*(?:모두|전부|함께|all|both)?\s*', prompt, re.I)
    everything = re.search(r'모두|전부|함께|계속|이대로|\ball\b|\bboth\b|\bcontinue\b', prompt, re.I)
    # Form names win. A number is an answer with 번 after a menu; elsewhere it can be a count or a date.
    picked = {by_number[n] for n in numbers} if numeric_only or re.search(r'[123]\s*번', prompt) and (menu or re.search(r'유형|형태', prompt)) else set()
    if current:
        selected = current
    elif picked - excluded:
        selected = picked
    else:
        selected = menu if excluded or everything or not re.search(r'만\b|only|제외|없이', prompt, re.I) else set()
    # Only a bare number, "all" or a form name is a plain answer. Any other wording is a question for the host.
    rest = re.sub('|'.join(PATTERNS.values()), '', prompt, flags=re.I)
    plain = numeric_only or re.fullmatch(r'(?:\s|[,.!·+/&]|형|캠페인|campaign|and|모두|전부|all|both|全部|すべて)*', rest, re.I)
    return selected - excluded, bool(plain) or not (current or menu or excluded or picked)


def select(prompt, context=None, data=None, stated=None):
    """The planned forms, and what the host has to state. The stated numbers or IDs win over the words."""
    data = data or load()
    ids = {str(row['number']): row['id'] for row in data['forms']}
    if stated is None:
        selected, sure = _suggest(prompt, context or '', data)
        problem = None if sure else 'The words do not plainly say which campaign forms the user wants. State their numbers, all, or none'
    else:
        stated = list(ids) if stated == ['all'] else [] if stated == ['none'] else stated
        selected, problem = {ids.get(name, name) for name in stated}, None
        if not selected <= set(ids.values()):
            raise ValueError('Forms must be all, none, or some of ' + ', '.join(f'{number} ({name})' for number, name in ids.items()))
    return [dict(row, status='planned', evidence='Content/asset coverage proposal; actual production and behavior remain unverified')
            for row in data['forms'] if row['id'] in selected], problem


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt')
    p.add_argument('--context')
    p.add_argument('--forms', help='What the user chose: numbers or IDs with commas, all, or none')
    a = p.parse_args()
    stated = [name.strip() for name in a.forms.split(',')] if a.forms else None
    if stated and not a.prompt:
        p.error('--forms needs --prompt with the exact words of the user')
    forms, problem = select(a.prompt, a.context, stated=stated) if a.prompt else (load()['forms'], None)
    print(json.dumps({'schema': 'draftmaru-campaign-forms-v1', **({'stated': stated, 'prompt': a.prompt} if stated else {}),
                      **({'unclear': [{'topic': 'forms', 'option': '--forms', 'reason': problem}]} if problem else {}),
                      'forms': forms}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
