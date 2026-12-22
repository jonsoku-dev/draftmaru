"""Component families people press, type into or choose from. Each function describes one variant; the kit does the rest."""
from __future__ import annotations

from design_kit_core import family, row, col

STATES = ('Default', 'Hover', 'Focus', 'Pressed', 'Disabled', 'Loading')
SIZES = ('Small', 'Medium', 'Large')
HEIGHT = {'Small': 'control/sm', 'Medium': 'control/md', 'Large': 'control/lg'}
# Emphasis -> (fill per state, label colour, icon tone); a missing state keeps the default fill.
EMPHASIS = {
    'Primary': ({'Default': 'accent/fill', 'Hover': 'accent/fill-hover', 'Pressed': 'accent/fill-pressed'}, 'accent/on-fill', 'On accent'),
    'Secondary': ({'Default': None, 'Hover': 'fill/neutral', 'Pressed': 'fill/neutral-hover'}, 'text/primary', 'Default'),
    'Tertiary': ({'Default': None, 'Hover': 'fill/neutral', 'Pressed': 'fill/neutral-hover'}, 'text/primary', 'Default'),
    'Danger': ({'Default': 'danger/fill', 'Hover': 'danger/fill-hover', 'Pressed': 'danger/fill-pressed'}, 'danger/on-fill', 'On danger'),
    'Inverse': ({'Default': 'inverse/fill', 'Hover': 'inverse/fill-hover', 'Pressed': 'inverse/fill-pressed'}, 'inverse/ink', 'Band'),
}


def _shell(kit, emphasis, state):
    """Fill, border and focus ring shared by buttons and icon buttons."""
    fills, ink, tone = EMPHASIS[emphasis]
    if state == 'Disabled':
        if emphasis == 'Inverse':
            return {'fill': kit.c('inverse/disabled')}, 'inverse/disabled-ink', 'Band disabled'
        # A quiet button stays quiet: a grey block would weigh more than the one that works.
        look = {} if emphasis == 'Tertiary' else {'stroke': {'color': kit.c('border/subtle'), 'width': 1, 'align': 'inside'}} if emphasis == 'Secondary' else {'fill': kit.c('fill/disabled')}
        return look, 'text/disabled', 'Disabled'
    fill = fills.get(state, fills['Default'])
    look = {'fill': kit.c(fill)} if fill else {}
    if emphasis == 'Secondary':
        look['stroke'] = {'color': kit.c('border/default'), 'width': 1, 'align': 'inside'}
    if state == 'Focus':
        look.update(kit.focus(emphasis in ('Primary', 'Danger', 'Inverse'), band=emphasis == 'Inverse'))
    return look, ink, tone


def _label(size):
    return 'label/lg' if size == 'Large' else 'label/md'


def shown(layer, title):
    """Let a BOOLEAN property switch the layer on; it is off by default."""
    layer.setdefault('_link', {})['visible'] = title
    layer['visible'] = False
    return layer


def _button(kit, name, emphases):
    """One set of buttons. Danger and inverse ones are sets of their own, so that the everyday set stays small."""
    def make(size, state, emphasis=emphases[0]):
        look, ink, tone = _shell(kit, emphasis, state)
        glyph, busy = 16 if size != 'Large' else 20, state == 'Loading'
        pad = kit.px('inset/control-x') + {'Small': -4, 'Medium': 0, 'Large': 4}[size]
        height, least = kit.px(HEIGHT[size]), {'Small': 64, 'Medium': 80, 'Large': 96}[size]
        faint = {'opacity': 0} if busy else {}
        label = kit.text(kit.words['save'], _label(size), ink, name='Label', link='Label', **faint)
        spin = kit.icon('loader', glyph, tone, name='Spinner', layoutPositioning='ABSOLUTE', x=(max(least, kit.wide(kit.words['save'], _label(size)) + 2 * pad) - glyph) / 2, y=(height - glyph) / 2,
                        constraints={'horizontal': 'CENTER', 'vertical': 'CENTER'}) if busy else None
        return row('', kit.icon('plus', glyph, tone, link='Leading icon', show='Show leading icon', visible=False, name='Leading icon', **faint), label,
                   kit.icon('arrow-right', glyph, tone, link='Trailing icon', show='Show trailing icon', visible=False, name='Trailing icon', **faint), spin,
                   gap=kit.d(8 if size == 'Large' else 6), justify='center', padding=[0, kit.d(pad)], h=kit.d(HEIGHT[size]), minWidth=least, radius=kit.d('radius/control'), **look)
    kit.variants(name, {'Size': SIZES, **({'Emphasis': emphases} if len(emphases) > 1 else {}), 'State': STATES}, [
        ('Label', 'TEXT', kit.words['save']), ('Show leading icon', 'BOOLEAN', False), ('Leading icon', 'INSTANCE_SWAP', 'icon/plus'),
        ('Show trailing icon', 'BOOLEAN', False), ('Trailing icon', 'INSTANCE_SWAP', 'icon/arrow-right')], make)


