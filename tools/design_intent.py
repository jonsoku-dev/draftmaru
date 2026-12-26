"""Conservative request classification; context inspection is not an aesthetic verdict."""
import re

SELECTION_WAIT = r'wait\s+for\s+(?:my|the user.s)\s+(?:choice|answer|selection)|(?:내\s*)?(?:답|선택)(?:을|를)?\s*기다(?:려|리)'


def _without_urls(text):
    return re.sub(r'https?://\S+', ' ', text, flags=re.I)


# Any word that can leave something out. It never decides: a hit only means that the host has to state the decision.
MAY_EXCLUDE = (r"\b(?:no|not|never|none|without|except|cannot|instead|rather|avoid|free|(?:exclud|skip|omit|drop|remov|leav|los|forget|cut|hid)\w*)\b|n['’]?t\b|"
               r'없|제외|금지|말고|말아|말자|지\s*마|않|빼|빠|뺀|생략|불필요|아니|아닌|안\s|됐|대신|삭제|지우|지워|'
               r'な[しいくけ]|無し|ずに|抜|除|不要|禁止|省|いら|やめ|外し|以外')

# Any word that can stop the author. It can also name a part of the product, so alone it is only a doubt.
_NOT_ON = r"\b(?:do\s+not|don['’]?t|never)\s+(?:proceed|continue|start|go\s+(?:on|ahead))"
_STOP_EN = r'(?:cancel|stop|pause|abort|halt|revoke|reselect|wait)'
_STOP_KO = r'(?:취소|중단|중지|정지|스톱|보류|다시\s*선택(?!(?:할\s*)?\s*필요\s*없|.{0,4}안\s*해도))'
_STOP_JA = r'(?:キャンセル|中止|中断|停止|ストップ|保留|取り消し)'
_MAY_STOP = re.compile(rf'\b{_STOP_EN}\b|\bhold\s+(?:off|on)\b|{_NOT_ON}|{_STOP_KO}|그만|멈춰|잠깐|잠시만|기다려|기다리|(?:진행|계속|시작)(?:하)?지\s*(?:마|말)|'
                       rf'{_STOP_JA}|待って|[止や]め(?:て|る|よう|ます)|(?:進め|続け|始め)ないで', re.I)
# The name of a control stops nobody. The other parts show or describe the product: quoted copy, a list, what a tap or the users do.
_CONTROL = (r"""\b(?:cancel|stop|pause)\b['"’”]?\s+(?:button|label|icon|link)s?\b|(?:취소|중단|중지|정지|보류)['"’”]?\s*(?:버튼|라벨|아이콘|링크)|"""
            r"""(?:キャンセル|停止)['"’”」]?\s*(?:ボタン|アイコン)""")
_PRODUCT = (r""""[^"\n]*"|“[^”\n]*”|「[^」\n]*」|'[^'\n]*[가-힣ぁ-ヶ][^'\n]*'|:[ \t]*\n(?:[ \t]*\S.*(?:\n|$))+|^[ \t]*(?:[-*•·]|\d+[.)])[ \t].*$|"""
            r"""\b(?:users|members|guests|customers|people|players|visitors|subscribers|listeners)\b[^.!?\n]*|\b(?:when|if)\s+(?:tapped|clicked|pressed)\b[^.!?\n]*|"""
            r"""(?:누르|탭하|클릭하|터치하)면[^.!?\n]*|(?:押す|タップする|クリックする)と[^。！？\n]*""")
