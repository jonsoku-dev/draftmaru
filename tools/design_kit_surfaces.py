"""Component families that show content, frame it or tell people what happened."""
from __future__ import annotations

from design_kit_core import col, family, frame, outline, row

TONES = ('Neutral', 'Accent', 'Success', 'Warning', 'Danger', 'Info')
GLYPH = {'Info': 'info', 'Success': 'check-circle', 'Warning': 'alert', 'Danger': 'x-circle'}


def line(kit, name='Divider', **props):
    """A one-pixel rule that fills its parent."""
    return {'type': 'RECTANGLE', 'name': name, 'w': 'fill', 'h': 1, 'fill': kit.c('border/subtle'), **props}


def link(layer, field, title):
    layer.setdefault('_link', {})[field] = title
    return layer


# Data display -----------------------------------------------------------------------------------------

@family('badge', 'Badge', cell=112, group='Data display')
def badge(kit):
    """A short status nobody can press. Subtle is the default, outline stands on a coloured row, solid is for the one status that needs attention."""
    def make(emphasis, tone):
        neutral, solid = tone == 'Neutral', emphasis == 'Solid'
        fill = 'bg/surface' if emphasis == 'Outline' else ('bg/inverse' if solid else 'fill/neutral') if neutral else f'{tone.lower()}/{"fill" if solid else "subtle"}'
        edge = {'stroke': {'color': kit.c('border/default' if neutral else f'{tone.lower()}/border'), 'width': 1, 'align': 'inside'}} if emphasis == 'Outline' else {}
        ink = ('text/inverse' if solid else 'text/primary') if neutral else f'{tone.lower()}/{"on-fill" if solid else "text"}'
        dot = {'type': 'ELLIPSE', 'name': 'Dot', 'size': [6, 6], 'fill': kit.c(ink), 'visible': False, '_link': {'visible': 'Show dot'}}
        return row('', dot, kit.text(kit.words['badge'], 'label/sm', ink, name='Label', link='Label'), gap=kit.d(6), padding=[kit.d(2), kit.d(8)], minHeight=20, radius=kit.d('radius/tag'), fill=kit.c(fill), **edge)
    kit.variants('badge', {'Emphasis': ('Subtle', 'Outline', 'Solid'), 'Tone': TONES}, [('Label', 'TEXT', kit.words['badge']), ('Show dot', 'BOOLEAN', False)], make, sample=lambda emphasis, tone: {'Show dot': emphasis != 'Solid'})


@family('avatar', 'Avatar', cell=88, group='Data display')
def avatar(kit):
    """A person or a studio. Initials stand in until there is a picture; the name is always written next to it."""
    pixels = {'Small': 24, 'Medium': 32, 'Large': 40, 'Extra large': 72}

    def make(type, size):
        side = pixels[size]
        style = {'Small': 'caption', 'Medium': 'label/sm', 'Large': 'label/md', 'Extra large': 'heading/md'}[size]
        inner = kit.text(kit.words['initials'], style, 'text/primary', name='Initials', link='Initials') if type == 'Initials' else kit.icon('user', round(side * .55), name='Person')
        return row('', inner, gap=0, justify='center', size=[side, side], radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover' if type == 'Initials' else 'fill/neutral'), clipsContent=True)
    kit.variants('avatar', {'Type': ('Initials', 'Icon'), 'Size': pixels}, [('Initials', 'TEXT', kit.words['initials'])], make)


@family('card', 'Card', cell=304, group='Data display')
def card(kit):
    """A picture, a title and one fact, pressed as a whole. Use a list when the items have no picture."""
    w = kit.words

    from design_kit_blocks import _example, _slot

    def make(state):
        if state == 'Loading':
            # Bars stand in the line boxes of the text they replace, so the card keeps its height.
            bar = lambda width, style: row('Text line', frame('Bar', w=width, h=12, radius=kit.d('radius/4'), fill=kit.c('fill/neutral')), gap=0, h=kit.line(style))
            body = [frame('Media', w='fill', h=180, fill=kit.c('fill/neutral')), col('Text', bar(168, 'heading/sm'), col('Lines', bar(232, 'body/md'), bar(200, 'body/md'), gap=0), bar(96, 'label/md'), gap=kit.d(8), padding=kit.d(16), w='fill')]
        else:
            off = state == 'Disabled'
            media = frame('Media', _slot(kit, w='fill', h='fill', **({'opacity': .5} if off else {})), layout='row', gap=0, w='fill', h=180, fill=kit.c('fill/neutral'))
            if state == 'Selected':
                media['children'].append(row('Chosen', kit.icon('check', 16, 'On check', name='Check'), gap=0, justify='center', size=[24, 24], radius=kit.d('radius/full'), fill=kit.c('check/fill'), layoutPositioning='ABSOLUTE', x=244, y=12, constraints={'horizontal': 'MAX', 'vertical': 'MIN'}))
            body = [link(media, 'visible', 'Show media'), col('Text', kit.text(w['card.title'], 'heading/sm', 'text/disabled' if off else 'text/primary', name='Title', link='Title', w='fill'),
                    kit.text(w['card.text'], 'body/md', 'text/disabled' if off else 'text/secondary', name='Description', link='Description', w='fill', maxLines=3, minHeight=2 * kit.line('body/md')),
                    kit.text(w['card.meta'], 'label/md', 'text/disabled' if off else 'text/primary', name='Meta', link='Meta', w='fill'), gap=kit.d(8), padding=kit.d(16), w='fill')]
        stroke = {'stroke': {'color': kit.c({'Hover': 'border/control', 'Pressed': 'border/control', 'Selected': 'selected/edge'}.get(state, 'border/subtle')), 'width': 2 if state == 'Selected' else 1, 'align': 'inside'}}
        return col('', *body, gap=0, w=280, radius=kit.d('radius/card'), fill=kit.c('fill/hover' if state == 'Pressed' else 'bg/surface'), clipsContent=True, **(kit.focus() if state == 'Focus' else stroke), **({'effectStyle': 'craft.e/md'} if state == 'Hover' else {}))
    kit.variants('card', {'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Selected', 'Disabled', 'Loading')},
                 [('Title', 'TEXT', w['card.title']), ('Description', 'TEXT', w['card.text']), ('Meta', 'TEXT', w['card.meta']), ('Show media', 'BOOLEAN', True), ('Picture', 'INSTANCE_SWAP', 'picture/blank')], make, columns=4,
                 sample=lambda state: {} if state == 'Loading' else {'Picture': _example(kit, 'jar', 'porcelain', 180)})