@family('button', 'Button', cell=136)
def button(kit):
    """Starts an action. One primary button per view, secondary and tertiary for the rest. While loading it keeps its size."""
    _button(kit, 'button', ('Primary', 'Secondary', 'Tertiary'))


@family('button-danger', 'Danger button', cell=136)
def button_danger(kit):
    """Deletes or ends something for good. It stands in the dialog that asks, not on the page that leads there."""
    _button(kit, 'button-danger', ('Danger',))


@family('button-inverse', 'Inverse button', cell=152)
def button_inverse(kit):
    """The button for a band in the brand colour. Its focus ring has the colour of the label side, so it shows on the band."""
    _button(kit, 'button-inverse', ('Inverse',))


@family('icon-button', 'Icon button', cell=88)
def icon_button(kit):
    """An action with a well-known icon. Always name it for screen readers and show a tooltip on hover."""
    def make(size, emphasis, state):
        look, _, tone = _shell(kit, emphasis, state)
        glyph = {'Small': 16, 'Medium': 20, 'Large': 24}[size]
        mark = kit.icon('loader', glyph, tone, name='Spinner') if state == 'Loading' else kit.icon('more', glyph, tone, link='Icon')
        return row('', mark, gap=0, justify='center', size=[kit.d(HEIGHT[size])] * 2, radius=kit.d('radius/control'), **look)
    kit.variants('icon-button', {'Size': SIZES, 'Emphasis': ('Tertiary', 'Secondary', 'Primary'), 'State': STATES}, [('Icon', 'INSTANCE_SWAP', 'icon/more')], make)


# Fields -----------------------------------------------------------------------------------------------

FIELD = ('Default', 'Hover', 'Focus', 'Error', 'Error focus', 'Read-only', 'Disabled')
PICKED = (*FIELD[:3], 'Open', *FIELD[3:])
FILLED = ('Off', 'On')


def _is(state):
    """(focused, wrong, off) of a field state."""
    return 'focus' in state.lower() or state == 'Open', state.startswith('Error'), state == 'Disabled'


def _fields(kit, name, states, props, make, sized=True, sample=None):
    """Every kind of field has the same two questions: does it hold a value, and what is going on. An empty one is never read-only."""
    kit.variants(name, {**({'Size': ('Medium', 'Large')} if sized else {}), 'Filled': FILLED, 'State': states}, props, make, columns=4, sample=sample,
                 only=lambda filled, state, size=None: filled == 'On' or state != 'Read-only')