_WORK_KO = r'(?:작업|시안|디자인|진행|확정)(?:은|는|을|를)?'
_NOW_KO = r'(?:아니|일단|그냥|전부|모두|다|이제|지금|우선)'
_WORK_JA = r'(?:作業|デザイン|制作)[をは]?'
_END = r"[\s,]*(?:please|thanks?|thank\s+you|now|immediately)?\W*$"
# What an order stops: "it", "here", the work or the request. "Cancel the order" can be a function of the product.
_THE_WORK = (r"(?:\s+(?:(?:right\s+)?(?:here|there|now)\b|every\s*thing\b|yet\b|all\s+of\s+(?:it|this|that)\b|(?:it|that|this|them)\b(?=\W*$|\s*[,;]|\s+(?:and|for|now|please|right|until|all|here)\b)|"
             r"for\s+(?:now|today|the\s+moment|me|us|my\s+(?:answer|reply|approval|feedback|choice|go))\b|a\s+(?:moment|minute|second|sec|bit)\b|"
             r"(?:until|till|before|without)\s+(?:I|me|my|we|our|asking|further|next|tomorrow|tonight|\w+day)\b|(?:page|screen|app|design)\s+(?:\d|work\b|and\s+stop\b)|work\b|"
             r"(?:(?:the|this|that|your|my|our|all|any|last|previous|whole|current)\s+)+(?:work|request|task|job|project|design|draft|mockup|page|screen|app|approval|selection|choice)\b|"
             r"(?:work|edit|design|draw|build|mak|creat|chang|add|do|writ|generat|import)\w*ing\b)|,?\s+and\s+(?:ask|show|tell|let|wait\s+for)\s+(?:me|us|my)\b)")
# Where an imperative to the author stands. After another comma, "and" or "or" the bare word can be one of several controls.
_LEAD = (r"(?:^\W*(?:(?:ok(?:ay)?|no|so|sorry|oh|hey|well|wait|now)\b[\s,]*)*|(?<!yes,\s)\bno\s*,\s*|\bactually\s*,\s*|\b(?:please|just|but|now|actually|wait\s*,|let['’]?s|make\s+it|(?:it|this|that)\s+and|"
         r"(?:can|could|would|will)\s+you|(?:you|we)\s+(?:must|should)|for\s+the\s+moment|(?:I|we)(?:['’]d|\s+would)?\s+(?:want|need|like|have|decided)\s+to|(?:want|need|like|ask(?:ed|ing)?|tell(?:ing)?|told)\s+you\s+to)\s+)")
_ORDER = re.compile('|'.join((
    rf"(?:{_LEAD}(?!wait)|^\W*(?:(?:oh|no|ok(?:ay)?|hey|sorry|please)[\s,]+)*){_STOP_EN}\b(?:{_END}|\s*,\s*(?:I|we|let|don['’]?t|please|(?:this|that|it)(?:['’]s|\s+(?:is|was|looks)))\b)",
    rf"(?:{_LEAD}|[,;:—]\s*|{_NOT_ON}\s+and\s+|\b(?:I|we)\s+){_STOP_EN}\b{_THE_WORK}",
    rf"{_NOT_ON}\b(?:{_END}|,|{_THE_WORK})", r"\bhold\s+(?:off\b|on\b(?=\W*$|,|\s+(?:a|please|until|for)\b))", r"\btake\s+a\s+(?:\w+\s+)?pause\b",
    rf"{_STOP_KO}(?:를|을)?\s*(?:해\s*(?:줘|줄래|주[세시]|라|봐|버려|\W*$)|하자|하죠|합시다|할게|할래|하겠(?:어|습니다)|하세요|하십시오|부탁|바랍|하고\s*싶(?:어|습))",
    rf"^\W*(?:(?:{_NOW_KO}|{_WORK_KO}|이거|그거|방금|요청)\s*)*(?:{_STOP_KO}|잠깐|잠시|그만|멈춰)(?:만|합니다)?(?:이?요)?\W*$",
    rf"^\W*(?:(?:{_NOW_KO}|{_WORK_KO})\s*)+{_STOP_KO}(?:하고|\s+(?!(?:기능|화면|팝업|모달|페이지|정책|사유|내역|상태|처리|후|시|및)))",
    rf"{_STOP_KO}(?!한|할\s*수|된|되|하면|하는|가|료|\s*(?:후|시)\s)[^,]*(?:나중에|내일|다음에|이따)",
    r"잠깐(?:만)?(?:요)?\s*(?:,|기다려|멈춰)|(?:멈춰|기다려)\s*(?:줘|줄래|주세요|주십시오|봐)?(?:요)?\W*$|(?:^|\s)그만\s*(?:해|하자|하세|할|둬|두자|두세|둘래)",
    rf"(?:^\W*|,\s*|아직|더|이상|{_WORK_KO})\s*(?:진행|계속|시작)(?:하)?지\s*(?:마|말)",
    rf"{_STOP_JA}[をにで]?(?:して(?:ください|下さい|くれ|ほしい|欲しい|おいて|もらえ|いただけ)|して[ねよ]?\W*$|しろ|しよう|しましょう|したい(?:です)?\W*$|お願い)",
    rf"^\W*(?:(?:やっぱり|やはり|一旦|いったん|もう|いや|ちょっと|全部|今すぐ)[、\s]*)*(?:{_WORK_JA})?{_STOP_JA}(?:です|します|で|だ)?\W*$",
    rf"(?:^\W*|、|もう|それ[をは]?|これ[をは]?|ちょっと|一旦|いったん|今すぐ|{_WORK_JA})\s*[止や]め(?:て|よう|ましょう|ます)",
    r"(?:^\W*|、|少し|ちょっと)\s*待って(?!いる|る|い)",
    rf"(?:^\W*|、|まだ|これ以上|{_WORK_JA})\s*(?:進め|続け|始め)ないで")), re.I)