@family('list-row', 'List row', cell=360, group='Data display')
def list_row(kit):
    """One item of a list: what it is, one supporting line and one fact on the right. The end takes an arrow, a switch or a badge through its End property."""
    w = kit.words

    def make(state):
        off, chosen = state == 'Disabled', state == 'Selected'
        fill = {'Hover': 'fill/hover', 'Pressed': 'fill/neutral', 'Selected': 'selected/fill'}.get(state)
        # In its own size, so that whatever is swapped in arrives in its own size too.
        last = {'type': 'INSTANCE', 'name': 'End', 'component': 'icon/chevron-right', '_tone': 'Disabled' if off else 'Muted', '_link': {'mainComponent': 'End', 'visible': 'Show end'}}
        words = col('Text', kit.text(w['row.title'], 'body/md-strong', 'text/disabled' if off else 'text/primary', name='Title', link='Title', w='fill'),
                    link(kit.text(w['row.text'], 'body/sm', 'text/disabled' if off else 'text/secondary', name='Description', link='Description', w='fill'), 'visible', 'Show description'), gap=kit.d(2), w='fill')
        return row('', kit.icon('flame', 20, 'Disabled' if off else 'Selected' if chosen else 'Default', link='Icon', show='Show icon', name='Leading'), words,
                   link(kit.text(w['row.meta'], 'body/md', 'text/disabled' if off else 'text/secondary', name='Meta', link='Meta'), 'visible', 'Show meta'),
                   last, gap=kit.d(12), padding=[kit.d(12), kit.d(20 if kit.surface == 'mobile' else 16)], w=336, minHeight=64 if kit.surface == 'mobile' else 56,
                   **({'fill': kit.c(fill)} if fill else {}), **({**kit.focus(), 'radius': kit.d('radius/4')} if state == 'Focus' else {}))
    kit.need_icon('chevron-right')
    kit.need('switch')
    kit.variants('list-row', {'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Selected', 'Disabled')},
                 [('Title', 'TEXT', w['row.title']), ('Description', 'TEXT', w['row.text']), ('Show description', 'BOOLEAN', True), ('Meta', 'TEXT', w['row.meta']), ('Show meta', 'BOOLEAN', True),
                  ('Show icon', 'BOOLEAN', True), ('Icon', 'INSTANCE_SWAP', 'icon/flame'), ('End', 'INSTANCE_SWAP', 'icon/chevron-right'), ('Show end', 'BOOLEAN', True)], make, columns=3,
                 sample=lambda state: {'End': kit.path('switch', {'On': 'On', 'State': 'Default'}), 'Show meta': False} if state == 'Selected' else {})


