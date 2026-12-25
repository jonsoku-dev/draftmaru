"""Conservative request classification; context inspection is not an aesthetic verdict."""
import re

SELECTION_WAIT = r'wait\s+for\s+(?:my|the user.s)\s+(?:choice|answer|selection)|(?:내\s*)?(?:답|선택)(?:을|를)?\s*기다(?:려|리)'


def _without_urls(text):
    return re.sub(r'https?://\S+', ' ', text, flags=re.I)


# Any word that can leave something out. It never decides: a hit only means that the host has to state the decision.
MAY_EXCLUDE = (r"\b(?:no|not|never|none|without|except|cannot|instead|rather|avoid|free|(?:exclud|skip|omit|drop|remov|leav|los|forget|cut|hid)\w*)\b|n['’]?t\b|"
               r'없|제외|금지|말고|말아|말자|지\s*마|않|빼|빠|뺀|생략|불필요|아니|아닌|안\s|대신|삭제|지우|지워|'
               r'な[しいくけ]|ずに|抜|除|不要|禁止|省|いら|やめ|外し|以外')

# These words stop the author, or name a part of the product.
_STOP = re.compile(r'\b(?:cancel|stop|pause)\b|취소|중단|보류|잠깐|기다려|기다리|다시\s*선택|그만\s*(?:해|하|둬|두)|キャンセル|中止|中断|停止|ストップ|保留|取り消し|待って|待つ', re.I)
_ORDER = (r'\b(?:revoke|reselect)\b|\bhold\s+(?:off|on)\b|^\s*(?:please\s+)?wait\b|\bwait\s+(?:for\s+(?:me|my|the user)|a moment|until)\b|'
          r'\b(?:cancel|stop|pause)\s+(?:(?:all|the|this|your|any|page|screen|app)\s+)*(?:work(?:ing)?|everything|editing|designing|drawing|building)\b|'
          r'(?:작업|시안|디자인|진행|확정)(?:은|는|을|를)?\s*(?:취소|중단|보류)|作業(?:は|を)?\s*(?:キャンセル|中止|中断|停止)|'
          r'(?:do\s+not|don.t|never)\s+(?:proceed|continue|start)|(?:진행|계속|시작)(?:하)?지\s*(?:마|말)|멈춰|(?:進め|続け|始め)ないで|(?:止|や)めて(?:ください|下さい)?\s*$')
# A closing clause such as "..., no, stop" is an order after any request.
_CLOSING = r'(?:[,;:—]|\b(?:but|no|now|actually|wait)\b)[\s,]*(?:please\s+)?$'
_PEOPLE = r'(?:users?|members?|guests?|customers?|people|players?|visitors?|subscribers?|listeners?)'
# English names the work before its object, Korean and Japanese after it.
_WORK_BEFORE = re.compile(r'\b(?:(?:re)?design|create|build|make|draw|add|improve|fix|update|includ(?:es?|ing)|needs?(?!\s+to\b)|with|' + _PEOPLE +
                          r'\s+(?:can|may|to)|lets?\s+' + _PEOPLE + r')\b|'
                          r'\b(?:an?|the|our|my|your|this)\s+(?!moment|time|rest)(?:[\w’\'-]+\s+)?(?=(?:cancel|stop|pause)\s+(?:screen|page|flow|dialog|modal|popup|feature))', re.I)
_WORK_AFTER = re.compile(r'만들어|만드|디자인(?:만)?\s*(?:해|하)|그려|추가|수정|개선|고쳐|바꿔|넣어|구현|제작|할\s*수\s*있|^(?:하는)?\s*(?:화면|페이지|기능|팝업|모달)(?!은|는)|'
                         r'作[っ成りる]|デザイン|追加|直し|改善|^(?:画面|機能|ページ)', re.I)