# A plain ban of the whole work: "Do not create it." "Do not make the header bigger" only changes the design.
_BANNED = re.compile('|'.join((
    rf"\b(?:do\s+not|don['’]?t|never)\s+(?:create|build|design|make|draw|produce)\b(?!\s+(?:\w+\s+)?app\b)(?:{_THE_WORK}|\s+(?:anything|more))*(?:{_END}|\s*,)",
    rf"^\W*(?:(?:{_NOW_KO}|{_WORK_KO}|이거|그거|이건|그건|아직|더|더\s*이상|아무것도|본제작(?:은|을)?)\s*)*(?:(?:만들|제작하|디자인하|그리)지\s*(?:마|말)|(?:제작|생성)\s*금지)",
    rf"^\W*(?:(?:まだ|もう|これ以上|何も|それ[をは]?|これ[をは]?|{_WORK_JA})[、\s]*)*(?:作ら|作成し|制作し|描か|デザインし)ないで")), re.I)


# "Do not stop" and "I'll wait" let the work go on.
_NO_STOP = (r"\b(?:do\s+not|don['’]?t|never|no\s+need\s+to|without)\s+(?:stop|cancel|paus|wait|abort)\w*|\b(?:I|we)(?:['’]ll|\s+will|\s+can)\s+wait\b|\bcan(?:['’]?t|not)\s+wait\b|"
            r'(?:취소|중단|중지|보류)(?:하)?지\s*(?:마|말)|멈추지\s*(?:마|말)|기다리(?:고\s*있|겠)|待って(?:い)?ます|(?:中止|中断|停止)しないで|止めないで')


def _sentence(pattern, text, ignored):
    parts = re.split(r'[.!?。！？\n]+', re.sub(ignored, ' ', _without_urls(text), flags=re.I | re.M))
    return next((part.strip() for part in parts if pattern.search(part.strip())), None)


def stop_order(text):
    """The sentence that plainly tells the author to stop, or None."""
    return _sentence(_ORDER, text, _CONTROL + '|' + _PRODUCT)


def authoring_held(text):
    """A user hold invalidates an earlier instruction as well as blocking a new one."""
    return stop_order(text) is not None


def stop_unclear(text):
    """The sentence with a stop word that can also name a part of the product, or None. Only the user can tell."""
    return None if stop_order(text) else _sentence(_MAY_STOP, text, _CONTROL + '|' + _NO_STOP)


def work_banned(text):
    return _sentence(_BANNED, text, _CONTROL + '|' + _PRODUCT) is not None


def goes_on(text):
    """An answer that lets the work go on after a doubtful message."""
    return bool(re.search(r'\b(?:go\s+(?:on|ahead)|continue|keep\s+(?:going|working)|proceed|carry\s+on)\b|^\W*(?:yes|yeah|yep|sure|네|넵|예|응|はい|ええ)(?!\w)|'
                          r'(?:계속|진행)\s*(?:해|하|부탁|\W*$)|이어서|続け|進め', text, re.I)
                and not re.search(_NOT_ON + r"|\bnot\s+(?:go|continue|proceed)|지\s*(?:마|말|않)|ないで|안\s*(?:해|하)", text, re.I))