def _field(kit, state, words, inner, *, height, align='center', trailing=(), counter=False):
    """Label, box and helper line; every form field uses it, so they line up in a form."""
    focused, wrong, off = _is(state)
    quiet = state == 'Read-only'
    stroke = {'color': kit.c('danger/fill' if wrong else 'border/focus' if focused else 'border/subtle' if off or quiet else 'text/secondary' if state == 'Hover' else 'border/control'), 'width': 2 if focused or wrong else 1, 'align': 'inside'}
    ring = {'shadow': {'x': 0, 'y': 0, 'blur': 0, 'spread': 3, 'color': kit.c('danger/border')}, 'clipsContent': True} if wrong and focused else {}
    tall = height is None
    box = row('Box', *inner, *trailing, gap=kit.d(8), align=align, w='fill', **({'h': 'hug'} if tall else {'h': kit.d(height)}), padding=[kit.d(12 if tall else 0), kit.d(12)],
              radius=min(kit.px('radius/control'), 16) if tall else kit.d('radius/control'), fill=kit.c('fill/disabled' if off else 'fill/hover' if quiet else 'danger/subtle' if wrong else 'bg/surface'), stroke=stroke, **ring)
    helper = row('Helper', kit.icon('alert', 16, 'Danger', name='Error icon') if wrong else None,
                 kit.text(words[3] if wrong else words[2], 'body/sm', 'danger/text' if wrong else 'text/disabled' if off else 'text/secondary', name='Helper text', link='Error text' if wrong else 'Helper text', w='fill'),
                 shown(kit.text('12 / 40', 'body/sm', 'text/disabled' if off else 'text/secondary', name='Counter', link='Counter'), 'Show counter') if counter else None, gap=kit.d(4), align='start', w='fill')
    helper['_link'] = {'visible': 'Show helper'}
    head = row('Label row', kit.text(words[0], 'label/md', 'text/disabled' if off else 'text/primary', name='Label', link='Label', w='fill'),
               shown(kit.text(kit.words['required'], 'body/sm', 'text/disabled' if off else 'text/secondary', name='Mark', link='Mark'), 'Show mark'), gap=kit.d(8), align='baseline', w='fill')
    head['_link'] = {'visible': 'Show label'}
    return col('', head, box, helper, gap=kit.d(6), w=280)


def _value(kit, filled, state, value, hint, *, lines=1, **props):
    """Typed text or the hint that stands in for it."""
    full, off = filled == 'On', state == 'Disabled'
    color = 'text/disabled' if off else 'text/primary' if full else 'text/tertiary'
    return kit.text(value if full else hint, 'body/md', color, name='Value' if full else 'Placeholder', link='Value' if full else 'Placeholder', w='fill', **({'maxLines': lines} if lines else {}), **props)


def _field_props(kit, label, value, hint, helper, error):
    return [('Label', 'TEXT', label), ('Show label', 'BOOLEAN', True), ('Mark', 'TEXT', kit.words['required']), ('Show mark', 'BOOLEAN', False), ('Placeholder', 'TEXT', hint), ('Value', 'TEXT', value), ('Helper text', 'TEXT', helper),
            ('Error text', 'TEXT', error), ('Show helper', 'BOOLEAN', True)]


@family('input', 'Text field', cell=304, group='Fields')
def text_field(kit):
    """One line of text. The label stays visible; the helper says what is expected, the error says how to fix it. Prefix, suffix, clear, reveal and counter are switched on where the field needs them."""
    w = kit.words

    def make(size, filled, state):
        full, off = filled == 'On', state == 'Disabled'
        dim, ink = 'Disabled' if off else 'Muted', 'text/disabled' if off else 'text/secondary'
        lead = [kit.icon('search', 20, dim, link='Leading icon', show='Show leading icon', visible=False, name='Leading icon'), shown(kit.text('https://', 'body/md', ink, name='Prefix', link='Prefix'), 'Show prefix')]
        tail = [shown(kit.text('kg', 'body/md', ink, name='Suffix', link='Suffix'), 'Show suffix'), kit.icon('close', 20, dim, show='Show clear', visible=False, name='Clear') if full and state != 'Read-only' else None,
                kit.icon('eye', 20, dim, show='Show reveal', visible=False, name='Reveal')]
        return _field(kit, state, (w['label'], w['value'], w['helper'], w['error']), [*lead, _value(kit, filled, state, w['value'], w['placeholder'])], height=HEIGHT[size], trailing=tail, counter=True)
    _fields(kit, 'input', FIELD,
                 [*_field_props(kit, w['label'], w['value'], w['placeholder'], w['helper'], w['error']), ('Show leading icon', 'BOOLEAN', False), ('Leading icon', 'INSTANCE_SWAP', 'icon/search'), ('Prefix', 'TEXT', 'https://'), ('Show prefix', 'BOOLEAN', False),
                  ('Suffix', 'TEXT', 'kg'), ('Show suffix', 'BOOLEAN', False), ('Show clear', 'BOOLEAN', False), ('Show reveal', 'BOOLEAN', False), ('Counter', 'TEXT', '12 / 40'), ('Show counter', 'BOOLEAN', False)], make,
                 # The large rows of the sheet show the parts that can be switched on.
                 sample=lambda size, filled, state: {('Off', 'Default'): {'Show leading icon': True}, ('Off', 'Hover'): {'Show mark': True}, ('Off', 'Focus'): {'Show prefix': True},
                                                     ('On', 'Default'): {'Show clear': True, 'Show leading icon': True}, ('On', 'Hover'): {'Show suffix': True}, ('On', 'Focus'): {'Show clear': True, 'Show counter': True}, ('On', 'Error'): {'Show reveal': True}}.get((filled, state)) if size == 'Large' else None)