def _stop(text):
    """'order' for a stop to the author, 'unclear' if the word may name a part of the product, else None."""
    # A control name in a UI brief is not a command to the author.
    text = re.sub(r"""\b(?:cancel|stop|pause)\b['"’”]?\s+(?:button|label|icon|link)s?\b|"""
                  r"""(?:취소|중단|보류)['"’”]?\s*(?:버튼|라벨|아이콘|링크)|(?:キャンセル|停止)['"’”」]?\s*(?:ボタン|アイコン)""", ' ', _without_urls(text), flags=re.I)
    found = None
    for sentence in re.split(r'[.!?。！？\n]+', text):
        word = _STOP.search(sentence)
        if re.search(_ORDER, sentence, re.I):
            return 'order'
        if not word:
            continue
        last = list(_STOP.finditer(sentence))[-1]
        before = _WORK_BEFORE.search(sentence)
        if (not (before and before.end() <= word.start() if word.group().isascii() else _WORK_AFTER.search(sentence[word.end():]))
                or re.search(_CLOSING, sentence[:last.start()], re.I) and not re.search(r'\w', sentence[last.end():])
                or authoring_excluded(sentence)):
            return 'order'
        found = 'unclear'
    return found


def authoring_held(text):
    """A user hold invalidates an earlier instruction as well as blocking a new one."""
    return _stop(text) == 'order'


def stop_unclear(text):
    """The text names a stop that may be a part of the product: only the user can tell."""
    return _stop(text) == 'unclear'


def authoring_excluded(text):
    if re.search(r'^\s*(?:please\s+)?(?:how\s+(?:do|can|to|should)|explain)\b|'
                 r'(?:방법|절차)(?:만|을|를)?\s*(?:설명|알려)|설명만\s*해|'
                 r'(?:디자인|시안)(?:은|는|을|를)?\s*(?:제외|없이|금지|말고)|'
                 r'\b(?:no|without|skip|exclude)\s+(?:the\s+)?design\b(?!\s+system)', text, re.I):
        return True
    return bool(re.search(r'research[ -]?only|inspect[ -]?only|references?\s+only|조사만|리서치만|분석만|참고만|참조만|검토만|열람만|調査のみ|(?:do not|don.t|never)\s+(?:create|build|design|make|implement)|(?:만들|제작하|디자인하|구현하)지\s*(?:마|말)|(?:제작|생성|구현)\s*금지', text, re.I))


def authoring_requested(text):
    """A URL supplies context; only creation, reproduction or delegation grants action."""
    if authoring_held(text) or authoring_excluded(text) or re.search(
            r'(?:프롬프트|요청)(?:에서는|이라면|인\s*경우)|\b(?:if|whenever)\s+(?:the\s+)?(?:user|request|brief)\b', text, re.I):
        return False
    if requires_figma_first(text):
        return True
    intent = _without_urls(text)
    return bool(re.search(r'\b(?:create|build|redesign|implement|make|reproduce|recreate|pick|choose)\b|(?:^|[.!?\n]\s*)(?:please\s+)?design\s+|\b(?:can|could|would)\s+you\s+(?:please\s+)?design\s+|디자인해(?:줘|주세요|라|봐)|디자인하(?:자|세요)|\b(?:use|follow|match)\s+(?:(?:the|this|that|provided|attached|existing)\s+)*(?:design|screen|reference)|만들|제작|구현|유지|따라|그대로|골라|정해|알아서.{0,12}(?:해줘|진행)|作成|作って|使って', intent, re.I))


def native_excluded(text, destination_words=None):
    """The quoted words settle a sentence about the destination, never a ban on access to Figma."""
    from review_destination import requested
    target = r'(?:figma|피그마|フィグマ)'
    prohibited = (target + r'(?:는|은|에|에서|을|를)?\s*'
                  r'(?:(?:작업|사용|접근|진입)(?:하)?(?:지\s*(?:마|말)|면\s*안\s*(?:돼|되)|\s*금지)|들어가(?:지\s*(?:마|말)|면\s*안\s*(?:돼|되)))|'
                  r'(?:do not|don.t|never)\s+(?:open|access|enter|work\s+(?:in|on))\s+' + target)
    text_only = (r'(?:^|[.!?\n]\s*)(?:please\s+)?text[-\s]*only\b|'
                 r'\b(?:proceed|work|respond)\s+(?:in\s+)?text\s+only\b|'
                 r'텍스트(?:로만|만으로)\s*(?:진행|작업|응답|설명|답변|해줘)|^\s*텍스트만[.!]?\s*$|'
                 r'텍스트\s*전용(?:으로)?\s*(?:진행|작업)|文字のみ')
    return requested(text) == 'local' and not destination_words or bool(re.search(prohibited + '|' + text_only, text, re.I))