_LOOK_ONLY = r'research[ -]?only|inspect[ -]?only|조사만|리서치만|분석만|검토만|열람만|調査のみ'


def scope_unclear(text):
    """The user can mean that the design work ends too. A ban on the app code alone does not say so."""
    return bool(re.search(_LOOK_ONLY + r'|구현(?:하지\s*(?:마|말)|\s*금지)|(?:do\s+not|don.t|never)\s+(?:implement|(?:build|make|create)\s+(?:\w+\s+)?app)\b', text, re.I))


def authoring_excluded(text):
    if re.search(r'^\s*(?:please\s+)?(?:how\s+(?:do|can|to|should)|explain)\b|'
                 r'(?:방법|절차)(?:만|을|를)?\s*(?:설명|알려)|설명만\s*해|'
                 r'(?:디자인|시안)(?:은|는|을|를)?\s*(?:제외|없이|금지|말고)|'
                 r'\b(?:no|without|skip|exclude)\s+(?:the\s+)?design\b(?!\s+system)', text, re.I):
        return True
    return bool(re.search(_LOOK_ONLY + r'|references?\s+only|참고만|참조만|(?:do not|don.t|never)\s+(?:create|build|design|make|implement)|(?:만들|제작하|디자인하|구현하)지\s*(?:마|말)|(?:제작|생성|구현)\s*금지', text, re.I))


def later_excluded(text):
    """A question such as "How do I open the file?" during the work ends nothing."""
    return authoring_excluded(re.sub(r'^\s*(?:please\s+)?(?:how\s+(?:do|can|to|should)|explain)\b[^.?!\n]*|(?:방법|절차)(?:을|를)?\s*(?:설명|알려)', ' ', text, flags=re.I))


# A plain order for one draft, in the words that people use for it.
_ONE_EN = r'(?:me\s+)?(?:just\s+|only\s+)?(?:one|1|a\s+single)\b'
_ONE_KO = r'\s*(?:딱\s*)?(?:하나|한\s*(?:가지|개|장)|1\s*(?:개|장))(?:만)?'
_WANT_EN = r"(?:I|we)(?:\s+(?:only|just))?(?:\s+(?:need|want)|(?:['’]d|\s+would)\s+like)"
_MAKE_KO = r'(?:디자인|그려|그리|만들|제작|시안|보여\s*(?:줘|줄래|주세요)|부탁|필요|있으면)'
_MAKE_JA = r'(?:デザイン|作|制作|描|見せて|お願い|必要|欲し|ほし)'
_ASKS_FOR_ONE = (rf"\b(?:draw|sketch|mock\s+up|prepare|produce|show\s+me|give\s+me)\s+{_ONE_EN}|\b(?:draw|sketch)\s+(?:an?|the|this)\b|"
                 rf"\b{_WANT_EN}\s+{_ONE_EN}|"
                 r'디자인\s*(?:하나(?:만)?\s*)?(?:해\s*(?:줘|줄래|주세요|주십시오|라|봐)|부탁)|(?:그려|그리)\s*(?:줘|줄래|주세요|자|세요)|'
                 r'(?:시안|디자인|화면|페이지)(?:은|는|이|을|를)?' + _ONE_KO + r'\s*(?:보여\s*(?:줘|줄래|주세요)|부탁|필요해|있으면|면\s*(?:돼|되|충분))|'
                 r'(?:デザイン|作成|制作)を?(?:して(?:ください|下さい|くれ|ほしい|欲しい|\W*$)|お願い)|描いて|'
                 r'(?:[1１一]案|(?:案|デザイン)[をは]?(?:[1１一]つ|ひとつ))(?:だけ)?(?:で|を|見せて|お願い)|(?:画面|ページ|案|デザイン)[がをは]?(?:[1１一]つ|ひとつ)(?:だけ)?(?:お願い|見せて|必要|欲し|ほし)')

# Several designs. A gallery page also shows designs and an inbox drafts, so these words count only in an order or with a choice of the user.
_SEVERAL = (r'(?:[23]|two|three)\s+(?:(?:different|distinct|possible|design|full)\s+)*(?:designs|drafts)\b|디자인(?:을|를)?\s*(?:두|세|2|3)\s*(?:가지|개)|(?:두|세|2|3)\s*(?:가지|개)(?:의)?\s*디자인|'
            r'[23２３二三]\s*案(?![目件])|(?:案|デザイン)[をは]?\s*(?:[23２３二三]つ|ふたつ|みっつ)')
