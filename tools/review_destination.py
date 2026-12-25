"""One destination policy for new UI: Figma Design, or local-only output that the user asked for.

The host states the destination. The patterns only suggest one, and say when the host has to state it."""
import re

from design_intent import MAY_EXCLUDE

FIGMA = r'(?:figma|피그마|フィグマ)'
# Excluding a transport, optional mode or host tool does not exclude the design file.
CAPABILITY = r'(?:mcp|dev\s*mode|dev\s*모드|개발(?:자)?\s*모드|開発モード|computer\s*use|컴퓨터\s*사용|hooks?)'
LOCAL = (r'\blocal[-\s]+html\b|\b(?:html|web)[-\s]+only\b|\bonly\s+(?:local\s+)?html\b|'
         r'로컬\s*html|html로만|html\s*(?:화면|페이지|파일|시안)?\s*만(?!들)|웹\s*(?:페이지|사이트|화면|시안)?\s*만(?!들)|html\s*(?:だけ|のみ)')
NO_FIGMA = (rf'(?:\bwithout(?:\s+using)?|\bno(?:\s+need\s+for)?|\bexclude|\bskip|\binstead\s+of|'
            rf'do\s+not\s+(?:use|create(?:\s+an?)?)|don.t\s+(?:use|create(?:\s+an?)?))\s+{FIGMA}|'
            rf'{FIGMA}\s+(?:is\s+)?not\s+needed|'
            rf'{FIGMA}\s*(?:을|를|는|은|이|가|は|を|が)?\s*(?:(?:파일|ファイル)\s*(?:을|를|은|는|이|가|は|を|が)?\s*)?'
            rf'(?:(?:생성|작업|제작|디자인)\s*)?(?:없이|제외|미사용|사용하지|쓰지|말고|なし|不要|使わ(?:ない|ず)|いらない|'
            rf'필요\s*없|안\s*써|아니라|대신|(?:로)?\s*하지\s*말|만들지\s*마)')
# "No Figma file yet ... create it in Figma" names the destination; the missing file is not an exclusion.
PLACE_IN_FIGMA = rf'\bin\s+{FIGMA}|{FIGMA}\s*(?:에서?|で|に)'


def read(text):
    """The destination that the text names, and whether the wording leaves no doubt."""
    s = re.sub(r'figma[-\s]*flow|피그마\s*플로우', ' ', text or '', flags=re.I)
    # Keep other occurrences of Figma (including attached Korean particles) intact.
    s = re.sub(rf'{FIGMA}\s*(?:의\s*)?{CAPABILITY}', ' optional-tool ', s, flags=re.I)
    if not re.search(FIGMA, s, re.I):
        return ('local' if re.search(LOCAL, s, re.I) else None), True
    bans = [m for m in re.finditer(NO_FIGMA, s, re.I)
            if not (re.search(r'file|파일|ファイル', s[m.start():m.end() + 8], re.I) and re.search(PLACE_IN_FIGMA, s, re.I))]
    if bans:
        # A ban on a new file can still mean the present file. Plain local HTML settles it.
        rest = re.sub(NO_FIGMA, ' ', s, flags=re.I)
        return 'local', bool(re.search(LOCAL, s, re.I)) or not re.search(FIGMA + '|file|파일|ファイル', rest, re.I)
    # What leaves out a tool, a comparison or another noun says nothing about Figma.
    other = (rf'(?:\b(?:without|no)\s+)?{CAPABILITY}(?:\S?\s*(?:없이|금지|제외|なし|禁止))?|\b(?:without|no)\s+\w+(?![^,;.!?\n]*{FIGMA})|'
             r'비교\s*(?:없이|하지|안\s)|比較(?:なし|しない)')
    near = re.sub(other, ' ', s, flags=re.I)
    return 'figma', not any(re.search(MAY_EXCLUDE, part, re.I) for part in re.split(r'[.!?。！？\n]+', near) if re.search(FIGMA, part, re.I))


def requested(text):
    """Return only a named destination; do not treat a bare tool ban as one."""
    return read(text)[0]


def conflict(text, stated, words=None, context=None):
    """Why the text does not carry the stated destination, or None. Exact words of the user settle it."""
    text = text if requested(text) or not context else context
    named, sure = read(text)
    if not sure or stated == (named or 'figma'):
        return None
    if words and words.strip():
        if words not in text:
            return 'The quoted destination words are not in the brief'
        return 'The quoted destination words exclude Figma' if stated == 'figma' and requested(words) == 'local' else None
    return (f'The brief {"excludes Figma" if named == "local" else "does not ask for local-only work"}. Use the destination {named or "figma"}, '
            f'or give the draft command the exact words of the brief that ask for {stated} in --destination-words')


def unclear(text):
    """What the host has to state, or None when the text settles it."""
    return None if read(text)[1] else 'The request names Figma next to words that can exclude it. State figma or local'


def resolve(brief, *, explicit=None, words=None, graph_requires=False, context=None):
    """Called for UI creation only. A planned Figma review grants no authority to write."""
    if explicit not in (None, 'local', 'figma'):
        raise ValueError('Review destination must be local or figma')
    problem = explicit and conflict(brief, explicit, words, context)
    if problem:
        raise ValueError(problem)
    destination = explicit or requested(brief) or requested(context) or 'figma'
    if graph_requires and destination == 'local':
        raise ValueError('Canonical graph requires Figma review; local comparison is insufficient')
    return destination