@family('textarea', 'Text area', cell=304, group='Fields')
def textarea(kit):
    """Several lines of text. It grows with its content instead of scrolling inside the page."""
    w = kit.words
    _fields(kit, 'textarea', FIELD, _field_props(kit, w['note'], w['note.value'], w['note.placeholder'], w['helper.note'], w['error.note']),
            lambda filled, state: _field(kit, state, (w['note'], w['note.value'], w['helper.note'], w['error.note']), [_value(kit, filled, state, w['note.value'], w['note.placeholder'], lines=None, minHeight=kit.line('body/md') * 3)], height=None, align='start'), sized=False)


@family('select', 'Select', cell=304, group='Fields')
def select(kit):
    """Choose one of five or more options. With fewer, radio buttons are faster. Its open list is the combobox list."""
    w = kit.words

    def make(size, filled, state):
        arrow = kit.icon('chevron-up' if state == 'Open' else 'chevron-down', 20, 'Disabled' if state == 'Disabled' else 'Default', name='Arrow')
        return _field(kit, state, (w['select'], w['select.value'], w['helper.select'], w['error.select']), [_value(kit, filled, state, w['select.value'], w['select.placeholder'])], height=HEIGHT[size], trailing=[arrow])
    _fields(kit, 'select', PICKED, _field_props(kit, w['select'], w['select.value'], w['select.placeholder'], w['helper.select'], w['error.select']), make)


@family('date-field', 'Date field', cell=304, group='Fields')
def date_field(kit):
    """A date, typed or picked from the calendar. Shows the format of the reader's language. The date picker shows it open."""
    w = kit.words

    def make(size, filled, state):
        # Open, the button of the calendar is pressed in; on focus only the text can be typed.
        glyph = kit.icon('calendar', 20, 'Selected' if state == 'Open' else 'Disabled' if state == 'Disabled' else 'Default', name='Calendar')
        button = row('Open calendar', glyph, gap=0, justify='center', size=[28, 28], radius=kit.d('radius/4'), **({'fill': kit.c('selected/fill')} if state == 'Open' else {}))
        layer = _field(kit, state, (w['date'], w['date.value'], w['helper.date'], w['error.date']), [_value(kit, filled, state, w['date.value'], w['date.placeholder'])], height=HEIGHT[size], trailing=[button])
        next(child for child in layer['children'] if child['name'] == 'Box')['padding'] = [0, kit.d(8), 0, kit.d(12)]
        return layer
    _fields(kit, 'date-field', PICKED, _field_props(kit, w['date'], w['date.value'], w['date.placeholder'], w['helper.date'], w['error.date']), make)