_SEVERAL_ORDERED = (rf"\b(?:(?:show|give|send)\s+(?:me|us)|make|create|design|draw|sketch|prepare|produce|{_WANT_EN}(?:\s+to\s+see)?|(?:can|could)\s+I\s+(?:see|have))\s+(?:me\s+)?(?:{_SEVERAL})(?!\s+(?:in|on)\s+(?:the|each|every)\b)|"
                    rf"(?:{_SEVERAL})(?:만|를|을|로|으로|を|ほど|で)?\s*(?:(?:보여|만들어|그려|뽑아|제안해|준비해|해)?\s*(?:줘(?!야)|줄래|주세요)|부탁|作(?:って|成)|見せて|出して|ください|お願い|描いて|提案して|欲し|ほし)")
_PICKS = (r"\bI(?:['’]ll|\s+will|\s+can|\s+want\s+to|\s+would\s+like\s+to)?\s+(?:pick|choose|select|decide)\b|\blet\s+me\s+(?:pick|choose|select|decide)\b|"
          r'고를게|고르(?:겠|고\s*싶)|골라\s*볼|선택할게|選び(?:ます|たい)|選ばせ')


def authoring_requested(text, *, later=False):
    """A URL supplies context; only creation, reproduction or delegation grants action."""
    if authoring_held(text) or authoring_excluded(text) or re.search(
            r'(?:프롬프트|요청)(?:에서는|이라면|인\s*경우)|\b(?:if|whenever)\s+(?:the\s+)?(?:user|request|brief)\b', text, re.I):
        return False
    if requires_figma_first(text):
        return True
    intent = _without_urls(text)
    return bool(re.search(r'\b(?:create|build|redesign|implement|make|reproduce|recreate|pick|choose)\b|(?:^|[.!?\n]\s*)(?:please\s+)?design\s+|\b(?:can|could|would)\s+you\s+(?:please\s+)?design\s+|디자인해(?:줘|주세요|라|봐)|디자인하(?:자|세요)|\b(?:use|follow|match)\s+(?:(?:the|this|that|provided|attached|existing)\s+)*(?:design|screen|reference)|만들|제작|구현|유지|따라|그대로|골라|정해|알아서.{0,12}(?:해줘|진행)|作成|作って|使って' + ('' if later else '|' + _ASKS_FOR_ONE), intent, re.I))


def native_excluded(text):
    """The text plainly leaves out Figma. A doubtful wording is a question for the host, not a ban."""
    from review_destination import read, without_tools
    target = r'(?:figma|피그마|フィグマ)'
    prohibited = (target + r'(?:는|은|에|에서|을|를)?\s*'
                  r'(?:(?:작업|사용|접근|진입)(?:하)?(?:지\s*(?:마|말)|면\s*안\s*(?:돼|되)|\s*금지)|들어가(?:지\s*(?:마|말)|면\s*안\s*(?:돼|되)))|'
                  r'(?:do not|don.t|never)\s+(?:open|access|enter|work\s+(?:in|on))\s+' + target)
    text_only = (r'(?:^|[.!?\n]\s*)(?:please\s+)?text[-\s]*only\b|'
                 r'\b(?:proceed|work|respond)\s+(?:in\s+)?text\s+only\b|'
                 r'텍스트(?:로만|만으로)\s*(?:진행|작업|응답|설명|답변|해줘)|^\s*텍스트만[.!]?\s*$|'
                 r'텍스트\s*전용(?:으로)?\s*(?:진행|작업)|文字のみ')
    return read(text) == ('local', True) or bool(re.search(prohibited + '|' + text_only, without_tools(text), re.I))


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


