"""Screens customers see: shop, classes, stories and the app of the studio."""
from __future__ import annotations

import itertools
import math

import design_pattern_art as art
from design_kit_core import col, frame, row
from design_kit_text import natural
from design_pattern_base import pattern


def _section(s, name, *children, joined=False, **props):
    """A band of the page. ``joined`` is for one that follows a band of the same colour: one gap is enough there."""
    side, high = s.d(s.side), s.d(s.pick(48, 64, 96))
    return col(name, *children, **{'gap': s.d(s.pick(24, 32, 40)), 'padding': [0 if joined else high, side, high, side], 'w': 'fill', **props})


def _tiles(s, items, columns, gap=24, lines=40, name='Grid'):
    """Equal columns made of rows. Items that do not fill a row are left out."""
    whole = len(items) // columns * columns
    return col(name, *(row('Row', *items[at:at + columns], gap=s.d(gap), align='start', w='fill') for at in range(0, whole, columns)), gap=s.d(lines), w='fill')


def _product(s, item, size=None, note=None, save=False):
    """A piece in the shop as a product card."""
    size = size or s.kit.card
    high = {'Small': 176, 'Medium': 240, 'Large': 280}[size]
    # Two columns on a small phone are narrower than the picture is high.
    share = min(.76, (s.width - 52) / 2 / high * .94) if s.phone else .74
    return s.kit.use('product-card', {'Picture': s.slot(item, high, share), 'Name': item['name'], 'Price': item['price'], 'Note': note or item['maker'], 'Show save': save}, name_as=item['name'], w='fill', Size=size)


def _shelf(s, pieces, band=72, side=None, glaze='brand'):
    """Pieces of different sizes on one table edge; for other content one wide picture."""
    edge = s.side if side is None else side
    if s.scenic:
        # A drawn scene is three times as wide as high.
        return s.picture({'name': 'Picture', 'scene': s.scenic}, 'fill', max(s.pick(240, 340, 440), round(s.width / 3)))
    # Pieces keep their size, so on a narrow page they are drawn smaller instead of running off the table.
    scale = min(1, (s.width - 2 * edge) / sum(size for _, _, size in pieces))
    stand = [s.stand(shape, name, int(size * scale)) for shape, name, size in pieces]
    return col('Shelf', row('Pieces', *stand, gap=0, align='end', justify='between', w='fill', padding=[0, s.d(edge)]), frame('Table', w='fill', h=band, fill=art.wall(s.kit, glaze)[1]), gap=-round(band * .55), w='fill', itemReverseZIndex=True)


def _large(s, label, emphasis='Primary', **props):
    return s.kit.button(label, emphasis, 'Large', **({'w': 'fill'} if s.phone else {}), **props)


# What a voice does to a page besides type and corners: the crop of the opening picture, the order of the story, the last
# band and one mark of its own at the steps.
LAYOUT = {
    'plain': {'picture': (480, 400), 'order': None, 'band': 'full'},
    'craft': {'picture': (400, 520), 'order': ('voice', 'how'), 'band': 'paper'},
    'bold': {'picture': None, 'order': ('how', 'voice'), 'band': 'full'},
    'soft': {'picture': (440, 480), 'order': ('voice', 'how'), 'band': 'card'},
}


def _look(s):
    return LAYOUT[s.kit.theme['voice']]


def _title(s, text, **props):
    """The headline of a public page; the bold voice says it one size louder where the line is long."""
    bold = s.kit.theme['voice'] == 'bold'
    return s.text(text, s.pick('heading/xl', 'display/lg', 'display/xl' if bold else 'display/lg'), w='fill', **props)


def _said(s, text, style, role='text/primary'):
    """Somebody's words. The opening mark hangs in the margin, so that the lines start on one edge."""
    first, last = '「」' if s.ja else '“”'
    # Set to the right in a box of its own, so that it touches the text in any face.
    size = s.kit.theme['type'][s.kit.style(style)]['fontSize']
    box = size if s.kit.script != 'latin' else math.ceil(size * .7)
    return col('Quotation', s.text(first, style, role, name='Mark', x=-box, y=0, w=box, textAlignHorizontal='RIGHT', layoutPositioning='ABSOLUTE'), s.text(text + last, style, role, w='fill'), gap=0, w='fill', clipsContent=False)


# Landing ----------------------------------------------------------------------------------------------

def _class_rows(s, limit=4):
    rows = []
    wide = s.kit.wide
    entries = s.t['classes'][:limit]
    # Columns are as wide as their longest text, so they stay columns in every language.
    days, places, prices = (max(wide(text, 'body/md') for entry in entries for text in pick(entry)) + 4 for pick in (lambda e: (e[2], e[3]), lambda e: (e[4],), lambda e: (e[5],)))
    for name, teacher, day, time, seats, price in entries:
        full = seats == s.t['full']
        ink, quiet = ('text/tertiary', 'text/tertiary') if full else ('text/primary', 'text/secondary')
        if s.phone:
            body = [col('Class', s.text(name, 'heading/sm', ink, w='fill'), s.text(s.facts(day, time), 'body/md', ink, w='fill'), s.text(s.facts(teacher, seats), 'body/md', quiet, w='fill'), gap=s.d(4), w='fill'), s.text(price, 'body/md-strong', ink)]
        else:
            body = [col('When', s.text(day, 'body/md', ink), s.text(time, 'body/md', ink), gap=0, w=max(days, s.pick(0, 104, 136))), col('Class', s.text(name, 'heading/sm', ink, w='fill'), s.text(teacher, 'body/md', quiet, w='fill'), gap=s.d(2), w='fill'), s.text(seats, 'body/md', quiet, w=max(places, 104)),
                    s.text(price, 'body/md-strong', ink, w=max(prices, 72), textAlignHorizontal='RIGHT'), frame('No way in', size=[20, 1]) if full else s.kit.icon('arrow-right', 20)]
        rows.append(row(name, *body, gap=s.d(s.pick(16, 24, 24)), align='start' if s.phone else 'center', padding=[s.d(20), 0], w='fill', stroke=s.edge('top', 'border/default')))
    return col('Classes', *rows, gap=0, w='fill', stroke=s.edge('bottom', 'border/default'))


def _step(s, at, name, text):
    """One step. Its number is where a voice shows its hand: none, a serif figure, a solid block or a round tint."""
    voice = s.kit.theme['voice']
    words = col('Words', s.text(name, 'heading/sm', w='fill'), s.text(text, 'body/md', 'text/secondary', w='fill'), gap=s.d(8), w='fill')
    if voice == 'plain':
        mark = None
    elif voice == 'craft':
        mark = s.text(str(at + 1), 'heading/xl', 'accent/text', w=40)
    else:
        fill, ink = ('accent/fill', 'accent/on-fill') if voice == 'bold' else ('accent/subtle', 'accent/text')
        mark = row('Number', s.text(str(at + 1), 'heading/sm', ink), gap=0, justify='center', size=[48, 48], radius=s.d('radius/control'), fill=s.c(fill))
    line = {} if voice in ('bold', 'soft') else {'stroke': s.edge('top', 'border/default')}
    return row(name, mark, words, gap=s.d(20), align='start', padding=[s.d(20), 0], w='fill', **line)


def _how(s, flip=False, **props):
    t = s.t['landing']
    steps = [_step(s, at, name, text) for at, (name, text) in enumerate(t['how'])]
    ruled = {} if s.kit.theme['voice'] in ('bold', 'soft') else {'stroke': s.edge('bottom', 'border/default')}
    words = col('Words', s.text(t['how.title'], s.pick('heading/lg', 'heading/lg', 'heading/xl'), w='fill'), col('Steps', *steps, gap=0, w='fill', **ruled), gap=s.d(s.pick(16, 24, 32)), w='fill')
    image = s.picture(s.feature('how'), s.pick('fill', 280, 520), s.pick(300, 480, 600), share=.72, **({} if s.phone else {'radius': s.d('radius/card')}))
    if s.phone:
        return _section(s, 'How it works', image, words, **props)
    return _section(s, 'How it works', row('Split', *((words, image) if flip else (image, words)), gap=s.d(s.pick(0, 40, 96)), align='center', w='fill'), **props)


def _closing(s):
    """The last offer: on the band colour from edge to edge, on a card in that colour, or on paper between two rules."""
    t, band = s.t['landing'], _look(s)['band']
    paper = band == 'paper'
    ink = {} if paper else {'color': 'band/on-fill'}
    words = col('Words', s.text(t['end'], s.pick('heading/lg', 'heading/lg', 'heading/xl'), w='fill', **ink), s.text(t['end.lead'], 'body/lg', w='fill', **ink), gap=s.d(s.pick(8, 8, 12)), w='fill')
    offer = (col if s.phone else row)('Offer', words, _large(s, t['go'], 'Primary' if paper else 'Inverse', trailing='arrow-right'), gap=s.d(32), w='fill')
    high, side = s.pick(48, 64, 80), s.d(s.side)
    if band == 'full':
        return _section(s, 'Next step', offer, fill=s.c('band/fill'), padding=[s.d(high), side])
    if paper:
        rules = {'stroke': {'color': s.c('text/primary'), 'width': [2, 0, 1, 0], 'align': 'inside'}}
        return _section(s, 'Next step', {**offer, 'padding': [s.d(high), 0], **rules}, padding=[0, side, s.d(high), side])
    card = {**offer, 'padding': [s.d(s.pick(32, 48, 72)), s.d(s.pick(24, 40, 72))], 'radius': s.d('radius/dialog'), 'fill': s.c('band/fill')}
    margin = s.d(s.pick(12, 24, s.side - 48))
    return _section(s, 'Next step', card, padding=[s.d(s.pick(12, 24, 48)), margin, s.d(s.pick(24, 40, 80)), margin])