UI = (r'\b(?:apps?|applications?|websites?|web|landing|dashboard|pages?|games?|campaign|screens?|ui|front[- ]?end)\b|'
      r'앱|어플|게임|캠페인|화면|웹|페이지|사이트|랜딩|대시보드|アプリ|ゲーム|キャンペーン|ページ|画面')
DESIGN = r'\b(?:re)?design(?:ing|ed|s)?\b(?!\s+system)|디자인(?!\s*시스템)|시안|デザイン'
IMPLEMENT = (r'\b(?:build|develop|implement|scaffold)(?:ing)?\b(?!\s+(?:(?:an?|the|clickable|interactive)\s+)*(?:prototype|mockup)\b)|'
             r'\b(?:make|create|code|generate|turn\s+(?:it|this)\s+into)\s+(?:(?:an?|the|this|working|mobile|web)\s+)*(?:app|application|website|game|it)\b|'
             r'개발(?!자|\s*모드)|구현|코딩|(?:앱|어플)(?:을|이|도|까지|으로)?\s*(?:만들|생성|제작|초기화)|開発|実装')


def implementation_excluded(prompt):
    """A design-only request or hold also excludes generation of a build prompt."""
    text = _without_urls(prompt)
    if authoring_held(re.sub(SELECTION_WAIT, '', text, flags=re.I)):
        return True
    return bool(re.search(
        r'\b(?:design|research|inspection|review)[ -]only\b|\bonly\s+(?:the\s+)?design\b|'
        r'\b(?:no|without|skip|exclude|do not|don.t|never)\s+(?:app\s+)?(?:build|implement|develop|scaffold|cod)|'
        r'\b(?:hold|pause|stop|cancel)\s+(?:(?:off|on|the|app)\s+)*(?:build|implement|develop|scaffold|cod)|'
        r'\b(?:do not|don.t|never)\s+(?:make|create|generate)\s+(?:(?:an?|the)\s+)?(?:app|website|game)\b|'
        r'(?:개발|구현|코딩|앱\s*생성)(?:은|는|을|를)?\s*(?:없이|제외|금지|말고|보류|중단|취소|안\s*(?:할|해|하)|하지\s*(?:마|말|않))|'
        r'(?:앱|어플)(?:은|는|을|를)?\s*(?:만들|생성하|제작하)지\s*(?:마|말|않)|'
        r'(?:시안|디자인|조사|분석)만\s*(?:보여|진행|만들|해\s*(?:줘|주세요))|'
        r'(?:開発|実装)(?:は|を)?(?:なし|不要|しない|保留|中止|中断)|デザインのみ', text, re.I))


def _app_excluded(text):
    return (implementation_excluded(text) or authoring_excluded(text) or native_excluded(text)
            or bool(re.search(r'^\s*(?:please\s+)?(?:review|inspect)\b', text, re.I)))


def continues_design(text):
    """A menu number or an isolated 'all' does not resume an app request."""
    return bool(re.search(r'\bcontinue\b|계속|이어서|그대로\s*(?:진행|만들)|続けて', _without_urls(text), re.I))


def _continues_implementation(text):
    # Keep an explicit UI subject or a back-reference. A build verb alone can
    # target an entirely unrelated artifact in the new turn.
    return bool(re.search(IMPLEMENT, text, re.I) and (
        re.search(UI, text, re.I) or re.search(
            r'\b(?:it|this|that|those|them|after approval)\b|(?:확정|픽스|승인|이걸|그걸|바탕으로|기반으로)|'
            r'^\s*(?:이제\s*|그럼\s*)?(?:개발|구현|코딩)|'
            r'^\s*(?:(?:now|then|please)\s+)*(?:build|implement|develop|scaffold)[.!]?\s*$', text, re.I)))