@family('day', 'Calendar day', cell=72, group='Fields')
def day(kit):
    """One day of a calendar grid. The mark means that something happens on that day. Empty is a day to come with nothing on it; disabled is a day that has passed."""
    looks = {'Default': ({}, 'text/primary'), 'Hover': ({'fill': 'fill/neutral'}, 'text/primary'), 'Focus': ({}, 'text/primary'), 'Selected': ({'fill': 'selected/solid'}, 'selected/on-solid'),
             'Today': ({'stroke': 'border/control'}, 'text/primary'), 'Empty': ({}, 'text/tertiary'), 'Disabled': ({}, 'text/disabled')}

    def make(state):
        look, ink = looks[state]
        if state == 'Disabled':
            look = {}
        # The mark hangs below the number and does not push it up.
        mark = shown({'type': 'ELLIPSE', 'name': 'Mark', 'size': [4, 4], 'fill': kit.c(ink if state in ('Selected', 'Disabled') else 'accent/mark'), 'layoutPositioning': 'ABSOLUTE', 'x': 20, 'y': 34}, 'Show mark')
        return col('', kit.text(kit.words['day'], 'body/md' if state in ('Empty', 'Disabled') else 'body/md-strong', ink, name='Day', link='Day'), mark, gap=0, justify='center', align='center', size=[44, 44], radius=kit.d('radius/full'),
                   **{key: kit.c(value) for key, value in look.items()}, **(kit.focus() if state == 'Focus' else {}))
    kit.variants('day', {'State': looks}, [('Day', 'TEXT', kit.words['day']), ('Show mark', 'BOOLEAN', False)], make)


# Choices ----------------------------------------------------------------------------------------------

def _choice(kit, state, mark, label, helper):
    ink = 'text/disabled' if state == 'Disabled' else 'text/primary'
    hint = kit.text(helper, 'body/sm', 'danger/text' if state == 'Error' else 'text/disabled' if state == 'Disabled' else 'text/secondary', name='Description', link='Description', w='fill')
    hint['_link']['visible'] = 'Show description'
    words = col('Text', kit.text(label, 'body/md', ink, name='Label', link='Label', w='fill'), hint, gap=kit.d(2), w='fill')
    words['_link'] = {'visible': 'Show label'}
    # The box sits on the middle of the first line, whatever its height.
    mark = col('Control area', mark, gap=0, justify='center', h=max(20, kit.line('body/md')))
    return row('', mark, words, gap=kit.d(12), align='start', w=280)


CHOICE = ('Default', 'Hover', 'Focus', 'Pressed', 'Error', 'Disabled')


def _choice_props(label, helper):
    return [('Label', 'TEXT', label), ('Show label', 'BOOLEAN', True), ('Description', 'TEXT', helper), ('Show description', 'BOOLEAN', True)]


def _box(kit, state, on, radius, *inside):
    """Square or circle of a checkbox or radio button."""
    fill = 'fill/disabled' if state == 'Disabled' else {'Hover': 'check/fill-hover', 'Pressed': 'check/fill-pressed', 'Error': 'danger/fill'}.get(state, 'check/fill') if on else {'Hover': 'fill/neutral', 'Pressed': 'fill/neutral-hover', 'Error': 'danger/subtle'}.get(state, 'bg/surface')
    look = {'fill': kit.c(fill)}
    if state == 'Focus':
        look.update(kit.focus(on))
    else:
        look['stroke'] = {'color': kit.c({'Disabled': 'border/default', 'Error': 'danger/fill'}.get(state, 'check/edge' if on else 'border/control')), 'width': 2 if state == 'Error' else 1.5, 'align': 'inside'}
    return row('Control', *inside, gap=0, justify='center', size=[20, 20], radius=kit.d(radius), **look)


@family('checkbox', 'Checkbox', cell=304, group='Choices')
def checkbox(kit):
    """Turns independent options on or off; the change applies when the form is saved. Without its label it is the bare control for tables and cards."""
    w = kit.words
    marks = {'Off': None, 'On': 'check', 'Mixed': 'minus'}
    kit.variants('checkbox', {'Checked': marks, 'State': CHOICE}, _choice_props(w['check'], w['check.help']),
                 lambda checked, state: _choice(kit, state, _box(kit, state, checked != 'Off', 'radius/4', kit.icon(marks[checked], 16, 'Disabled' if state == 'Disabled' else 'On danger' if state == 'Error' else 'On check', name='Mark') if marks[checked] else None), w['check'], w['check.help']), columns=3)


