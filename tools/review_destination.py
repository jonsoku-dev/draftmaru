"""One destination policy for new UI: Figma Design, or local-only output that the user asked for.

The host states the destination. The patterns only suggest one, and say when the host has to state it."""
import re

from design_intent import MAY_EXCLUDE

FIGMA = r'(?:figma|피그마|フィグマ)'
# Excluding a transport, optional mode or host tool does not exclude the design file.
CAPABILITY = r'(?:mcp|dev\s*mode|dev\s*모드|개발(?:자)?\s*모드|開発モード|computer\s*use|컴퓨터\s*사용|hooks?)'
# A part of Figma, or a copy that somebody can see without it. Leaving that out leaves the design file in.
FEATURE = (r'(?:ai|comments?|variables?|styles?|plug-?ins?|widgets?|annotations?|community|auto[-\s]?layout)(?![a-z])|'
           r'댓글|코멘트|주석|변수|스타일|플러그인|위젯|커뮤니티|오토\s*레이아웃|コメント|注釈|変数|バリアブル|スタイル|プラグイン|ウィジェット|コミュニティ|オートレイアウト')
SEEN_WITHOUT = (rf'\beven\s+without\s+{FIGMA}|\b(?:people|anyone|everyone|someone|those|colleagues|clients?)\s+without\s+{FIGMA}|'
                rf'\b(?!you\b)\w+\s+can\s+(?:view|see|open|read|check|share)\b[^,;.!?\n]*?\bwithout\s+{FIGMA}|{FIGMA}\s*(?:이|가)?\s*없(?:이|어)도(?!\s*(?:돼|되|괜찮|좋|가능))')
# "Also save a local HTML copy" adds a file. It leaves nothing out.
EXTRA_LOCAL = (r'\b(?:also|additionally)\b[^.!?\n]*?\blocal[-\s]+html\b(?!\s+only)|\blocal[-\s]+html\b(?=\s+(?:\w+\s+)?(?:copy|backup|export|too|as\s+well)\b)|'
               r'로컬\s*html\s*(?:파일|사본|버전)?(?:을|를|로)?\s*(?:도(?![가-힣])|같이|함께|추가)')
WEB_ONLY = r'(?:\bweb[-\s]+only\b|웹\s*(?:페이지|사이트|화면|시안)?\s*만(?!들))'
LOCAL = (r'\blocal[-\s]+html\b|\bhtml[-\s]+only\b|\bonly\s+(?:local\s+)?html\b|'
         r'로컬\s*html|html로만|html\s*(?:화면|페이지|파일|시안)?\s*만(?!들)|html\s*(?:だけ|のみ)|' + WEB_ONLY + r'(?!\s*(?:먼저|우선|first\b))')
NO_FIGMA = (rf'(?:\bwithout(?:\s+using)?|\bno(?:\s+need\s+for)?|\bexclude|\bskip|\binstead\s+of|'
            rf'do\s+not\s+(?:use|create(?:\s+an?)?)|don.t\s+(?:use|create(?:\s+an?)?))\s+{FIGMA}|'
            rf'{FIGMA}\s+(?:is\s+)?not\s+needed|'
            rf'{FIGMA}\s*(?:을|를|는|은|이|가|は|を|が)?\s*(?:(?:파일|ファイル)\s*(?:을|를|은|는|이|가|は|を|が)?\s*)?'
            rf'(?:(?:생성|작업|제작|디자인)\s*)?(?:없이|제외|미사용|사용하지|쓰지|말고|[な無]し|不要|使わ(?:ない|ず)|いらない|'
            rf'필요\s*없|안\s*써|아니라|대신|(?:로)?\s*하지\s*말|만들지\s*마)')
# A user who names one of these can want something other than a Figma file.
CODE = r'(?<![a-z])(?:html|code|repo(?:sitory)?|codebase|web\s+prototype)(?![a-z])|코드|저장소|레포|コード|リポジトリ'
LATER = r'\blater\b|나중|後で|あとで|今後'
# "No Figma file yet ... create it in Figma" names the destination; the missing file is not an exclusion.
PLACE_IN_FIGMA = rf'\bin\s+{FIGMA}|{FIGMA}\s*(?:에서?|で|に)'