@family('table-header', 'Table header cell', cell=184, group='Data display')
def table_header(kit):
    """Names a column. Number columns are right-aligned, header and values alike."""
    def make(align, sort, state):
        arrow = {'None': 'sort', 'Ascending': 'arrow-up', 'Descending': 'arrow-down'}[sort]
        off = state == 'Disabled'
        title = kit.text(kit.words['th'], 'label/sm', 'text/disabled' if off else 'text/primary' if sort != 'None' or state in ('Hover', 'Pressed') else 'text/secondary', name='Label', link='Label')
        mark = kit.icon(arrow, 16, 'Disabled' if off else 'Muted' if sort == 'None' else 'Default', name='Sort', **({'show': 'Show sort', 'visible': False} if sort == 'None' else {}))
        return row('', *((title, mark) if align == 'Left' else (mark, title)), gap=kit.d(4), justify='start' if align == 'Left' else 'end', padding=[0, kit.d(12)], size=[160, 40], **({'fill': kit.c({'Hover': 'fill/neutral', 'Pressed': 'fill/neutral-hover'}[state])} if state in ('Hover', 'Pressed') else {}),
                   stroke={'color': kit.c('border/default'), 'width': [0, 0, 1, 0], 'align': 'inside'} if state != 'Focus' else {'color': kit.c('border/focus'), 'width': 2, 'align': 'inside'})
    kit.variants('table-header', {'Align': ('Left', 'Right'), 'Sort': ('None', 'Ascending', 'Descending'), 'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Disabled')}, [('Label', 'TEXT', kit.words['th']), ('Show sort', 'BOOLEAN', False)], make)


def _row(kit):
    return 56 if kit.px('row') >= 48 else 40