def _voice(s):
    """One member in large type, next to a piece of theirs."""
    t = s.t['landing']
    name = t['by'].split('、' if s.ja else ',')[0]
    by = row('By', s.kit.use('avatar', {'Initials': name[0]}, Size='Large', fill=s.c('bg/surface')), s.text(t['by'], 'body/md', 'text/secondary', w='fill'), gap=s.d(12), w='fill')
    words = col('Quote', _said(s, t['quote'], s.pick('heading/md', 'heading/lg', 'display/md')), by, gap=s.d(s.pick(20, 24, 32)), w='fill')
    if not s.desktop:
        return _section(s, 'A member', words, fill=s.c('bg/sunken'))
    piece = s.picture(s.feature('quote'), 360, 360, share=.8, radius=s.d('radius/card'))
    return _section(s, 'A member', row('Member', words, piece, gap=s.d(80), w='fill'), fill=s.c('bg/sunken'), padding=[s.d(80), s.d(s.side)])


def _story(s, order, flip=False):
    """How it works and what a member says, in the order of the voice. The steps follow the classes without a second gap."""
    order = _look(s)['order'] or order
    parts = {'how': _how(s, flip=flip, joined=s.follows('How it works', 'Classes', order[0] == 'how')), 'voice': _voice(s)}
    return [parts[name] for name in order]


def landing_shelf(s):
    """The page opens on a shelf of finished work; the headline stands above it like a sign on the wall."""
    t = s.t['landing']
    title = _title(s, t['title'])
    actions = (col if s.phone else row)('Actions', _large(s, t['go']), _large(s, t['second'], 'Tertiary', trailing='arrow-right'), gap=s.d(8), **({'w': 'fill'} if s.phone else {}))
    lead = col('Lead', s.text(t['lead'], 'body/lg', w='fill'), actions, gap=s.d(24), w='fill' if not s.desktop else 416)
    text = col('Words', title, lead, gap=s.d(s.pick(12, 16, 16)), w='fill') if not s.desktop else row('Words', title, lead, gap=s.d(64), align='end', w='fill')
    pieces = s.pick([('bowl', 'celadon', 108), ('jar', 'brand', 170), ('cup', 'cobalt', 84)], [('bowl', 'celadon', 136), ('bottle', 'tenmoku', 208), ('jar', 'brand', 224), ('cup', 'cobalt', 100)],
                    [('bowl', 'celadon', 176), ('bottle', 'tenmoku', 284), ('jar', 'brand', 320), ('cup', 'cobalt', 124), ('vase', 'ash', 252)])
    side = s.d(s.side)
    hero = col('Opening', col('Text', text, gap=0, padding=[s.d(s.pick(40, 64, 80)), side, 0, side], w='fill'), _shelf(s, pieces, s.pick(56, 72, 96)), gap=s.d(s.pick(32, 48, 48)), w='fill', fill=s.c('bg/surface') if s.scenic else art.wall(s.kit, 'brand')[0])
    classes = _section(s, 'Classes', s.heading(t['class.title'], t['class.lead'], style=s.pick('heading/lg', 'heading/lg', 'heading/xl'), shown=True), _class_rows(s))
    return s.site('None', hero, classes, *_story(s, ('how', 'voice')), _closing(s))