@family('radio', 'Radio button', cell=304, group='Choices')
def radio(kit):
    """One of a few options that exclude each other. One option is always chosen."""
    w = kit.words

    def make(selected, state):
        dot = {'type': 'ELLIPSE', 'name': 'Dot', 'size': [8, 8], 'fill': kit.c('text/disabled' if state == 'Disabled' else 'danger/on-fill' if state == 'Error' else 'check/on-fill')} if selected == 'On' else None
        return _choice(kit, state, _box(kit, state, selected == 'On', 'radius/full', dot), w['radio'], w['radio.help'])
    kit.variants('radio', {'Selected': ('Off', 'On'), 'State': CHOICE}, _choice_props(w['radio'], w['radio.help']), make, columns=3)


@family('switch', 'Switch', cell=88, group='Choices')
def switch(kit):
    """Turns one setting on or off at once, without a save button. The knob is light in both modes."""
    # HUG with a minimum size: only such a part brings its own size when a swap property puts it into a row.
    def make(on, state):
        active, off = on == 'On', state == 'Disabled'
        track = 'fill/neutral-hover' if off else {'Hover': 'check/fill-hover', 'Pressed': 'check/fill-pressed', 'Loading': 'accent/border'}.get(state, 'check/fill') if active else {'Hover': 'text/secondary', 'Pressed': 'text/secondary', 'Loading': 'border/default'}.get(state, 'border/control')
        thumb = row('Thumb', kit.icon('loader', 12, 'Muted', name='Spinner') if state == 'Loading' else None, gap=0, justify='center', size=[20, 20], radius=kit.d('radius/full'),
                    fill=kit.c('check/on-fill' if active and state in STATES[:4] else 'control/thumb'), **({'opacity': .5} if off else {'effectStyle': 'craft.e/xs'}))
        return row('', thumb, gap=0, justify='end' if active else 'start', padding=kit.d(2), minWidth=40, minHeight=24, radius=kit.d('radius/full'), fill=kit.c(track), **(kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c('check/edge'), 'width': 1, 'align': 'inside'}} if active and state in STATES[:4] else {}))
    kit.variants('switch', {'On': ('Off', 'On'), 'State': STATES}, [], make)


@family('tag', 'Tag', cell=128, group='Choices')
def tag(kit):
    """A filter or keyword that can be chosen and removed. A chosen tag has a check, so colour is not its only sign; a tag that can be removed shows the cross instead. For a status that nobody can change, use a badge."""
    def make(size, state):
        chosen, off = state == 'Selected', state == 'Disabled'
        fill = 'selected/fill' if chosen else 'fill/disabled' if off else 'fill/neutral' if state == 'Hover' else 'bg/surface'
        stroke = {'color': kit.c('selected/edge' if chosen else 'border/subtle' if off else 'border/default'), 'width': 1, 'align': 'inside'}
        ink = 'selected/text' if chosen else 'text/disabled' if off else 'text/primary'
        return row('', kit.icon('check', 16, 'Selected', name='Check', show='Show check') if chosen else None, kit.text(kit.words['tag'], 'label/md', ink, name='Label', link='Label'),
                   kit.icon('close', 16, 'Selected' if chosen else 'Disabled' if off else 'Muted', show='Show remove', visible=False, name='Remove'),
                   gap=kit.d(4), padding=[0, kit.d(12), 0, kit.d(12)], h=32 if size == 'Medium' else 44, radius=kit.d('radius/full'), fill=kit.c(fill), **(kit.focus() if state == 'Focus' else {'stroke': stroke}))
    kit.variants('tag', {'Size': ('Medium', 'Large'), 'State': ('Default', 'Hover', 'Focus', 'Selected', 'Disabled')}, [('Label', 'TEXT', kit.words['tag']), ('Show check', 'BOOLEAN', True), ('Show remove', 'BOOLEAN', False)], make)