def direction_mode(text, *, later=False):
    """How many designs the request asks for. A `later` message mostly talks about the design at hand, so there only the strict words count."""
    def hit(pattern):
        return re.search(pattern, text, re.I)
    if authoring_excluded(text) or authoring_held(re.sub(SELECTION_WAIT, '', text, flags=re.I)):
        return {'mode': 'inspect-context', 'basis': 'non_authoring_request', 'request_quote': None}
    no_compare = hit(r'no\s+compar(?:e|ison|isons)|without\s+compar|do not compare|don.t compare|비교\s*(?:없이|하지\s*(?:마|않|말)|안\s*(?:해|하))|比較(?:なし|しない)')
    compare = hit(r'compare|comparison|alternatives|비교|여러\s*시안|比較|(?:[23]|two|three)\s*(?:(?:different|distinct|possible|design)\s+)?(?:directions|concepts|시안)|시안(?:을|를)?\s*(?:두|세|2|3)\s*(?:가지|개)|(?:두|세)\s*(?:가지|개)\s*(?:시안|방향)')
    single = hit(r'(?:single|one)\s+(?:direction|concept|design)|(?:한\s*가지|한|하나의?|단일)\s*(?:시안|방향)|(?:시안|방향)\s*(?:하나|한\s*가지|1개)(?:만)?')
    if not later:
        one = _ONE_EN + r'\s+(?:[\w-]+\s+){0,3}(?:screen|page|draft|version|mockup|layout|design)\b'
        single = single or hit(
            r'(?:시안|방향|디자인)(?:은|는|이|을|를)?' + _ONE_KO + r'|(?:화면|페이지)(?:은|는|이|을|를)?' + _ONE_KO + r'(?:면\s*(?:돼|되|충분)|(?:를|로)?(?![가-힣])[^.!?\n]{0,15}?' + _MAKE_KO + r')|'
            rf"\b(?:design|draw|sketch|create|make|build|mock\s+up|show|give|{_WANT_EN})\s+{one}|\b(?:just|only)\s+{one}|"
            r'\b(?:one|1|a\s+single)\s+(?:draft|version|mockup|design)\s+(?:is|will\s+be|would\s+be)\s+(?:enough|fine|ok|okay|plenty)\b|'
            r'(?<![第\d１-９])[1１一]案(?![目件])|(?:案|デザイン)[がをは]?(?:[1１一]つ|ひとつ)|'
            r'(?:(?:画面|ページ)[がをは]?(?:[1１一]つ|ひとつ|[1１一]枚)|(?<![第\d１-９])[1１一]画面)(?:だけ|のみ)?[をが]?[^。！？\n]{0,15}?' + _MAKE_JA)
        compare = compare or hit(_SEVERAL if hit(_PICKS) else _SEVERAL_ORDERED if not single else r'(?!)')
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
    reference = hit(r'(?:match|follow|use|reproduce)\s+(?:the\s+)?(?:provided|attached|existing)\s+(?:reference|design|design system)|(?:match|follow|use|reproduce)\s+(?:this|that)\s+(?:screen|design|reference)|(?:첨부(?:한|된)?|기존|이|그)\s*(?:레퍼런스|화면|디자인(?:\s*시스템)?).{0,20}(?:그대로|따라|유지)')
    if not later:
        reference = reference or hit(r'(?:첨부(?:한|된)?|기존|이|그)\s*(?:레퍼런스|화면|디자인(?:\s*시스템)?).{0,20}(?:맞춰|맞게)|'
                                     r'(?:既存|添付|提供|この|その)(?:の|した|された)?(?:デザイン(?:システム)?|画面|リファレンス|参考).{0,20}(?:合わせ|沿っ|従っ|通り|とおり|まま|使って|再現)')
    if reference is None and hit(r'https?://\S+') and authoring_requested(text, later=later):
        reference = hit(r'https?://\S+')
    # A palette alone is insufficient; require separate type, layout and palette constraints.
    constraints = all(hit(p) for p in (r'font|typeface|서체|폰트', r'layout|grid|column|레이아웃|그리드|열', r'#[0-9a-f]{6}\b|palette|팔레트'))
    if no_compare or single or reference or constraints:
        return {'mode': 'direct', 'basis': 'requested_single_direction' if no_compare or single else 'concrete_reference' if reference else 'explicit_type_layout_palette',
                'request_quote': (no_compare or single or reference).group() if no_compare or single or reference else text.strip()}
    return {'mode': 'inspect-context', 'basis': 'direction_unresolved', 'request_quote': None}