def landing_timetable(s):
    """For people who already want to come: the timetable follows the opening at once and its rows are the way in."""
    t, crop = s.t['landing'], _look(s)['picture']
    actions = [_large(s, t['go']), _large(s, t['second'], 'Tertiary', trailing='arrow-right')]
    lead = col('Lead', s.text(t['lead'], 'body/lg', w='fill', maxWidth=600), (col if s.phone else row)('Actions', *actions, gap=s.d(8), **({'w': 'fill'} if s.phone else {})), gap=s.d(s.pick(20, 24, 32)), w='fill')
    words = col('Words', _title(s, t['title']), lead, gap=s.d(s.pick(12, 16, 16)), w='fill')
    pots = [('bottle', 'tenmoku', .66), ('jar', 'brand', .8), ('cup', 'celadon', .34)]
    # Without a crop of its own the picture runs over the whole width, below the words.
    beside = s.desktop and crop
    width, high = crop if beside else s.pick((s.width, 220), (s.width - 80, 260), (s.width - 2 * s.side, 420))
    round_ = s.d('radius/card')
    look = {} if s.phone else {'radius': [width // 2, width // 2, round_, round_] if beside and s.kit.theme['voice'] == 'soft' else round_}
    piece = s.picture({'name': 'Picture', 'scene': s.scenic}, width if beside else 'fill', high, **look) if s.scenic else {**art.group(s.kit, 'brand', pots, width, high, **look), 'w': width if beside else 'fill'}
    side = s.d(s.side)
    if beside:
        top = row('Opening', words, piece, gap=s.d(64), align='center', w='fill', padding=[s.d(64), side, s.d(80), side])
    elif s.desktop:
        top = col('Opening', words, piece, gap=s.d(48), w='fill', padding=[s.d(72), side, s.d(80), side])
    elif s.phone:
        top = col('Opening', piece, {**words, 'padding': [0, side]}, gap=s.d(24), w='fill', padding=[0, 0, s.d(64), 0])
    else:
        top = col('Opening', piece, words, gap=s.d(32), w='fill', padding=[s.d(32), side, s.d(64), side])
    table = col('Classes', s.heading(t['class.title'], t['class.lead'], style=s.pick('heading/lg', 'heading/lg', 'heading/xl'), shown=True), _class_rows(s), gap=s.d(s.pick(20, 24, 32)), padding=[0, side, s.d(s.pick(48, 64, 96)), side], w='fill')
    return s.site('None', top, table, *_story(s, ('voice', 'how'), flip=True), _closing(s))


# Article ----------------------------------------------------------------------------------------------

def _prose(s, blocks, size='body/lg'):
    """Paragraphs with their headings; a heading sits closer to the text it opens than to the text before it."""
    parts = []
    for title, text in blocks:
        words = s.text(text, size, w='fill')
        parts.append(col(title, s.text(title, 'heading/md', w='fill'), words, gap=s.d(12), padding=[s.d(20), 0, 0, 0], w='fill') if title else words)
    return parts


def _more(s, first=264, gap=104):
    """Other stories, on the columns of the story above."""
    t = s.t['article']
    rows = [row(name, s.text(name, 'heading/sm', w='fill'), s.text(time, 'body/md', 'text/secondary'), s.kit.icon('arrow-right', 20), gap=s.d(s.pick(12, 24, 24)), padding=[s.d(20), 0], w='fill', stroke=s.edge('top', 'border/default')) for name, time in t['others']]
    stories = col('Stories', *rows, gap=0, w='fill', stroke=s.edge('bottom', 'border/default'))
    title = s.text(t['next'], 'heading/md', w=first if s.desktop else 'fill')
    body = row('Next', title, stories, gap=gap, align='start', w='fill') if s.desktop else col('Next', title, stories, gap=s.d(20), w='fill')
    return _section(s, 'More', body, padding=[s.d(s.pick(40, 48, 64)), s.d(s.side)], stroke=s.edge('top'))


def _quote(s):
    t = s.t['article']
    return col('Pull quote', _said(s, t['pull'], s.pick('heading/lg', 'heading/lg', 'heading/xl'), 'accent/text'), s.text(t['pull.by'], 'body/md', 'text/secondary', w='fill'), gap=s.d(12), padding=[s.d(16), 0], w='fill')


def article_essay(s):
    """Headline over the full measure, one wide picture, then a narrow column of text with the figures of the firing beside it."""
    t = s.t['article']
    side = s.d(s.side)
    head = col('Head', s.text(t['title'], s.pick('heading/xl', 'display/md', 'display/xl'), w='fill'), s.text(t['lead'], s.pick('body/lg', 'heading/sm', 'heading/md'), 'text/secondary', w='fill', maxWidth=820),
               (col if s.phone else row)('Byline', s.text(t['by'], 'body/md'), s.text(t['date'], 'body/md', 'text/secondary'), gap=s.d(2 if s.phone else 16)), gap=s.d(24), padding=[s.d(s.pick(32, 56, 80)), side, s.d(s.pick(32, 40, 56)), side], w='fill')
    first, height = s.t['products'][0], s.pick(280, 420, max(600, round(s.width / 3)))
    if s.scenic or 'image' in first or 'scene' in first:
        picture = s.picture(first if 'image' in first or 'scene' in first else {'name': 'Picture', 'scene': s.scenic}, 'fill', height)
    else:
        pots = [('bowl', 'celadon', .62), ('cup', 'celadon', .42), ('jar', 'celadon', .84)] if not s.phone else [('bowl', 'celadon', .6), ('jar', 'celadon', .78)]
        picture = {**art.group(s.kit, 'celadon', pots, s.width, height, s.d(s.pick(0, 16, 40))), 'w': 'fill'}
    caption = s.text(t['caption'], 'body/sm', 'text/secondary', w='fill')
    data = col('Firing', *(row(name, s.text(name, 'body/md', 'text/secondary', w='fill'), s.text(value, 'body/md-strong'), gap=s.d(12), padding=[s.d(12), 0], w='fill', stroke=s.edge('top', 'border/default')) for name, value in t['data']), gap=0, w='fill', stroke=s.edge('bottom', 'border/default'))
    prose = _prose(s, t['body'])
    text = col('Text', *prose[:3], _quote(s), *prose[3:], gap=s.d(24), w=s.pick('fill', 600, 640))
    body = row('Story', col('Notes', caption, data, gap=s.d(24), w=264), text, gap=104, align='start', w='fill', padding=[s.d(56), side, s.d(96), side]) if s.desktop else col('Story', caption, text, {**data, 'maxWidth': 600}, gap=s.d(32), padding=[s.d(16), side, s.d(48), side], w='fill')
    return s.site('Third', head, {**picture, 'name': 'Picture'}, body, _more(s))


def article_catalogue(s):
    """A page like an exhibition catalogue: the piece stands on the left, the text runs on the right."""
    t = s.t['article']
    item = s.t['products'][1]
    title = s.text(t['title'], s.pick('heading/xl', 'display/md', 'display/lg'), w='fill')
    words = [title, s.text(t['lead'], 'body/lg', w='fill'), s.text(s.facts(t['by'], t['date']), 'body/md', 'text/secondary', w='fill'), s.line('Rule', fill=s.c('border/default')), *_prose(s, t['body'])]
    label = col('Label', s.text(item['name'], 'body/md-strong', w='fill'), s.text(s.facts(item['maker'], item['note']), 'body/md', 'text/secondary', w='fill'), gap=s.d(2), w='fill')
    side = s.d(s.side)
    if not s.desktop:
        story = col('Story', {**label, 'padding': [0, 0, s.d(16), 0]}, *words, gap=s.d(20), w='fill', maxWidth=600)
        return s.site('Third', s.picture(item, 'fill', s.pick(360, 520, 0), share=.76), col('Page', story, gap=0, padding=[s.d(16), side, s.d(48), side], w='fill'), _more(s))
    # The story takes what is left of 640 and more; the plate gives way first.
    plate = min(480, s.width - 2 * s.side - 744)
    left = col('Plate', s.picture(item, 'fill', round(plate * 1.3), share=.68), label, gap=s.d(16), w=plate)
    right = col('Story', *words, gap=s.d(24), w='fill', maxWidth=664)
    return s.site('Third', row('Catalogue', left, right, gap=104, align='start', w='fill', padding=[s.d(64), side, s.d(80), side]), _more(s, plate))


# Shop -------------------------------------------------------------------------------------------------

# From this width the piece and what is needed to decide stand side by side.
SPLIT = 900


def _facts(s, rows):
    return col('Facts', *(row(name, s.text(name, 'body/md', 'text/secondary', w=112), s.text(value, 'body/md', w='fill'), gap=s.d(16), align='start', padding=[s.d(12), 0], w='fill', stroke=s.edge('top')) for name, value in rows), gap=0, w='fill', stroke=s.edge('bottom'))


def _choose(s):
    """Size and number: what has to be known before the piece can go into the bag."""
    t = s.t['detail']
    sizes = col('Size', s.text(t['size'], 'label/md'), row('Sizes', *(s.kit.use('tag', {'Label': name, 'Show check': False}, name_as=name, State='Selected' if at == 1 else 'Default') for at, name in enumerate(t['sizes'])), gap=s.d(8), h=s.kit.px('control/md') if s.phone else 40), gap=s.d(8))
    count = col('Quantity', s.text(t['count'], 'label/md'), s.kit.use('stepper', name_as=t['count'], State='Lowest'), gap=s.d(8))
    # Both next to each other need about 330; a small phone puts them below each other.
    room = s.width - 40 if s.phone else 400
    whole = sum(s.kit.wide(name, 'label/md') + 52 for name in t['sizes']) + 150
    choice = (row if whole <= room else col)('Choice', sizes, count, gap=s.d(20), **({'justify': 'between', 'align': 'start', 'w': 'fill'} if whole <= room else {'w': 'fill'}))
    stock = row('Stock', s.kit.icon('check-circle', 20, 'Success'), s.text(t['stock'], 'body/md', w='fill'), gap=s.d(8), w='fill')
    return col('Choose', choice, stock, gap=s.d(16), w='fill')


def _buy(s):
    t = s.t['detail']
    return col('Buy', row('Buttons', s.kit.button(t['buy'], size='Large', icon=t['icon'], w='fill'), s.kit.use('icon-button', {'Icon': 'icon/heart'}, name_as=t['save'], Emphasis='Secondary', Size='Large'), gap=s.d(8), w='fill'), s.text(t['delivery'], 'body/md', 'text/secondary', w='fill'), gap=s.d(12), w='fill')


def _maker(s):
    t = s.t['detail']
    return row('Maker', s.avatar(s.t['profile']['initials'], 'Large'), col('Words', s.text(t['maker'], 'body/md-strong', w='fill'), s.text(t['maker.text'], 'body/md', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), gap=s.d(16), align='start', w='fill')


def _same_firing(s):
    items = [_product(s, s.t['products'][at]) for at in ((1, 5) if s.phone else (1, 5, 4) if s.tablet else (1, 5, 4, 6))]
    return _section(s, 'More', s.text(s.t['detail']['more'], 'heading/md', w='fill'), _tiles(s, items, len(items), s.pick(12, 20, 24)), padding=[s.d(s.pick(32, 48, 64)), s.d(s.side)], stroke=s.edge('top'))


def _name(s, item, style):
    """The price is the second thing people look for, so it is large and stands alone."""
    star = {'type': 'STAR', 'name': 'Star', 'size': [14, 14], 'pointCount': 5, 'innerRadius': .45, 'fill': s.c('accent/mark')}
    rating = row('Rating', star, s.text(s.t['detail']['rating'], 'body/md', 'text/secondary', w='fill'), gap=s.d(6), w='fill')
    return col('Name', s.text(item['name'], style, w='fill'), rating, {**s.text(item['price'], 'heading/lg'), 'name': 'Price'}, gap=s.d(8), w='fill')


def _close(s, item, height):
    """The wall of the piece from near, where the glaze stops."""
    return row('Close view', s.stand(item['shape'], item['glaze'], height * 2), gap=0, justify='center', align='center', w='fill', h=height, fill=art.scene(s.kit, item['glaze']), clipsContent=True)


def _trail(s, item):
    crumbs = s.t['detail']['crumbs']
    return s.kit.use('breadcrumb', {'Level 1': crumbs[0], 'Level 2': crumbs[1], 'Current page': item['name']}, Levels='3')


def detail_gallery(s):
    """One large view and two closer ones, then everything needed to decide in a single column."""
    t, item, wide = s.t['detail'], s.t['products'][0], s.width >= SPLIT
    lead = s.text(t['lead'], 'body/lg' if wide else 'body/md', w='fill')
    side = s.d(s.side)
    if not wide:
        body = col('Piece', _name(s, item, 'heading/xl'), lead, _choose(s), _buy(s), _facts(s, t['facts']), _maker(s), gap=s.d(24), padding=[s.d(24), side, s.d(32), side], w='fill')
        return s.site('First', s.picture(item, 'fill', s.pick(360, 520, 0), share=.72), body, _same_firing(s))
    corners = {'radius': s.d('radius/card')}
    # A photo or a scene has no second view of its own; repeating it would look like a mistake.
    if 'image' in item or 'scene' in item:
        closer = [s.picture({**item, 'image': view}, 'fill', 280, **corners) for view in item.get('views', [])[:2]]
    else:
        closer = [{**_close(s, item, 280), **corners}, s.picture(item, 'fill', 280, share=.5, **corners)]
    pictures = col('Pictures', s.picture(item, 'fill', 600 if s.desktop else 460, share=.72, **corners), row('Closer', *closer, gap=s.d(16), w='fill') if closer else None, gap=s.d(16), w='fill')
    choice = col('Piece', _name(s, item, 'heading/xl'), lead, _choose(s), _buy(s), _facts(s, t['facts']), _maker(s), gap=s.d(28), w=432 if s.desktop else 344)
    return s.site('First', col('Page', _trail(s, item), row('Piece and choice', pictures, choice, gap=s.d(64 if s.desktop else 40), align='start', w='fill'), gap=s.d(24), padding=[s.d(24), side, s.d(64), side], w='fill'), _same_firing(s))


def detail_stage(s):
    """The piece alone on a stage as wide as the page; facts and purchase stand below it in two columns."""
    t, item = s.t['detail'], s.t['products'][0]
    side = s.d(s.side)
    stage = s.picture(item, 'fill', s.pick(380, 520, 600), share=.8)
    if s.phone:
        # In the app the way back is on top and the purchase stays in reach of the thumb.
        dots = row('Pages', *(frame(f'Page {at + 1}', size=[16 if at == 0 else 6, 6], radius=s.d('radius/full'), fill=s.c('text/primary' if at == 0 else 'border/control')) for at in range(3)), gap=s.d(6), justify='center', w='fill', padding=[s.d(12), 0, 0, 0])
        body = col('Piece', _name(s, item, 'heading/xl'), s.text(t['lead'], 'body/md', w='fill'), _choose(s), _facts(s, t['facts']), s.text(t['delivery'], 'body/md', 'text/secondary', w='fill'), _maker(s), gap=s.d(24), padding=[s.d(16), side, s.d(32), side], w='fill')
        buy = row('Buy', s.kit.button(t['buy'], icon=t['icon'], w='fill'), s.kit.use('icon-button', {'Icon': 'icon/heart'}, name_as=t['save'], Emphasis='Secondary', Size='Large'), gap=s.d(8), w='fill')
        return s.root(s.status_bar(), s.kit.use('top-bar', {'Title': t['crumbs'][1], 'Action icon': 'icon/share'}, w='fill', Level='Detail with action'), stage, dots, body, s.bottom(buy), fill='bg/surface')
    wide = s.width >= SPLIT
    words = col('Words', _name(s, item, 'heading/xl'), s.text(t['lead'], 'body/lg', w='fill', maxWidth=640 if s.kit.script == 'latin' else 576), _facts(s, t['facts']), gap=s.d(24), w='fill')
    choice = col('Choice', _choose(s), _buy(s), s.line(), _maker(s), gap=s.d(24), w='fill' if not wide else 432 if s.desktop else 344)
    body = (row if wide else col)('Piece', words, choice, gap=s.d(s.pick(24, 40, 96)), w='fill', padding=[s.d(s.pick(24, 40, 56)), side, s.d(64), side], **({'align': 'start'} if wide else {}))
    return s.site('First', stage, body, _same_firing(s))


def _filter_side(s):
    t = s.t['search']
    groups = [col(name, s.text(name, 'body/md-strong', w='fill'), *(row(label, s.kit.use('checkbox', {'Label': label, 'Show description': False}, name_as=label, w='fill', Checked='On' if on else 'Off'), s.text(count, 'body/sm', 'text/secondary'), gap=s.d(8), w='fill') for label, count, on in options), gap=s.d(12), padding=[s.d(20), 0], w='fill', stroke=s.edge('top')) for name, options in t['groups']]
    return col('Filters', *groups, gap=0, w=232)


def _search_page(s, *results):
    """Field, number of results and the filters that are on, then the results."""
    t = s.t['search']
    side = s.d(s.side)
    chosen = sum(on for _, options in t['groups'] for *_, on in options)
    # On a tablet they stand next to the large field and are as high.
    size = 'Large' if s.tablet else 'Medium'
    sort = s.kit.button(t['sort'], 'Secondary', size, trailing='chevron-down')
    tools = [sort] if s.desktop else [s.kit.button(f'{t["filters"]} ({chosen})', 'Secondary', size, icon='filter'), sort]
    title = s.text(t['title'], 'heading/lg', w='fill')
    field = s.search(t['query'], 'fill' if not s.desktop else 560, value=t['query'], size='Large')
    if s.phone:
        # Next to each other while both labels fit.
        beside = sum(natural(tool, s.kit) for tool in tools) * 1.06 + 8 <= s.width - 40
        head = col('Head', title, (row if beside else col)('Tools', *({**tool, 'w': 'fill'} for tool in tools), gap=s.d(8), w='fill'), gap=s.d(16), w='fill')
    elif s.tablet:
        field, head = row('Field and tools', field, *tools, gap=s.d(8), w='fill'), title
    else:
        head = row('Head', title, *tools, gap=s.d(24), w='fill')
    chips = [*(s.kit.use('tag', {'Label': name, 'Show remove': True, 'Show check': False}, name_as=name, State='Selected') for name in t['chips']), s.link(t['clear'])]
    if s.phone and sum(natural(chip, s.kit) + 8 for chip in chips) - 8 > s.width - 40:
        chips.pop()  # Every filter has its own cross; a cut link would look broken.
    gap = s.pick(16, 20, 20)
    if s.phone:
        top = [col('Search', field, head, gap=s.d(gap), padding=[0, side], w='fill'), row('Chosen', *chips, gap=s.d(8), padding=[0, side], w='fill', clipsContent=True, overflowDirection='HORIZONTAL'), col('Results', *results, gap=s.d(24), padding=[s.d(8), side, 0, side], w='fill')]
        return s.site('First', col('Page', *top, gap=s.d(gap), padding=[s.d(20), 0, s.d(40), 0], w='fill'), search=False)
    top = col('Search', field, head, row('Chosen', *chips, gap=s.d(8)), gap=s.d(gap), w='fill')
    # The field of the page is the search; a second one in the bar would ask twice.
    return s.site('First', col('Page', top, *results, gap=s.d(32), padding=[s.d(s.pick(0, 32, 40)), side, s.d(s.pick(0, 64, 80)), side], w='fill'), search=False)


def _load_more(s, count):
    t = s.t['search']
    return col('More', s.text(t['shown'].format(count), 'body/md', 'text/secondary'), s.kit.button(t['more'], 'Secondary', **({'w': 'fill'} if s.phone else {})), gap=s.d(12), align='center', w='fill', padding=[s.d(8), 0, 0, 0])


def search_grid(s):
    items = [_product(s, s.t['products'][at], 'Small' if s.phone else 'Medium', save=True) for at in (0, 5, 4, 6, 1, 2, 3, 7)]
    grid = col('Pieces', _tiles(s, items, s.pick(2, 2, 4), s.pick(12, 20, 20), s.pick(24, 32, 40)), _load_more(s, 8), gap=s.d(32), w='fill')
    return _search_page(s, row('Results', _filter_side(s), grid, gap=s.d(48), align='start', w='fill') if s.desktop else grid)


def search_list(s):
    """Rows with a line of facts, for people who compare rather than browse."""
    t = s.t['search']
    rows = []
    save = s.kit.use('icon-button', {'Icon': 'icon/heart'}, name_as=s.t['detail']['save'], Size='Large' if s.phone else 'Medium')
    for at in (0, 5, 4, 1, 6, 2):
        item = s.t['products'][at]
        price = s.text(item['price'], 'body/md-strong')
        words = col('Words', s.text(item['name'], 'body/md-strong' if s.phone else 'heading/sm', w='fill'), s.text(item['note'] if s.phone else s.facts(item['maker'], item['note']), 'body/md' if not s.phone else 'body/sm', 'text/secondary', w='fill'), s.text(t['found'], 'body/sm', 'text/secondary', w='fill') if at in (0, 5) and not s.phone else None, price if s.phone else None, gap=s.d(4), w='fill')
        rows.append(row(item['name'], s.picture(item, s.pick(96, 140, 180), s.pick(96, 120, 136), radius=s.d('radius/4')), words, *([] if s.phone else [price]), dict(save), gap=s.d(s.pick(12, 24, 32)), padding=[s.d(16), 0], w='fill', stroke=s.edge('bottom')))
    return _search_page(s, col('Results', col('Pieces', *rows, gap=0, w='fill', stroke=s.edge('top')), _load_more(s, 6), gap=s.d(24), w='fill'))


# Checkout ---------------------------------------------------------------------------------------------

def _order_summary(s, title=True):
    t = s.t['checkout']
    items = [row(item['name'], s.picture(item, 64, 64, radius=s.d('radius/4')), col('Words', s.text(item['name'], 'body/md-strong', w='fill'), s.text(s.facts(item['note'], t['quantity']), 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), s.text(item['price'], 'body/md'), gap=s.d(12), w='fill') for item in (s.t['products'][0], s.t['products'][3])]
    lines = [row(name, s.text(name, 'body/md', 'text/secondary', w='fill'), s.text(value, 'body/md'), gap=s.d(12), w='fill') for name, value in t['lines']]
    total = row('Total', s.text(t['total'][0], 'heading/sm', w='fill'), s.text(t['total'][1], 'heading/md'), gap=s.d(12), w='fill')
    return col('Summary', s.text(t['summary'], 'heading/sm', w='fill') if title else None, *items, s.line(fill=s.c('border/default')), col('Lines', *lines, gap=s.d(8), w='fill'), s.line(fill=s.c('border/default')), total, gap=s.d(20), w='fill')


def _delivery(s, title='heading/sm', wrong=False):
    """Address and way of delivery. ``wrong`` shows how a postcode that cannot be right is said."""
    t = s.t['checkout']
    f = t['fields']

    def pair(*parts):
        return col('Pair', *parts, gap=s.d(20), w='fill') if s.phone else row('Pair', *parts, gap=s.d(16), align='start', w='fill')
    code, find = (s.field(f[3][0], f[3][1][:-1], state='Error', helper=t['error']) if wrong else s.field(*f[3])), s.kit.button(t['find'], 'Secondary')
    if s.phone and natural(find, s.kit) > s.width - 40 - 168:
        code = col('Postcode', code, find, gap=s.d(8), w='fill')
    else:
        # As wide as a postcode; the message below it needs the whole line. The button stands on the line of the box, not of the label.
        code = row('Postcode', code if wrong else {**code, 'w': 160}, col('Find', find, gap=0, padding=[s.kit.line('label/md') + 6, 0, 0, 0]), gap=s.d(8), align='start', w='fill')
    form = col('Address', s.text(t['contact'], title, w='fill'), s.field(*f[0]), pair(s.field(*f[1]), s.field(*f[2])), code, s.field(*f[4]), s.field(*f[5]), gap=s.d(20), w='fill')
    ship = [s.kit.use('option', {'Title': name, 'Note': note, 'Price': price}, name_as=name, w='fill', Selected='Off' if at else 'On') for at, (name, note, price) in enumerate(t['options'])]
    return [form, col('Delivery', s.text(t['ship'], 'heading/sm', w='fill'), *ship, gap=s.d(12), w='fill')]


def _steps(s, room=None):
    names = s.t['checkout']['steps']
    if len(names) > 4:
        raise ValueError('checkout.steps takes at most 4 steps')
    # 24 for the number, 8 before the label, 40 for the line to the next one.
    whole = sum(s.kit.wide(name, 'body/md-strong') + 32 for name in names) + 40 * (len(names) - 1)
    return s.kit.use('steps', {**{f'Step {at + 1}': name for at, name in enumerate(names)}, 'Show step 3': len(names) > 2, 'Show step 4': len(names) > 3, 'Show other labels': whole <= (room or s.width - 2 * s.side)}, name_as='Steps', Current='First')


def _pay(s):
    t = s.t['checkout']
    if s.phone:
        # The sum and the way on stay in reach of the thumb.
        total = row('Total', s.text(t['total'][0], 'body/md', 'text/secondary', w='fill'), s.text(t['total'][1], 'heading/md'), gap=s.d(12), w='fill')
        return s.bottom(total, s.kit.button(t['pay'], w='fill'))
    return col('Pay', s.kit.button(t['pay'], size='Large', w='fill'), s.text(t['safe'], 'body/sm', 'text/secondary', w='fill'), gap=s.d(12), w='fill')


def _shop_bar(s):
    """Only the brand and the way back: nothing else may distract from paying."""
    back = s.kit.use('icon-button', {'Icon': 'icon/chevron-left'}, name_as=s.t['checkout']['back'], Size='Large') if s.phone else s.kit.button(s.t['checkout']['back'], 'Tertiary', icon='chevron-left')
    whole = s.kit.wide(s.t['brand'], 'brand/md') + 28
    name = s.brand(s.width - 2 * s.side - 88, lines=1) if s.phone or whole > 280 else row('Brand', s.kit.use('wordmark', name_as='Word mark'), gap=0, w='fill')
    return row('Shop bar', *((back, name) if s.phone else (name, back)), s.kit.icon('lock', 20, 'Muted') if s.phone else None, gap=s.d(4), padding=[s.d(8), s.d(s.side), s.d(8), s.d(8 if s.phone else s.side)], w='fill', minHeight=64, fill=s.c('bg/surface'), stroke=s.edge('bottom'))


def checkout_split(s):
    if not s.desktop:
        side = s.d(s.side)
        form, order = col('Form', _steps(s), *_delivery(s, 'heading/lg'), None if s.phone else _pay(s), gap=s.d(32), padding=[s.d(24), side, s.d(40), side], w='fill'), col('Order', _order_summary(s), gap=0, padding=[s.d(32), side, s.d(40), side], w='fill', fill=s.c('bg/sunken'))
        return s.root(_shop_bar(s), *((form, order, _pay(s)) if s.phone else (order, form)), fill='bg/surface')
    aside = max(480, round(s.width * .41 / 8) * 8)
    inset = max(64, s.width - aside - 752)
    left = col('Form', row('Head', s.brand(400), s.kit.button(s.t['checkout']['back'], 'Tertiary', icon='chevron-left'), gap=s.d(16), w='fill'), _steps(s, s.width - aside - 80 - inset), *_delivery(s, 'heading/lg'), _pay(s), gap=s.d(32), padding=[s.d(32), s.d(80), s.d(64), inset], w='fill')
    right = col('Order', _order_summary(s), gap=0, padding=[s.d(96), max(64, aside - 496), s.d(64), s.d(64)], w=aside, h='fill', fill=s.c('bg/sunken'))
    return s.root(left, right, layout='row', align='start', fill='bg/surface')


def checkout_steps(s):
    """One step at a time in a narrow column; the order is folded into a single line on top."""
    t = s.t['checkout']
    items = s.t['products'][0], s.t['products'][3]
    folded = row('Your order', s.picture(items[0], 48, 48, radius=s.d('radius/4')), col('Words', s.text(t['summary'], 'body/md-strong', w='fill'), s.text(s.facts(*(item['name'] for item in items)), 'body/sm', 'text/secondary', w='fill', maxLines=1), gap=s.d(2), w='fill'), s.text(t['total'][1], 'heading/sm'), s.kit.icon('chevron-down', 20), gap=s.d(12), padding=[s.d(12), 0], w='fill', stroke=s.edge('bottom', 'border/default'))
    column = col('Checkout', s.text(t['title'], 'heading/xl', w='fill'), _steps(s, s.width - 40 if s.phone else 560), folded, *_delivery(s, wrong=True), None if s.phone else _pay(s), gap=s.d(s.pick(24, 32, 32)), w='fill' if s.phone else 560)
    side = s.d(s.pick(20, 0, 0))
    return s.root(_shop_bar(s), row('Page', column, gap=0, justify='center', align='start', padding=[s.d(s.pick(24, 40, 48)), side, s.d(s.pick(32, 64, 64)), side], w='fill'), _pay(s) if s.phone else None, fill='bg/surface')


# Sign-in and onboarding -------------------------------------------------------------------------------

def _signin_form(s, width):
    t = s.t['signin']
    fields = [s.field(*t['email']), s.field(*t['password'], more={'Show reveal': True})]
    keep = s.kit.use('checkbox', {'Label': t['keep'], 'Show description': False}, name_as=t['keep'], w='fill', Checked='On')
    forgot = s.link(t['forgot'])
    return col('Sign in', s.brand(400), col('Words', s.text(t['title'], 'heading/xl', w='fill'), s.text(t['lead'], 'body/lg', 'text/secondary', w='fill'), gap=s.d(8), padding=[s.d(s.pick(8, 24, 32)), 0, 0, 0], w='fill'), col('Fields', *fields, keep, gap=s.d(20), w='fill'),
               col('Actions', s.kit.button(t['go'], size='Large', w='fill'), s.kit.button(t['other'], 'Secondary', 'Large', w='fill'), gap=s.d(12), w='fill'), col('Help', forgot, s.link(t['new']), gap=s.d(4), w='fill'), gap=s.d(28), w=width)


def _backdrop(s, item, width, size):
    """A picture as high as the page. The piece ends just below the table edge at 70 percent."""
    if 'image' in item:
        return s.picture(item, width, 'fill')
    if 'scene' in item or s.scenic:
        ground, drawing = art.draw(item.get('scene') or s.scenic, round(s.height * .62), s.kit.theme['brand'])
        return row('Picture', {'type': 'SVG', 'name': 'Scene', 'svg': drawing}, gap=0, justify='center', align='end', w=width, h='fill', fill=ground, clipsContent=True)
    return row('Picture', s.stand(item['shape'], item['glaze'], size), gap=0, align='end', justify='center', padding=[0, 0, round(s.height * .16), 0], w=width, h='fill', fill=art.scene(s.kit, item['glaze']), clipsContent=True)


def signin_split(s):
    item = s.t['products'][1]
    lead = {**item, 'glaze': 'brand'} if 'glaze' in item else item
    if s.phone:
        return s.root(s.status_bar(), s.picture(lead, 'fill', 168, share=.84), col('Page', _signin_form(s, 'fill'), gap=0, padding=[s.d(24), s.d(20), s.d(32), s.d(20)], w='fill'), fill='bg/surface')
    left = row('Form side', _signin_form(s, s.pick(0, 320, 400)), gap=0, justify='center', align='center', w=s.pick(0, 400, 640), h='fill', padding=[s.d(40), 0])
    return s.root(left, _backdrop(s, lead, 'fill', s.pick(0, 340, 560)), layout='row', align='start', fill='bg/surface', fixed=True)


def signin_quiet(s):
    """Type first: the form hangs from the upper left, a few pieces of work close the page."""
    side, band = s.pick(20, 64, 160), s.pick(32, 48, 56)
    form = _signin_form(s, s.pick('fill', 420, 420))
    table = lambda: frame('Table', w='fill', h=band, fill=s.c('fill/neutral'))
    if s.scenic:
        page = col('Page', form, gap=0, padding=[s.d(s.pick(16, 64, 64)), s.d(side), s.d(32), s.d(side)], w='fill')
        if s.desktop:
            view = s.picture({'name': 'Picture', 'scene': s.scenic}, 480, 600, radius=s.d('radius/card'))
            page = row('Page', row('Form side', form, gap=0, w='fill'), view, gap=s.d(80), padding=[0, s.d(side), 0, s.d(side)], w='fill', h='fill')
        return s.root(s.status_bar() if s.phone else None, page, fill='bg/surface', fixed=not s.phone)
    if not s.desktop:
        pieces = [('bowl', 'slate', 56), ('cup', 'celadon', 48), ('bottle', 'brand', 84)] if s.phone else [('bowl', 'slate', 100), ('cup', 'celadon', 84), ('jar', 'brand', 168), ('bottle', 'ash', 150)]
        page = col('Page', form, gap=0, padding=[s.d(s.pick(8, 64, 0)), s.d(side), 0, s.d(side)], w='fill')
        shelf = _shelf(s, pieces, band, side)
        shelf['children'][-1] = table()
        top = col('Top', s.status_bar() if s.phone else None, page, gap=0, w='fill')
        # On a small phone the form is longer than the screen, so the page may grow.
        return s.root(top, shelf, gap=s.d(24), justify='between', fill='bg/surface')
    # The pieces fill the half that the form leaves free and stand on the same line that closes the page.
    room = s.width - side - 420 - 80 - 96
    stand = [s.stand(shape, glaze, round(size * min(1.2, room / 910))) for shape, glaze, size in (('bottle', 'ash', 340), ('bowl', 'slate', 170), ('jar', 'brand', 400))]
    page = row('Page', col('Form', form, gap=0, padding=[s.d(64), 0, 0, 0], h='fill'), row('Pieces', *stand, gap=0, align='end', justify='center', w='fill', h='fill'), gap=s.d(80), padding=[0, 96, 0, side], w='fill', h='fill')
    return s.root(page, table(), gap=-round(band * .55), itemReverseZIndex=True, fill='bg/surface', fixed=True)


def onboarding_choices(s):
    t = s.t['onboarding']
    tiles = [s.kit.use('choice-tile', {'Picture': s.slot(s.t['products'][at], 72 if s.phone else 152, .8 if s.phone else .72), 'Title': name, 'Note': note}, name_as=name, w='fill', Layout='Row' if s.phone else 'Card', Selected='On' if place in (0, 1) else 'Off') for place, (name, note, at) in enumerate(t['choices'])]
    rest = [frame('Rest', w='fill', h=1) for _ in range(-len(tiles) % 3)]
    grid = col('Choices', *tiles, gap=s.d(8), w='fill') if s.phone else _tiles(s, [*tiles, *rest], 3, 16, 16, 'Choices')
    bar = row('Progress', *(frame(f'Step {at + 1}', w='fill', h=4, radius=s.d('radius/full'), fill=s.c('accent/mark' if at < 2 else 'fill/neutral-hover')) for at in range(4)), gap=s.d(4), w='fill')
    # The bar and its words are one thing; said again above the question they would count twice.
    bar = row('Step', bar, s.text(t['step'], 'body/sm', 'text/secondary'), gap=s.d(16), w='fill')
    head = col('Head', row('Bar', s.brand(200, lines=1), s.link(t['skip']), gap=s.d(8), w='fill'), bar, gap=s.d(16), w='fill')
    words = col('Question', s.text(t['title'], 'heading/xl', w='fill'), s.text(t['lead'], 'body/lg', 'text/secondary', w='fill'), gap=s.d(8), w='fill')
    count = s.text(t['chosen'], 'body/md', 'text/secondary')
    back, on = s.kit.button(t['back'], 'Secondary', 'Large'), s.kit.button(t['next'], size='Large', **({'w': 'fill'} if s.phone else {}))
    if s.phone:
        page = col('Onboarding', head, words, grid, gap=s.d(24), padding=[s.d(8), s.d(20), s.d(24), s.d(20)], w='fill')
        return s.root(s.status_bar(), page, s.bottom({**count, 'w': 'fill'}, row('Actions', back, on, gap=s.d(8), w='fill')), fill='bg/surface')
    actions = row('Actions', back, row('Forward', count, on, gap=s.d(16)), gap=s.d(8), justify='between', w='fill')
    column = col('Onboarding', head, words, grid, actions, gap=s.d(32), w=s.pick(0, 688, 880))
    return s.root(row('Page', column, gap=0, justify='center', align='start', padding=[s.d(s.pick(0, 32, 40)), 0, s.d(40), 0], w='fill'), fill='bg/surface')


def onboarding_checklist(s):
    """What is left to do, with one step open; done steps shrink to a line."""
    t = s.t['onboarding']
    rows = []
    for at, (name, note, done) in enumerate(t['tasks']):
        now = at == 1
        look = {'fill': s.c('check/fill')} if done else {'stroke': {'color': s.c('check/edge' if now else 'border/control'), 'width': 2 if now else 1, 'align': 'inside'}}
        mark = row('Mark', s.kit.icon('check', 16, 'On check') if done else None, gap=0, justify='center', size=[24, 24], radius=s.d('radius/full'), **look)
        words = col('Words', col('Text', s.text(name, 'heading/sm', 'text/secondary' if done else 'text/primary', w='fill'), None if done else s.text(note, 'body/md', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), s.kit.button(t['start']) if now else None, gap=s.d(16), w='fill')
        rows.append(row(name, mark, words, gap=s.d(16), align='start', padding=[s.d(20), 0], w='fill', stroke=s.edge('bottom', 'border/default')))
    listing = col('Tasks', col('Head', s.text(t['welcome'], 'heading/xl', w='fill'), s.text(s.facts(t['progress']), 'body/lg', 'text/secondary', w='fill'), gap=s.d(8), w='fill'), col('List', *rows, gap=0, w='fill', stroke=s.edge('top', 'border/default')), s.text(t['welcome.lead'], 'body/md', 'text/secondary', w='fill'), gap=s.d(24), w='fill')
    item = s.t['products'][3]
    lead = {**item, 'glaze': 'brand'} if 'glaze' in item else item
    if s.phone:
        return s.root(s.status_bar(), s.picture(lead, 'fill', 200, share=.74), col('Page', listing, gap=0, padding=[s.d(24), s.d(20), s.d(40), s.d(20)], w='fill'), fill='bg/surface')
    # The list stands in the middle of its half, so that the page has no empty foot.
    left = col('Page', s.brand(400), row('Middle', {**listing, 'maxWidth': 640}, gap=0, w='fill', h='fill'), gap=0, padding=[s.d(40), s.d(s.pick(0, 40, 96))], w='fill', h='fill')
    wide = max(560, round(s.width * .42)) if s.desktop else 280
    return s.root(left, _backdrop(s, lead, wide, min(520, round(wide * .76))), layout='row', align='start', fill='bg/surface', fixed=True)


# Pricing ----------------------------------------------------------------------------------------------

def _questions(s):
    t = s.t['pricing']
    items = [col(name, s.text(name, 'heading/sm', w='fill'), s.text(text, 'body/md', 'text/secondary', w='fill'), gap=s.d(8), w='fill') for name, text in t['questions']]
    body = col('Questions', *items, gap=s.d(24), w='fill') if s.phone else row('Questions', *items, gap=s.d(s.pick(0, 24, 48)), align='start', w='fill')
    return _section(s, 'Before you decide', s.text(t['faq'], 'heading/lg', w='fill'), body, fill=s.c('bg/sunken'), padding=[s.d(s.pick(40, 48, 72)), s.d(s.side)])


def _pricing_head(s):
    t = s.t['pricing']
    words = col('Words', s.text(t['title'], s.pick('heading/xl', 'display/md', 'display/lg'), w='fill', maxWidth=960), s.text(t['lead'], 'body/lg', 'text/secondary', w='fill', maxWidth=640), gap=s.d(16), w='fill')
    return col('Head', words, s.segments(t['period']), gap=s.d(24), w='fill')


def _cost(s, price, unit, room=None, style='heading/lg'):
    """Price and unit on one line, or one above the other when a plan of the page needs it. Korean and Japanese say the unit first."""
    before = s.kit.locale in ('ko', 'ja')
    stacked = room and any(s.kit.wide(plan[1], style) + 8 + s.kit.wide(plan[2], 'body/md') > room for plan in s.t['pricing']['plans'])
    parts = [s.text(price, style), s.text(unit, 'body/md', 'text/secondary')]
    return (col if stacked else row)('Price', *(reversed(parts) if before else parts), gap=s.d(0 if stacked else 8), **({} if stacked else {'align': 'baseline'}))


def _best(s, **look):
    """The plan most people take, said above its name."""
    return s.kit.use('badge', {'Label': s.t['pricing']['best']}, name_as='Recommended', Tone='Accent', **look)


def pricing_compare(s):
    """One table instead of three boxes: the eye runs along a row to see what changes between plans."""
    t = s.t['pricing']
    side = s.d(s.side)
    if s.phone:
        plans = []
        for at, (name, price, unit, text, go) in enumerate(t['plans']):
            facts = [row(line[0], s.text(line[0], 'body/md', 'text/secondary', w='fill'), s.text(line[at + 1], 'body/md'), gap=s.d(12), w='fill') for line in t['rows'] if line[at + 1] != '—']
            plans.append(col(name, col('Name', _best(s) if at == 1 else None, s.text(name, 'heading/md', w='fill'), gap=s.d(8), w='fill'), _cost(s, price, unit), s.text(text, 'body/md', 'text/secondary', w='fill'),
                             col('Facts', *facts, gap=s.d(8), w='fill'), s.kit.button(go, 'Primary' if at == 1 else 'Secondary', 'Large', w='fill'), gap=s.d(16), padding=[s.d(24), 0], w='fill', stroke=s.edge('top', 'accent/mark' if at == 1 else 'border/default', 2 if at == 1 else 1)))
        return s.site('None', col('Plans', _pricing_head(s), col('Offers', *plans, gap=0, w='fill'), gap=s.d(24), padding=[s.d(32), side, s.d(16), side], w='fill'), _questions(s))
    first = s.pick(0, 136, 264)
    if s.desktop and max(s.kit.wide(plan[4], 'label/md') for plan in t['plans']) + 32 > (s.width - 2 * s.side - first) / 3 - 48:
        first = 176

    r = s.d('radius/card')

    def column(at, corners=None):
        return {'fill': s.c('accent/subtle'), **({'radius': corners} if corners else {})} if at == 1 else {}
    pad = s.d(s.pick(0, 12, 24))
    heads = [frame('Names', w=first, h=1)]
    for at, (name, price, unit, text, go) in enumerate(t['plans']):
        mark = _best(s, Emphasis='Solid') if at == 1 else frame('Level', w=1, h=24)
        top = col('Offer', mark, s.text(name, 'heading/md', w='fill'), _cost(s, price, unit, (s.width - 2 * s.side - first) / 3 - 2 * s.pick(0, 12, 24)), s.text(text, 'body/md', 'text/secondary', w='fill'), gap=s.d(12), padding=[0, 0, s.d(20), 0], w='fill')
        heads.append(col(name, top, s.kit.button(go, 'Primary' if at == 1 else 'Secondary', 'Medium' if s.desktop else 'Small', w='fill'), gap=0, justify='between', padding=[s.d(24), pad], w='fill', h='fill', **column(at, [r, r, 0, 0])))
    rows = [row('Plans', *heads, gap=0, align='start', w='fill')]
    for line, (name, *values) in enumerate(t['rows']):
        end = [0, 0, r, r] if line == len(t['rows']) - 1 else None
        cells = [row('Value', s.text(value, 'body/md', 'text/secondary' if value == '—' else 'text/primary', w='fill'), gap=0, padding=[0, pad], w='fill', h=56, stroke=s.edge('top', 'accent/border' if at == 1 else 'border/default'), **column(at, end)) for at, value in enumerate(values)]
        rows.append(row(name, row('Name', s.text(name, 'body/md', 'text/secondary', w='fill'), gap=0, w=first, h=56, stroke=s.edge('top', 'border/default')), *cells, gap=0, w='fill'))
    return s.site('None', col('Plans', _pricing_head(s), col('Comparison', *rows, gap=0, w='fill', stroke=s.edge('bottom', 'border/default')), gap=s.d(40), padding=[s.d(s.pick(0, 48, 72)), side, s.d(s.pick(0, 56, 96)), side], w='fill'), _questions(s))


def pricing_ledger(s):
    """Plans as lines in a ledger, for three offers that differ in size, not in kind."""
    t = s.t['pricing']
    side = s.d(s.side)
    rows = []
    for at, (name, price, unit, text, go) in enumerate(t['plans']):
        facts = [(row if s.phone else col)(line[0], s.text(line[0], 'body/md', 'text/secondary', w='fill'), s.text(line[at + 1], 'body/md-strong', **({} if s.phone else {'w': 'fill'})), gap=s.d(12 if s.phone else 0), w='fill') for line in t['rows'][:3]]
        # The plate has one size, the piece on it grows with the plan.
        glaze = ('celadon', 'brand', 'porcelain')[at]
        plate = s.pick('fill', 128, 176)
        look = {'radius': s.d('radius/card')}
        pot = s.picture({'name': 'Picture', 'scene': s.scenic}, plate, s.pick(140, 128, 176), **look) if s.scenic else s.picture({'name': name, 'shape': ('cup', 'bowl', 'jar')[at], 'glaze': glaze}, plate, s.pick(140, 128, 176), share=(.62, .8, .86)[at], **look)
        words = col('Words', _best(s) if at == 1 else None, col('Plan', s.text(name, 'heading/md', w='fill'), s.text(text, 'body/md', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), (col if s.phone else row)('Facts', *facts, gap=s.d(8 if s.phone else 16), align='start', padding=[s.d(8), 0, 0, 0], w='fill'), gap=s.d(8), w='fill')
        cost = col('Cost', _cost(s, price, unit, s.pick(s.width - 40, 216, 264)), s.kit.button(go, 'Primary' if at == 1 else 'Secondary', 'Large' if not s.tablet else 'Medium', w='fill'), gap=s.d(16), w=s.pick('fill', 216, 264))
        rows.append((col if s.phone else row)(name, pot, words, cost, gap=s.d(s.pick(16, 24, 48)), padding=[s.d(s.pick(24, 24, 32)), 0], w='fill', stroke=s.edge('top', 'border/default')))
    return s.site('None', col('Plans', _pricing_head(s), col('Ledger', *rows, gap=0, w='fill', stroke=s.edge('bottom', 'border/default')), gap=s.d(s.pick(24, 40, 48)), padding=[s.d(s.pick(32, 48, 72)), side, s.d(s.pick(40, 56, 96)), side], w='fill'), _questions(s))


# App: feed and profile --------------------------------------------------------------------------------

def _app(s, title, *main, selected='First', bar=None):
    """Phone app shell; on wider screens the same column sits in the middle under the website bar. ``bar`` replaces the root bar and the tabs of the app."""
    main = s._plain(s.arrange(main))
    if s.phone:
        top = s.kit.use('top-bar', bar or {'Title': title, 'Action icon': 'icon/search'}, w='fill', Level='Detail with action' if bar else 'Root')
        return s.root(s.status_bar(), top, col('Content', *main, gap=0, w='fill', **s.tall(False, 100 if bar else 184)), None if bar else s.kit.use('tab-bar', w='fill', Selected=selected), fill='bg/surface')
    column = col('Column', None if bar else s.text(title, 'heading/xl', w='fill'), *main, gap=s.d(24), w=s.pick(0, s.width - 128, 960))
    return s.site('None', row('Page', column, gap=0, justify='center', align='start', padding=[s.d(40), 0, s.d(64), 0], w='fill'))


def _app_tabs(s, chosen=0):
    names = s.t['feed']['tabs']
    tabs = s.tabs(names, chosen, s.width - 40 if s.phone else 640)
    return tabs if tabs['type'] == 'FRAME' or not s.phone else col('Tabs area', tabs, gap=0, padding=[0, s.d(20)], w='fill')


def feed_journal(s):
    t = s.t['feed']
    posts = []
    side = s.d(20 if s.phone else 0)
    for at, (who, initials, when, text, likes, notes, place) in enumerate(t['posts']):
        item = s.t['products'][place]

        def action(icon, count):
            return row(icon, s.kit.icon(icon, 24), s.text(str(count), 'body/md', 'text/secondary'), gap=s.d(6), h=44)
        # Icons end on the margin; the 44 px around them reach over it.
        more = row('More', s.kit.icon('more', 24), gap=0, justify='end', size=[44, 44])
        head = row('Head', s.avatar(initials, 'Large'), col('Person', s.text(who, 'body/md-strong', w='fill'), s.text(when, 'body/sm', 'text/secondary', w='fill'), gap=0, w='fill'), more, gap=s.d(12), padding=[0, side], w='fill')
        actions = row('Actions', row('Answers', action('heart', likes), action('message', notes), gap=s.d(20)), row('Save', s.kit.icon('bookmark', 24), gap=0, justify='end', size=[44, 44]), gap=s.d(20), justify='between', padding=[0, side], w='fill')
        posts.append(col(who, head, s.picture(item, 'fill', s.pick(300, 440, 520), share=.74, **({} if s.phone else {'radius': s.d('radius/card')})), actions, col('Text', s.text(text, 'body/md', w='fill', maxWidth=640), gap=0, padding=[0, side], w='fill'), gap=s.d(8), padding=[s.d(16), 0, s.d(20), 0], w='fill', **({'stroke': s.edge('top')} if at else {})))
    return _app(s, t['title'], _app_tabs(s), *posts)


def feed_mosaic(s):
    """Pictures first: columns of different heights, like shelves of different depth."""
    t = s.t['feed']
    columns = s.pick(2, 3, 4)
    order, heights = (0, 2, 4, 1, 3, 5, 6, 7, 2), (s.pick(200, 220, 260), s.pick(148, 170, 190), s.pick(232, 250, 300), s.pick(172, 190, 220))
    lanes = [[] for _ in range(columns)]
    for at, place in enumerate(order[:len(order) // columns * columns] if columns == 3 else order[:8]):
        item = s.t['products'][place]
        words = row('Words', col('Name', s.text(item['name'], 'body/md-strong', w='fill'), s.text(item['price'], 'body/md', 'text/secondary', w='fill'), gap=0, w='fill'), row('Save', s.kit.icon('heart', 20), gap=0, justify='end', size=[28, 24]), gap=s.d(4), align='start', w='fill')
        lanes[at % columns].append(col(item['name'], s.picture(item, 'fill' if not s.phone else (s.width - 52) // 2, heights[(at + at // columns) % 4], share=.7, radius=s.d('radius/card')), words, gap=s.d(8), w='fill'))
    grid = row('Mosaic', *(col(f'Lane {at + 1}', *lane, gap=s.d(20), w='fill') for at, lane in enumerate(lanes)), gap=s.d(s.pick(12, 16, 20)), align='start', w='fill')
    body = col('Fresh pieces', col('Head', s.text(t['title2'], 'heading/md', w='fill'), s.text(t['lead2'], 'body/md', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), grid, gap=s.d(16), padding=[s.d(20), s.d(20)] if s.phone else 0, w='fill')
    return _app(s, t['title'], _app_tabs(s, 1), body)


def profile_maker(s):
    """The page of somebody else: the way back and share on top, follow next to the face."""
    t = s.t['profile']
    side = s.d(20 if s.phone else 0)
    cover = s.picture(s.t['products'][0], 'fill', s.pick(184, 260, 320), share=.72, **({} if s.phone else {'radius': s.d('radius/card')}))
    face = row('Face', s.avatar(t['initials'], 'Extra large'), gap=0, padding=s.d(4), radius=s.d('radius/full'), fill=s.c('bg/surface'))
    actions = row('Actions', s.kit.button(t['follow']), s.kit.use('icon-button', {'Icon': 'icon/mail'}, name_as=t['message'], Emphasis='Secondary') if s.phone else s.kit.button(t['message'], 'Secondary'), gap=s.d(8))
    stats = row('Numbers', *(row(name, s.text(number, 'body/md-strong'), s.text(name, 'body/md', 'text/secondary'), gap=s.d(4), align='baseline') for number, name in t['stats']), gap=s.d(s.pick(12, 24, 24)))
    words = col('Person', row('Face and actions', face, actions, gap=s.d(16), align='end', justify='between', w='fill'), col('Words', s.text(t['name'], 'heading/lg', w='fill'), s.text(t['bio'], 'body/md', w='fill', maxWidth=560), gap=s.d(4), w='fill'), stats, gap=s.d(16), w='fill', padding=[0, side])
    # The face lies over the edge of the picture; the buttons, 44 high at most, stay below it.
    top = col('Header', cover, words, gap=-28, w='fill')
    pieces = _tiles(s, [_product(s, s.t['products'][at], 'Small' if s.phone else 'Medium', s.t['products'][at]['note']) for at in ((0, 4, 1, 5) if not s.tablet else (0, 4, 1))], s.pick(2, 3, 4), s.pick(12, 16, 24), 24)
    tabs = s.tabs(t['tabs'], room=s.width - 40 if s.phone else 640)
    if s.phone and tabs['type'] != 'FRAME':
        tabs = col('Tabs area', tabs, gap=0, padding=[0, side], w='fill')
    return _app(s, t['name'], top, col('Made', *s._plain([tabs]), {**pieces, 'padding': [0, side]}, gap=s.d(20), padding=[s.d(24), 0], w='fill'), bar={'Title': t['name'], 'Action icon': 'icon/share'})


def profile_member(s):
    """A member's own page: the next class first, then the pieces that are on their way through the kilns."""
    t = s.t['profile']
    side = s.d(20 if s.phone else 0)
    user = t['user']
    name, teacher, day, time, *_ = s.t['classes'][0]
    wall, _ = art.wall(s.kit, 'brand')
    piece = s.picture({'name': 'Picture', 'scene': s.scenic}, 104, 104, radius=s.d('radius/control')) if s.scenic else s.stand('bowl', 'brand', 112)
    next_class = row('Next class', col('Words', s.text(t['next'], 'body/md', w='fill'), s.text(name, 'heading/md', w='fill'), s.text(s.facts(day, time), 'body/md', w='fill'), s.text(teacher, 'body/md', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), piece, gap=s.d(12), padding=[s.d(20), s.d(12), s.d(20), s.d(20)], w='fill', radius=s.d('radius/card'), fill=wall)
    # The state goes under the words when the longest one would squeeze them.
    under = s.phone and max(s.kit.wide(s.t['status'][piece[2]][0], 'label/sm') for piece in t['pieces']) > s.width - 40 - 256
    shelf = col('Shelf', s.text(t['shelf'], 'heading/sm', w='fill'), col('Pieces', *(row(piece, s.picture(s.t['products'][at], 56, 56, radius=s.d('radius/4')), col('Words', s.text(piece, 'body/md-strong', w='fill'), s.text(note, 'body/sm', 'text/secondary', w='fill'), s.badge(status) if under else None, gap=s.d(2), w='fill'), None if under else s.badge(status), gap=s.d(12), padding=[s.d(12), 0], w='fill', stroke=s.edge('bottom')) for (piece, note, status), at in zip(t['pieces'], itertools.cycle((0, 7, 1)))), gap=0, w='fill'), gap=s.d(4), w='fill')
    links = col('Links', *(s.kit.use('list-row', {'Title': label, 'Icon': f'icon/{icon}', 'Show description': False, 'Show meta': False}, name_as=label, w='fill') for label, icon in t['links']), gap=0, w='fill')
    who = row('Member', s.avatar(user[0], 'Extra large'), col('Words', s.text(user, 'heading/lg', w='fill'), s.text(t['member'], 'body/md', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), None if s.phone else s.kit.use('icon-button', {'Icon': 'icon/settings'}, name_as='Settings'), gap=s.d(16), w='fill')
    if s.phone:
        page = s.root(s.status_bar(), s.kit.use('top-bar', {'Title': s.t['tabbar'][4], 'Action icon': 'icon/settings'}, w='fill', Level='Root'), col('Content', col('Member page', who, next_class, shelf, gap=s.d(28), padding=[s.d(8), side, s.d(16), side], w='fill'), links, gap=0, w='fill', **s.tall(False, 184)), s.kit.use('tab-bar', w='fill', Selected='Fifth'), fill='bg/surface')
        return page
    lower = row('Shelf and links', shelf, {**links, 'w': 320}, gap=s.d(64), align='start', w='fill') if s.desktop else col('Shelf and links', shelf, links, gap=s.d(24), w='fill')
    return _app(s, user, col('Member page', who, next_class, lower, gap=s.d(32), w='fill'), bar={'Title': user})


pattern('detail', 'Product', 'product', {'gallery': detail_gallery, 'stage': detail_stage})
pattern('checkout', 'Checkout', 'product', {'split': checkout_split, 'steps': checkout_steps})
pattern('signin', 'Sign in', 'product', {'split': signin_split, 'quiet': signin_quiet})
pattern('onboarding', 'Onboarding', 'product', {'choices': onboarding_choices, 'checklist': onboarding_checklist})
pattern('search', 'Search results', 'product', {'grid': search_grid, 'list': search_list})
pattern('landing', 'Landing page', 'marketing', {'shelf': landing_shelf, 'timetable': landing_timetable})
pattern('article', 'Article', 'marketing', {'essay': article_essay, 'catalogue': article_catalogue}, serif=True)
pattern('pricing', 'Pricing', 'marketing', {'compare': pricing_compare, 'ledger': pricing_ledger})
pattern('feed', 'Studio feed', 'mobile', {'journal': feed_journal, 'mosaic': feed_mosaic}, width=390)
pattern('profile', 'Profile', 'mobile', {'maker': profile_maker, 'member': profile_member}, width=390)