def segment_look(kit, state):
    """Fill and ink of one segment; the assembled control uses it too."""
    if state == 'Selected':
        return {'fill': kit.c('control/raised'), 'effectStyle': 'craft.e/xs'}, 'text/primary'
    fill = {'Hover': 'fill/neutral-hover', 'Pressed': 'border/default'}.get(state)
    return {'fill': kit.c(fill)} if fill else {}, 'text/disabled' if state == 'Disabled' else 'text/primary' if fill else 'text/secondary'


@family('segment', 'Segmented control item', cell=128, group='Choices')
def segment(kit):
    """One choice of two to five views of the same content, shown on its track. The segmented control assembles them."""
    def make(size, state):
        look, ink = segment_look(kit, state)
        item = row('Item', kit.text(kit.words['segment'], 'label/md', ink, name='Label', link='Label'), gap=0, justify='center', padding=[0, kit.d(12)], h=40 if size == 'Large' else 32, minWidth=56, radius=kit.d('radius/4'), **look, **(kit.focus() if state == 'Focus' else {}))
        return row('', item, gap=0, padding=kit.d(2), radius=kit.d('radius/6'), fill=kit.c('fill/neutral'))
    kit.variants('segment', {'Size': ('Medium', 'Large'), 'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Selected', 'Disabled')}, [('Label', 'TEXT', kit.words['segment'])], make)


@family('tab', 'Tab', cell=112, group='Navigation')
def tab(kit):
    """Switches between parts of one page. The line under the chosen tab sits on the border below the row. The tabs component assembles them."""
    def make(size, state):
        chosen, off = state == 'Selected', state == 'Disabled'
        ink = 'text/disabled' if off else 'text/primary' if chosen or state == 'Hover' else 'text/secondary'
        count = shown(kit.text(kit.words['count'], 'label/sm', 'text/disabled' if off else 'text/secondary', name='Count', link='Count'), 'Show count')
        look = {'stroke': {'color': kit.c('selected/edge' if chosen else 'border/default'), 'width': [0, 0, 2, 0], 'align': 'inside'}} if chosen or state == 'Hover' else kit.focus() if state == 'Focus' else {}
        return row('', kit.text(kit.words['tab'], 'label/md', ink, name='Label', link='Label'), count, gap=kit.d(6), justify='center', padding=[0, kit.d(4)], radius=kit.d('radius/4') if state == 'Focus' else 0, h=48 if size == 'Large' else 40, **look)
    kit.variants('tab', {'Size': ('Medium', 'Large'), 'State': ('Default', 'Hover', 'Focus', 'Selected', 'Disabled')}, [('Label', 'TEXT', kit.words['tab']), ('Count', 'TEXT', kit.words['count']), ('Show count', 'BOOLEAN', False)], make)


@family('nav-item', 'Side navigation item', cell=248, group='Navigation')
def nav_item(kit):
    """One place in the side navigation. The chosen item has more weight and a tint of the brand. Nested items have no icon; the collapsed bar shows only icons, and a dot for a count."""
    def make(level, state):
        chosen, off = state == 'Selected', state == 'Disabled'
        fill = {'Hover': 'fill/hover', 'Selected': 'selected/fill', 'Pressed': 'fill/neutral-hover'}.get(state)
        look = {**({'fill': kit.c(fill)} if fill else {}), **(kit.focus() if state == 'Focus' else {})}
        icon = kit.icon('package', 20, 'Disabled' if off else 'Selected' if chosen else 'Default', link='Icon')
        if level == 'Collapsed':
            # As wide as the icon with the padding of the open bar, so that the icon stays put while the bar folds.
            dot = shown({'type': 'ELLIPSE', 'name': 'Count', 'size': [8, 8], 'fill': kit.c('text/disabled' if off else 'accent/mark'), 'layoutPositioning': 'ABSOLUTE', 'x': 28, 'y': 8}, 'Show count')
            return row('', icon, dot, gap=0, justify='center', size=[44, 40], radius=kit.d('radius/control'), **look)
        count = shown(kit.text(kit.words['count'], 'label/sm', 'text/disabled' if off else 'text/secondary', name='Count', link='Count'), 'Show count')
        return row('', icon if level == 'Top' else None, kit.text(kit.words['nav.item'], 'body/md-strong' if chosen else 'body/md', 'text/disabled' if off else 'text/primary' if chosen or state != 'Default' else 'text/secondary', name='Label', link='Label', w='fill', maxLines=1),
                   count, gap=kit.d(12), padding=[0, kit.d(12), 0, kit.d(12) if level == 'Top' else 44], size=[224, 40], radius=min(kit.px('radius/control'), 20), **look)
    kit.variants('nav-item', {'Level': ('Top', 'Nested', 'Collapsed'), 'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Selected', 'Disabled')},
                 [('Label', 'TEXT', kit.words['nav.item']), ('Icon', 'INSTANCE_SWAP', 'icon/package'), ('Count', 'TEXT', kit.words['count']), ('Show count', 'BOOLEAN', False)], make, columns=6)