def _combined(text):
    from review_destination import requested
    if not re.search(UI, text, re.I) or not re.search(IMPLEMENT, text, re.I):
        return False
    if re.search(DESIGN, text, re.I):
        return True
    # "Make a screen in Figma" names a destination, not a second deliverable.
    return requested(text) == 'figma' and bool(re.search(
        r'\b(?:first|then|after|once|before)\b|먼저|부터|확정|픽스|승인|이후|→|先に|確定', text, re.I))


def requires_figma_first(prompt, *, context=None):
    """Plan the review gate. Context can add a prerequisite, never authorise a write."""
    from review_destination import requested
    text = _without_urls(prompt)
    if _app_excluded(text):
        return False
    if _combined(text):
        return True
    if not context:
        return False
    prior = _without_urls(context)
    if _app_excluded(prior):
        return False
    if not _continues_implementation(text):
        return continues_design(text) and _combined(prior)
    if requested(prior) == 'figma' and re.search(UI, prior, re.I):
        return True
    return _combined(prior + '\n' + text)


def direction_mode(text):
    def hit(pattern):
        return re.search(pattern, text, re.I)
    if authoring_excluded(text) or authoring_held(re.sub(SELECTION_WAIT, '', text, flags=re.I)):
        return {'mode': 'inspect-context', 'basis': 'non_authoring_request', 'request_quote': None}
    no_compare = hit(r'no\s+compar(?:e|ison|isons)|without\s+compar|do not compare|don.t compare|비교\s*(?:없이|하지\s*(?:마|않|말)|안\s*(?:해|하))|比較(?:なし|しない)')
    compare = hit(r'compare|comparison|alternatives|비교|여러\s*시안|比較|(?:[23]|two|three)\s*(?:directions|concepts|시안)|시안\s*(?:두|세|2|3)\s*(?:가지|개)|(?:두|세)\s*(?:가지|개)\s*(?:시안|방향)')
    wait = hit(SELECTION_WAIT)
    comparison_requested = compare and not no_compare
    if compare and no_compare:
        for clause in re.split(r'[,.;!\n]', text):
            positive, negative = re.search(compare.re.pattern, clause, re.I), re.search(no_compare.re.pattern, clause, re.I)
            if positive and (negative is None or positive.start() < negative.start()):
                comparison_requested = True
                compare = positive
                break
    if wait or comparison_requested:
        return {'mode': 'compare', 'basis': 'requested_comparison_or_selection', 'request_quote': (wait or compare).group()}
    if requires_figma_first(text):
        return {'mode': 'direct', 'basis': 'design_then_implementation', 'request_quote': text.strip()}
    single = hit(r'(?:single|one)\s+(?:direction|concept|design)|(?:한\s*가지|한|하나의?|단일)\s*(?:시안|방향)|(?:시안|방향)\s*(?:하나|한\s*가지|1개)(?:만)?')
    reference = hit(r'(?:match|follow|use|reproduce)\s+(?:the\s+)?(?:provided|attached|existing)\s+(?:reference|design|design system)|(?:match|follow|use|reproduce)\s+(?:this|that)\s+(?:screen|design|reference)|(?:첨부(?:한|된)?|기존|이|그)\s*(?:레퍼런스|화면|디자인(?:\s*시스템)?).{0,20}(?:그대로|따라|유지)')
    if reference is None and hit(r'https?://\S+') and authoring_requested(text):
        reference = hit(r'https?://\S+')
    # A palette alone is insufficient; require separate type, layout and palette constraints.
    constraints = all(hit(p) for p in (r'font|typeface|서체|폰트', r'layout|grid|column|레이아웃|그리드|열', r'#[0-9a-f]{6}\b|palette|팔레트'))
    if no_compare or single or reference or constraints:
        return {'mode': 'direct', 'basis': 'requested_single_direction' if no_compare or single else 'concrete_reference' if reference else 'explicit_type_layout_palette',
                'request_quote': (no_compare or single or reference).group() if no_compare or single or reference else text.strip()}
    return {'mode': 'inspect-context', 'basis': 'direction_unresolved', 'request_quote': None}