def _cell_look(kit, state):
    """Fill and lines of a cell; a selected row is one block, so all its cells share this."""
    fill = {'Hover': 'fill/hover', 'Selected': 'selected/fill', 'Editing': 'bg/surface'}.get(state)
    edge = {'color': kit.c('border/focus'), 'width': 2, 'align': 'inside'} if state in ('Focus', 'Editing') else {'color': kit.c('border/default' if state == 'Header' else 'border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'}
    return {'stroke': edge, **({'fill': kit.c(fill)} if fill else {})}


@family('table-cell', 'Table cell', cell=184, group='Data display')
def table_cell(kit):
    """One value, or the status of the row. Only names may end in an ellipsis; dates and numbers get the width they need. The data surface has dense rows."""
    w, high = kit.words, _row(kit)

    def make(type, state):
        right = type == 'Number'
        if type == 'Status':
            chosen = state == 'Selected'
            layer = {'type': 'INSTANCE', 'name': 'Status', 'component': states[chosen], '_link': {'mainComponent': 'Status on colour' if chosen else 'Status'}}
            return row('', layer, gap=0, padding=[0, kit.d(12)], size=[160, high], **_cell_look(kit, state))
        body = [kit.text(w['td.number'] if right else w['td'], 'body/md-strong' if type == 'Title' else 'body/md', 'text/secondary' if type == 'Muted' else 'text/primary', name='Text', link='Number' if right else 'Text', w='fill', maxLines=1, textAlignHorizontal='RIGHT' if right else 'LEFT')]
        if type == 'Title':
            body.append(link(kit.text(w['td.sub'], 'body/sm', 'text/secondary', name='Detail', link='Detail', w='fill', maxLines=1), 'visible', 'Show detail'))
        if state == 'Editing':
            body[0] = {**{key: value for key, value in body[0].items() if key != 'maxLines'}, 'w': 'hug'}
            body[0] = row('Value', body[0], frame('Caret', size=[1, kit.line('body/md')], fill=kit.c('text/primary')), gap=kit.d(2), justify='end' if right else 'start', w='fill')
        return col('', *body, gap=0, justify='center', padding=[0, kit.d(12)], size=[160, high], **_cell_look(kit, state))
    kit.need('status')
    first = next(iter(kit.statuses)).capitalize()
    states = [kit.path('status', {'Type': kind, 'Status': first}) for kind in ('Plain', 'On colour')]
    kit.variants('table-cell', {'Type': ('Text', 'Title', 'Muted', 'Number', 'Status'), 'State': ('Default', 'Hover', 'Selected', 'Focus', 'Editing')}, [('Text', 'TEXT', w['td']), ('Number', 'TEXT', w['td.number']), ('Detail', 'TEXT', w['td.sub']), ('Show detail', 'BOOLEAN', True), ('Status', 'INSTANCE_SWAP', states[0]), ('Status on colour', 'INSTANCE_SWAP', states[1])], make,
                 only=lambda type, state: type != 'Status' or state != 'Editing', alias=lambda type, state: {'Text': 'Number'} if type == 'Number' else {'Status': 'Status on colour'} if state == 'Selected' else {})


@family('table-check', 'Table selection cell', cell=88, group='Data display')
def table_check(kit):
    """The box at the start of a row that chooses it; in the header it stands for all rows."""
    def make(checked, state):
        box = {**kit.use('checkbox', {'Show label': False}, name_as='Select', Checked=checked, w=20), 'isExposedInstance': True}
        return row('', box, gap=0, padding=[0, kit.d(12)], size=[44, 40 if state == 'Header' else _row(kit)], **_cell_look(kit, state))
    kit.variants('table-check', {'Checked': ('Off', 'On', 'Mixed'), 'State': ('Default', 'Hover', 'Selected', 'Header')}, [], make, only=lambda checked, state: checked != 'Mixed' or state == 'Header')


# Navigation -------------------------------------------------------------------------------------------

@family('nav-bar', 'Navigation bar', cell=1040, group='Navigation')
def nav_bar(kit):
    """The top of a website: who it is, up to four places and what people come back for."""
    names = kit.words['nav']
    spots = ('None', 'First', 'Second', 'Third', 'Fourth')

    def make(selected):
        links = []
        for at, name in enumerate(names):
            chosen = spots.index(selected) == at + 1
            item = row(f'Link {at + 1}', kit.text(name, 'label/md', 'text/primary' if chosen else 'text/secondary', name='Label', link=f'Link {at + 1}'), gap=0, h='fill', **({'stroke': {'color': kit.c('accent/mark'), 'width': [0, 0, 2, 0], 'align': 'inside'}} if chosen else {}))
            links.append(link(item, 'visible', f'Show link {at + 1}'))
        return row('', kit.use('wordmark', name_as='Word mark'), row('Links', *links, gap=kit.d(32), w='fill', h='fill'),
                   row('Actions', link(kit.use('icon-button', {'Icon': 'icon/search'}, name_as='Search', Emphasis='Tertiary'), 'visible', 'Show search'), kit.use('icon-button', {'Icon': f'icon/{kit.basket[0]}'}, name_as=kit.basket[1], Emphasis='Tertiary'), gap=0),
                   gap=kit.d(48), padding=[0, kit.edge(32, 'Large' if kit.size == 'Large' else 'Medium'), 0, kit.d(32)], size=[1016, 72], fill=kit.c('bg/surface'), stroke={'color': kit.c('border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'})
    kit.variants('nav-bar', {'Selected': spots}, [*(row for at, name in enumerate(names) for row in ((f'Link {at + 1}', 'TEXT', name), (f'Show link {at + 1}', 'BOOLEAN', True))), ('Show search', 'BOOLEAN', True)], make, columns=1)


@family('top-bar', 'Mobile top bar', cell=414, group='Navigation')
def top_bar(kit):
    """The top of a phone screen: a large title on root screens, a back button and a centred title one level down. The action keeps its place when it is hidden, so the title stays in the middle."""
    def action(name, icon, **props):
        return {**kit.use('icon-button', {'Icon': f'icon/{icon}'}, name_as=name, Emphasis='Tertiary', Size='Large' if kit.px('control/lg') <= 48 else 'Medium'), 'isExposedInstance': True, **props}

    side = kit.px('control/lg') if kit.px('control/lg') <= 48 else 44

    def make(level):
        root = level == 'Root'
        title = kit.text(kit.words['nav.item'], 'heading/lg' if root else 'heading/sm', name='Title', link='Title', w='fill', maxLines=1, textAlignHorizontal='LEFT' if root else 'CENTER')
        # Drawn here and not nested, so that a screen can choose the icon.
        extra = {**row('Action', kit.icon('more', 24, link='Action icon'), gap=0, justify='center', size=[side, side], radius=kit.d('radius/control')), '_link': {'visible': 'Show action'}}
        # The balance is transparent, not hidden: a missing button would push a centred title aside.
        parts = {'Root': [title, extra], 'Detail': [action('Back', 'chevron-left'), title, action('Balance', 'more', opacity=0)], 'Detail with action': [action('Back', 'chevron-left'), title, extra]}[level]
        return row('', *parts, gap=kit.d(4), padding=[0, kit.d(4), 0, kit.d(20 if root else 4)], size=[390, 56], fill=kit.c('bg/surface'))
    kit.variants('top-bar', {'Level': ('Root', 'Detail', 'Detail with action')}, [('Title', 'TEXT', kit.words['nav.item']), ('Show action', 'BOOLEAN', True), ('Action icon', 'INSTANCE_SWAP', 'icon/more')], make, columns=1)


@family('tab-bar', 'Mobile tab bar', cell=414, group='Navigation')
def tab_bar(kit):
    """Three to five main places of an app in equal shares. Labels are one short word each; where a language needs more room than the bar has, the icons stand alone. With more places, the last one is More."""
    icons = ('home', 'calendar', 'bag', 'bookmark', 'user')
    spots = ('First', 'Second', 'Third', 'Fourth', 'Fifth')

    def make(selected):
        items = []
        for at, (name, icon) in enumerate(zip(kit.words['tabbar'], icons)):
            chosen = spots[at] == selected
            item = col(f'Item {at + 1}', kit.icon(icon, 24, 'Selected' if chosen else 'Muted', link=f'Icon {at + 1}'),
                       kit.text(name, 'caption', 'selected/text' if chosen else 'text/secondary', name='Label', link=f'Label {at + 1}', w='fill', maxLines=1, textAlignHorizontal='CENTER'),
                       gap=kit.d(2), align='center', justify='center', padding=[0, kit.d(2)], w='fill', h=56)
            link(item['children'][1], 'visible', 'Show labels')
            items.append(link(item, 'visible', f'Show item {at + 1}') if at > 2 else item)
        return row('', *items, gap=0, align='start', padding=[0, kit.d(4), kit.d(20), kit.d(4)], w=390, fill=kit.c('bg/surface'), stroke={'color': kit.c('border/subtle'), 'width': [1, 0, 0, 0], 'align': 'inside'})
    kit.variants('tab-bar', {'Selected': spots}, [*(row for at, (name, icon) in enumerate(zip(kit.words['tabbar'], icons)) for row in ((f'Label {at + 1}', 'TEXT', name), (f'Icon {at + 1}', 'INSTANCE_SWAP', f'icon/{icon}'))),
                                                  ('Show item 4', 'BOOLEAN', True), ('Show item 5', 'BOOLEAN', True), ('Show labels', 'BOOLEAN', True)], make, columns=1)


@family('breadcrumb', 'Breadcrumb', cell=440, group='Navigation')
def breadcrumb(kit):
    """Where this page sits. The last step is the page itself and is not a link."""
    names = kit.words['crumbs']

    def make(levels):
        parts, shown = [], names[:int(levels) - 1] + names[-1:]
        for at, name in enumerate(shown):
            last = at == len(shown) - 1
            parts += [kit.icon('chevron-right', 16, 'Muted', name='Separator') if at else None,
                      kit.text(name, 'body/md-strong' if last else 'body/md', 'text/primary' if last else 'text/secondary', name=f'Level {at + 1}', link='Current page' if last else f'Level {at + 1}')]
        return row('', *parts, gap=kit.d(4), h=kit.d(24))
    kit.variants('breadcrumb', {'Levels': ('2', '3', '4')}, [('Level 1', 'TEXT', names[0]), ('Level 2', 'TEXT', names[1]), ('Level 3', 'TEXT', names[2]), ('Current page', 'TEXT', names[-1])], make, columns=1)


@family('pagination', 'Pagination', cell=640, group='Navigation')
def pagination(kit):
    """Moves through a long result. It always says how many there are; use it when people need to come back to a page."""
    pages = {'First page': ('1', '2', '3', '…', '13'), 'Middle page': ('1', '…', '6', '7', '8', '…', '13'), 'Last page': ('1', '…', '11', '12', '13')}
    current = {'First page': '1', 'Middle page': '7', 'Last page': '13'}
    # Numbers that depend on the length of the list are properties, so that a screen can count its own pages.
    titles = {'13': 'Last page', '6': 'Page before', '7': 'Page', '8': 'Page after', '11': 'Third last page', '12': 'Second last page'}

    def number(name, chosen):
        text = kit.text(name, 'label/md', 'selected/text' if chosen else 'text/secondary', name='Page', link=titles.get(name))
        return row(f'Page {name}', text, gap=0, justify='center', minWidth=kit.px('control/sm'), h=kit.d('control/sm'), padding=[0, kit.d(8)], radius=kit.d('radius/control'), **({'fill': kit.c('selected/fill')} if chosen else {}))

    def make(position):
        numbers = [kit.text(name, 'body/md', 'text/tertiary', name='Gap') if name == '…' else number(name, name == current[position]) for name in pages[position]]
        return row('', kit.text(kit.words['range'], 'body/md', 'text/secondary', name='Summary', link='Summary', w='fill'),
                   kit.button(kit.words['prev'], 'Secondary', 'Small', state='Disabled' if position == 'First page' else 'Default', name='Previous', isExposedInstance=True), row('Pages', *numbers, gap=kit.d(4)),
                   kit.button(kit.words['next'], 'Secondary', 'Small', state='Disabled' if position == 'Last page' else 'Default', name='Next', isExposedInstance=True), gap=kit.d(12), w=616)
    kit.variants('pagination', {'Position': pages}, [('Summary', 'TEXT', kit.words['range']), *((title, 'TEXT', name) for name, title in titles.items())], make, columns=1)


# Overlays and messages --------------------------------------------------------------------------------

@family('scrim', 'Scrim', cell=304, group='Overlays')
def scrim(kit):
    """Dims the page behind a dialog, sheet or drawer. Stretch it over the whole screen and put the dialog on top."""
    kit.component('scrim', [], lambda: frame('', size=[280, 160], fill=kit.c('overlay/scrim')))


@family('dialog', 'Dialog', cell=536, group='Overlays')
def dialog(kit):
    """Asks for one decision, on a scrim. The title is the question, the button repeats the verb. Stacked is for narrow windows and long verbs; buttons that do not fit side by side go below each other. Fields are for one or two values, no more."""
    w = kit.words

    def make(tone, layout):
        danger, stacked = tone == 'Danger', layout == 'Stacked'
        wide = {'w': 'fill'} if stacked else {}
        yes = kit.button(w['delete'] if danger else w['dialog.action'], 'Danger' if danger else 'Primary', isExposedInstance=True, **wide)
        no = kit.button(w['cancel'], 'Secondary', isExposedInstance=True, **wide)
        actions = col('Actions', yes, no, gap=kit.d(8), w='fill') if stacked else row('Actions', no, yes, gap=[kit.d(8), kit.d(8)], justify='end', layoutWrap='WRAP', w='fill')
        head = row('Head', kit.text(w['dialog.title'], 'heading/md', name='Title', link='Title', w='fill'), link({**kit.use('icon-button', {'Icon': 'icon/close'}, name_as='Close', Size='Small'), 'visible': False}, 'visible', 'Show close'), gap=kit.d(12), align='start', w='fill')
        body = kit.text(w['dialog.text'], 'body/md', 'text/secondary', name='Body', link='Body', w='fill')
        fields = col('Fields', {**kit.use('input', {'Show helper': False}, name_as='First field', w='fill', Filled='On', State='Focus'), 'isExposedInstance': True}, {**kit.use('select', {'Show helper': False}, name_as='Second field', w='fill', Filled='On'), 'isExposedInstance': True}, gap=kit.d(16), w='fill', visible=False)
        return col('', col('Text', head, body, gap=kit.d(8), w='fill'), link(fields, 'visible', 'Show fields'), actions, gap=kit.d(24), padding=kit.d(24), w=360 if stacked else 440, radius=kit.d('radius/dialog'), fill=kit.c('bg/overlay'), effectStyle='craft.e/xl')

    def sample(tone, layout):
        key = 'dialog.danger' if tone == 'Danger' else 'dialog.form' if layout == 'Stacked' else 'dialog'
        return {'Title': w[f'{key}.title'], 'Body': w[f'{key}.text'], **({'Show fields': True, 'Show close': True} if key == 'dialog.form' else {})}
    kit.need('scrim')
    kit.variants('dialog', {'Tone': ('Default', 'Danger'), 'Layout': ('Row', 'Stacked')}, [('Title', 'TEXT', w['dialog.title']), ('Body', 'TEXT', w['dialog.text']), ('Show close', 'BOOLEAN', False), ('Show fields', 'BOOLEAN', False)], make, columns=2, sample=sample)


@family('bottom-sheet', 'Bottom sheet', cell=414, group='Overlays')
def bottom_sheet(kit):
    """A dialog for phones. It rises from below, so its button is under the thumb."""
    w = kit.words

    def make(type):
        grip = row('Grip area', frame('Grip', size=[36, 4], radius=kit.d('radius/full'), fill=kit.c('border/default')), gap=0, justify='center', w='fill', h=kit.d(20))
        options = [{**kit.use('radio', {'Label': label, 'Show description': False}, w='fill', Selected=on), 'isExposedInstance': True} for label, on in ((w['radio'], 'On'), (w['select.value'], 'Off'))]
        inner = [col('Options', *options, gap=kit.d(16), w='fill')] if type == 'Choices' else []
        return col('', grip, col('Text', kit.text(w['sheet.title'], 'heading/md', name='Title', link='Title', w='fill'), kit.text(w['sheet.text'], 'body/md', 'text/secondary', name='Body', link='Body', w='fill'), gap=kit.d(4), w='fill'), *inner,
                   kit.button(w['sheet.action'], size='Large', w='fill', isExposedInstance=True), gap=kit.d(20), padding=[0, kit.d(20), kit.d(32), kit.d(20)], w=390, radius=[kit.d('radius/16'), kit.d('radius/16'), 0, 0], fill=kit.c('bg/overlay'), effectStyle='craft.e/xl')
    kit.variants('bottom-sheet', {'Type': ('Message', 'Choices')}, [('Title', 'TEXT', w['sheet.title']), ('Body', 'TEXT', w['sheet.text'])], make)


@family('menu', 'Menu', cell=264, group='Overlays')
def menu(kit):
    """Actions for one object, opened from a button. Three to eight items, grouped by a line."""
    w = kit.words
    kit.component('menu', [], lambda: col('', kit.use('menu-item', {'Label': w['menu.item'], 'Show shortcut': True}, State='Hover', w='fill'), kit.use('menu-item', {'Label': w['empty.action'], 'Icon': 'icon/share'}, w='fill'),
                                          col('Divider', line(kit, fill=kit.c('border/default')), gap=0, padding=[kit.d(4), 0], w='fill'), kit.use('menu-item', {'Label': w['menu.danger']}, Tone='Danger', w='fill'),
                                          gap=kit.d(2), padding=kit.d(4), w=240, radius=kit.d('radius/card'), fill=kit.c('bg/overlay'), effectStyle='craft.e/lg'))


@family('tooltip', 'Tooltip', cell=200, group='Overlays')
def tooltip(kit):
    """Names an icon or adds one fact on hover and focus. Nothing in it can be pressed."""
    def make(placement):
        arrow = {'type': 'VECTOR', 'name': 'Arrow', 'vectorPaths': [{'windingRule': 'NONZERO', 'data': {'Top': 'M 0 0 L 12 0 L 6 6 Z', 'Bottom': 'M 0 6 L 6 0 L 12 6 Z', 'Left': 'M 0 0 L 6 6 L 0 12 Z', 'Right': 'M 6 0 L 0 6 L 6 12 Z'}[placement]}], 'fill': kit.c('bg/inverse'), 'strokes': []}
        bubble = row('Bubble', kit.text(kit.words['tooltip'], 'body/sm', 'text/inverse', name='Text', link='Text'), gap=0, padding=[kit.d(6), kit.d(8)], radius=kit.d('radius/4'), fill=kit.c('bg/inverse'))
        parts = (bubble, arrow) if placement in ('Top', 'Left') else (arrow, bubble)
        return (col if placement in ('Top', 'Bottom') else row)('', *parts, gap=0, align='center')
    kit.variants('tooltip', {'Placement': ('Top', 'Bottom', 'Left', 'Right')}, [('Text', 'TEXT', kit.words['tooltip'])], make)


@family('toast', 'Toast', cell=384, group='Messages')
def toast(kit):
    """Confirms something that already happened and offers to undo it. It leaves by itself after six seconds."""
    w = kit.words
    text = {'Neutral': ('Message', 'toast', 'Action', 'toast.action'), 'Success': ('Message', 'toast', 'Action', 'toast.action'), 'Danger': ('Danger message', 'error.title', 'Danger action', 'error.action')}

    def make(tone):
        # The bar is inverse in both modes, so its icon cannot use the status text colours.
        mark = {'Neutral': None, 'Success': 'check-circle', 'Danger': 'x-circle'}[tone]
        message, words, action, verb = text[tone]
        return row('', kit.icon(mark, 20, 'Inverse', name='Status icon') if mark else None, kit.text(w[words], 'body/md', 'text/inverse', name='Message', link=message, w='fill'),
                   link(row('Action', kit.text(w[verb], 'label/md', 'text/inverse', name='Label', link=action), gap=0, h=kit.d(24)), 'visible', 'Show action'),
                   gap=kit.d(12), padding=[kit.d(12), kit.d(16)], w=360, minHeight=48, radius=kit.d('radius/card'), fill=kit.c('bg/inverse'), effectStyle='craft.e/lg')
    kit.variants('toast', {'Tone': tuple(text)}, [('Message', 'TEXT', w['toast']), ('Action', 'TEXT', w['toast.action']), ('Danger message', 'TEXT', w['error.title']), ('Danger action', 'TEXT', w['error.action']), ('Show action', 'BOOLEAN', True)], make,
                 alias=lambda tone: {'Message': text[tone][0], 'Action': text[tone][2]})


@family('alert', 'Alert', cell=504, group='Messages')
def alert(kit):
    """A message that stays on the page as long as it is true. It names what happened and what to do."""
    w = kit.words
    keys = {'Info': 'alert', 'Success': 'alert.success', 'Warning': 'alert.warning', 'Danger': 'alert.danger'}

    def make(tone):
        family = tone.lower()
        path, x, y = outline(GLYPH[tone])
        glyph = frame('Status icon', {'type': 'VECTOR', 'name': 'Stroke', 'x': x * 5 / 6, 'y': y * 5 / 6, 'vectorPaths': [{'windingRule': 'NONE', 'data': _scaled(path, 5 / 6)}], 'fills': [], 'stroke': {'color': kit.c(f'{family}/text'), 'width': 1.5, 'align': 'center'},
                                      'strokeCap': 'ROUND', 'strokeJoin': 'ROUND'}, size=[20, 20])
        words = col('Text', kit.text(w[f'{keys[tone]}.title'], 'body/md-strong', name='Title', link=f'{tone} title', w='fill'), kit.text(w[f'{keys[tone]}.text'], 'body/md', 'text/primary', name='Body', link=f'{tone} body', w='fill'), gap=kit.d(2), w='fill')
        return row('', glyph, words, kit.icon('close', 20, show='Show close', name='Close', visible=False), gap=kit.d(12), align='start', padding=[kit.d(12), kit.d(16)], w=480, radius=kit.d('radius/card'), fill=kit.c(f'{family}/subtle'))
    kit.variants('alert', {'Tone': tuple(GLYPH)}, [*(row for tone, key in keys.items() for row in ((f'{tone} title', 'TEXT', w[f'{key}.title']), (f'{tone} body', 'TEXT', w[f'{key}.text']))), ('Show close', 'BOOLEAN', False)], make, columns=2,
                 alias=lambda tone: {'Title': f'{tone} title', 'Body': f'{tone} body'})


def _scaled(path, factor):
    return ' '.join(part if part.isalpha() else f'{round(float(part) * factor, 3):g}' for part in path.split())


@family('empty-state', 'Empty state', cell=424, group='Messages')
def empty_state(kit):
    """Says why nothing is here and what to do next. Errors say what is safe."""
    w = kit.words
    keys = {'First use': 'empty', 'No results': 'none', 'Error': 'error'}

    def make(type):
        key = keys[type]
        return col('', col('Text', kit.text(w[f'{key}.title'], 'heading/sm', name='Title', link=f'{type} title', w='fill', textAlignHorizontal='CENTER'), kit.text(w[f'{key}.text'], 'body/md', 'text/secondary', name='Body', link=f'{type} body', w='fill', textAlignHorizontal='CENTER'), gap=kit.d(4), w='fill'),
                   link(kit.button(w[f'{key}.action'], 'Secondary', name='Action', isExposedInstance=True), 'visible', 'Show action'), gap=kit.d(20), align='center', padding=[kit.d(40), kit.d(24)], w=400)
    kit.variants('empty-state', {'Type': keys}, [*(row for type, key in keys.items() for row in ((f'{type} title', 'TEXT', w[f'{key}.title']), (f'{type} body', 'TEXT', w[f'{key}.text']))), ('Show action', 'BOOLEAN', True)], make,
                 alias=lambda type: {'Title': f'{type} title', 'Body': f'{type} body'})


@family('skeleton', 'Skeleton', cell=304, group='Messages')
def skeleton(kit):
    """Holds the shape of content that takes longer than a second. It matches the real layout, so nothing jumps."""
    def bar(width, height=12):
        return frame('Bar', w=width, h=height, radius=kit.d('radius/4'), fill=kit.c('fill/neutral-hover'))

    shapes = {'Text': lambda: col('', bar('fill'), bar('fill'), bar(176), gap=kit.d(12), w=280), 'Row': lambda: row('', frame('Circle', size=[40, 40], radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover')), col('Lines', bar(144), bar(208, 10), gap=kit.d(8), w='fill'), gap=kit.d(12), w=280, h=56),
              'Media': lambda: col('', frame('Picture', w='fill', h=160, radius=kit.d('radius/card'), fill=kit.c('fill/neutral-hover')), bar(168), bar(96, 10), gap=kit.d(12), w=280)}
    kit.variants('skeleton', {'Shape': shapes}, [], lambda shape: shapes[shape]())


@family('progress', 'Progress bar', cell=304, group='Messages')
def progress(kit):
    """How far a longer task is. The number is written out; the bar alone is not enough."""
    def make(tone, value):
        share = int(value)
        bar = frame('Bar', w=280 * share / 100, h=6, radius=kit.d('radius/full'), fill=kit.c('danger/fill' if tone == 'Danger' else 'accent/mark')) if share else None
        return col('', row('Head', kit.text(kit.words['progress'], 'body/md-strong', name='Label', link='Label', w='fill'), kit.text(f'{share}%', 'body/md', 'text/secondary', name='Percent'), gap=kit.d(8), w='fill'),
                   row('Track', bar, gap=0, w='fill', h=6, radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover'), clipsContent=True), gap=kit.d(8), w=280)
    kit.variants('progress', {'Tone': ('Default', 'Danger'), 'Value': ('0', '25', '50', '75', '100')}, [('Label', 'TEXT', kit.words['progress'])], make)