@family('page-item', 'Pagination item', cell=72, group='Navigation')
def page_item(kit):
    """One page number. The current page is not a link."""
    fills = {'Hover': 'fill/neutral', 'Pressed': 'fill/neutral-hover', 'Current': 'selected/fill'}
    kit.variants('page-item', {'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Current', 'Disabled')}, [('Page', 'TEXT', '2')],
                 lambda state: row('', kit.text('2', 'label/md', {'Current': 'selected/text', 'Disabled': 'text/disabled'}.get(state, 'text/secondary'), name='Page', link='Page'), gap=0, justify='center', minWidth=kit.px('control/sm'), h=kit.d('control/sm'), padding=[0, kit.d(8)],
                                   radius=kit.d('radius/control'), **({'fill': kit.c(fills[state])} if state in fills else {}), **(kit.focus() if state == 'Focus' else {})))


@family('menu-item', 'Menu item', cell=248, group='Overlays')
def menu_item(kit):
    """One action in a menu. Destructive actions come last, after a line."""
    def make(tone, state):
        danger, off = tone == 'Danger', state == 'Disabled'
        # A menu lies on the overlay colour, which equals fill/neutral in dark mode.
        fill = {'Hover': 'danger/subtle' if danger else 'fill/neutral-hover', 'Pressed': 'danger/fill' if danger else 'selected/fill'}.get(state)
        solid = danger and state == 'Pressed'
        ink = 'text/disabled' if off else 'danger/on-fill' if solid else 'danger/text' if danger else 'text/primary'
        # Each tone has its own text property: a variant cannot change the default text of a shared one.
        title = 'Danger label' if danger else 'Label'
        short = shown(kit.text(kit.words['menu.key'], 'body/sm', 'text/disabled' if off else 'text/secondary', name='Shortcut', link='Shortcut'), 'Show shortcut')
        return row('', kit.icon('trash' if danger else 'edit', 20, 'Disabled' if off else 'On danger' if solid else 'Danger' if danger else 'Default', show='Show icon', **({} if danger else {'link': 'Icon'})),
                   kit.text(kit.words['menu.danger' if danger else 'menu.item'], 'body/md', ink, name='Label', link=title, w='fill', maxLines=1), short,
                   gap=kit.d(12), padding=[0, kit.d(12)], size=[224, 40 if kit.surface != 'mobile' else 48], radius=kit.d('radius/4'), **({'fill': kit.c(fill)} if fill else {}), **(kit.focus() if state == 'Focus' else {}))
    kit.variants('menu-item', {'Tone': ('Default', 'Danger'), 'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Disabled')},
                 [('Label', 'TEXT', kit.words['menu.item']), ('Danger label', 'TEXT', kit.words['menu.danger']), ('Show icon', 'BOOLEAN', True), ('Icon', 'INSTANCE_SWAP', 'icon/edit'), ('Shortcut', 'TEXT', kit.words['menu.key']), ('Show shortcut', 'BOOLEAN', False)], make,
                 alias=lambda tone, state: {'Label': 'Danger label'} if tone == 'Danger' else {})