# These words leave Figma itself out, or put it off, without the plain wording above.
MAY_BAN = (rf"\b(?:not|never|no|don['’]?t|without|skip|avoid|instead|rather|out|outside|anywhere\s+but)\s+(?:(?:want|need|use|using|make|draw|create|put|do|design|build|work|add|to|it|them|this|that|any|an?|the|new|in|on|with|of|than)\s+)*{FIGMA}|"
           rf"\bleave\s+{FIGMA}|{FIGMA}\S{{0,3}}\s*(?:\S+\s*)?(?:지\s*(?:마|말)|안\s*(?:써|쓰|쓸|할|해)|말고|빼|됐고|나중|필요\s*없|ないで|[な無]し|抜き|やめ|後で|not\s+(?:needed|necessary)|later)")


def without_tools(text):
    s = re.sub(r'figma[-\s]*flow|피그마\s*플로우|' + SEEN_WITHOUT + '|' + EXTRA_LOCAL, ' ', text or '', flags=re.I)
    # Keep other occurrences of Figma (including attached Korean particles) intact.
    return re.sub(rf"{FIGMA}\s*(?:의\s*)?{CAPABILITY}|{FIGMA}(?:['’]s|の)?[ \t]*(?:의[ \t]*)?(?:{FEATURE})", ' optional-tool ', s, flags=re.I)


def read(text):
    """The destination that the text names, and whether the wording leaves no doubt."""
    s = without_tools(text)
    if not re.search(FIGMA, s, re.I):
        return ('local' if re.search(LOCAL, s, re.I) else None), True
    bans = [m for m in re.finditer(NO_FIGMA, s, re.I)
            if not (re.search(r'file|파일|ファイル', s[m.start():m.end() + 8], re.I) and re.search(PLACE_IN_FIGMA, s, re.I))]
    if bans:
        # A ban on a new file can still mean the present file. HTML or code settles it.
        rest = re.sub(NO_FIGMA, ' ', s, flags=re.I)
        new_file = any(re.search('file|파일|ファイル', s[m.start():m.end() + 8], re.I) for m in bans) and re.search('file|파일|ファイル', rest, re.I)
        return 'local', bool(re.search(LOCAL, s, re.I) or not re.search(FIGMA, rest, re.I) and (not new_file or re.search(CODE, rest, re.I)))
    # What leaves out a tool, a comparison or another noun says nothing about Figma.
    other = (rf'(?:\b(?:without|no)\s+)?{CAPABILITY}(?:\S?\s*(?:없이|금지|제외|なし|禁止))?|\b(?:without|no)\s+\w+(?![^,;.!?\n]*{FIGMA})|'
             r'비교\s*(?:없이|하지|안\s)|比較(?:なし|しない)')
    near = re.sub(other, ' ', s, flags=re.I)
    doubt = any(re.search(MAY_EXCLUDE, part, re.I) for part in re.split(r'[.!?。！？\n]+', near) if re.search(FIGMA, part, re.I))
    return 'figma', not (doubt or re.search(MAY_BAN + '|' + CODE + '|' + LATER, re.sub(r'https?://\S+', ' ', s), re.I))


def requested(text):
    """Return only a named destination; do not treat a bare tool ban as one."""
    return read(text)[0]


def conflict(text, stated, context=None):
    """Why the text plainly says something else than the stated destination, or None."""
    text = text if requested(text) or not context else context
    named, sure = read(text)
    if stated == (named or 'figma') or not sure or named is None and re.search(CODE, text, re.I):
        return None
    return (f'The brief {"excludes Figma" if named == "local" else "does not ask for local-only work"}. Use the destination {named or "figma"}. '
            f'If the user wants {stated}, ask, and add the answer to the brief in the words of the user')


def unclear(text):
    """What the host has to state, or None when the text settles it."""
    return None if read(text)[1] else 'The request names Figma next to words that can exclude or postpone it. State figma or local'


def bans_figma(text):
    """A later message plainly leaves out Figma. "Web only" can also leave out the app, so bans_work asks about it."""
    from design_intent import native_excluded
    return native_excluded(re.sub(WEB_ONLY, ' ', text, flags=re.I))


def bans_work(text):
    """A later message can forbid work in Figma. "The button is not visible in Figma" only reports something."""
    named, _ = read(text)
    return named == 'local' or named == 'figma' and bool(re.search(MAY_BAN, without_tools(text), re.I))


def resolve(brief, *, explicit=None, graph_requires=False, context=None):
    """Called for UI creation only. A planned Figma review grants no authority to write."""
    if explicit not in (None, 'local', 'figma'):
        raise ValueError('Review destination must be local or figma')
    problem = explicit and conflict(brief, explicit, context)
    if problem:
        raise ValueError(problem)
    destination = explicit or requested(brief) or requested(context) or 'figma'
    if graph_requires and destination == 'local':
        raise ValueError('Canonical graph requires Figma review; local comparison is insufficient')
    return destination
