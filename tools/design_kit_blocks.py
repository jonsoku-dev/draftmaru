"""Assembled components: controls with all their parts, and the pieces of content that screens repeat.

Parts that a screen has to fill in are properties of the component itself, because a nested instance can only be changed
by selecting it. Buttons inside are exposed, so they can be changed from the parent.
"""
from __future__ import annotations

import re

from design_kit_controls import HEIGHT, _box, _field, segment_look, shown
from design_kit_core import col, family, frame, row
from design_kit_surfaces import line, link

STATES = ('Default', 'Hover', 'Focus', 'Selected', 'Disabled')
SPOTS = ('First', 'Second', 'Third', 'Fourth', 'Fifth')
MARK = 'M 0 0 L 20 0 C 20 7 16 11 13 11 L 13 14 L 7 14 L 7 11 C 4 11 0 7 0 0 Z'


def mark(kit, size=20, role='brand/mark'):
    """Sign of the brand: a bowl resting on its foot, or the image and outline the content names."""
    if kit.sign and 'image' in kit.sign:
        return {'type': 'RECTANGLE', 'name': 'Mark', 'size': [size, size], 'fill': {'fit': 'FIT', **kit.sign}}
    path = (kit.sign or {}).get('path', MARK)
    k = size / 20
    return {'type': 'VECTOR', 'name': 'Mark', 'vectorPaths': [{'windingRule': 'NONZERO', 'data': ' '.join(part if part.isalpha() else f'{float(part) * k:g}' for part in path.split())}], 'fill': kit.c(role), 'strokes': []}


@family('wordmark', 'Word mark', cell=240, group='Brand')
def wordmark(kit):
    """The name of the brand with its sign, in one face everywhere: navigation, footer, sign-in and receipts."""
    def make(size, tone):
        ink = {'Default': 'text/primary', 'Inverse': 'band/on-fill'}[tone]
        # A long name takes two lines instead of pushing the navigation away.
        name = kit.text(kit.words['brand'], 'brand/md', ink, name='Name', maxWidth=240)
        return row('', mark(kit, 24 if size == 'Large' else 20, 'brand/mark' if tone == 'Default' else ink), name, gap=kit.d(8), minHeight=32)
    kit.variants('wordmark', {'Size': ('Medium', 'Large'), 'Tone': ('Default', 'Inverse')}, [], make, only=lambda size, tone: size == 'Medium' or tone == 'Default')


# Assembled controls -----------------------------------------------------------------------------------

@family('segmented', 'Segmented control', cell=336, group='Choices')
def segmented(kit):
    """Two to four views of the same content; the change is immediate. With more options use a select."""
    names = kit.words['segments']

    def make(size, selected):
        items = []
        for at, name in enumerate(names):
            look, ink = segment_look(kit, 'Selected' if SPOTS[at] == selected else 'Default')
            item = row(f'Item {at + 1}', kit.text(name, 'label/md', ink, name='Label', link=f'Label {at + 1}'), gap=0, justify='center', padding=[0, kit.d(12)], h=40 if size == 'Large' else 32, minWidth=56, radius=kit.d('radius/4') if kit.px('radius/control') < 20 else kit.d('radius/full'), **look)
            items.append(link(item, 'visible', f'Show item {at + 1}') if at > 1 else item)
        return row('', *items, gap=kit.d(2), padding=kit.d(2), radius=kit.d('radius/control') if kit.px('radius/control') > 6 else kit.d('radius/6'), fill=kit.c('fill/neutral'))
    kit.variants('segmented', {'Size': ('Medium', 'Large'), 'Selected': SPOTS[:4]}, [*((f'Label {at + 1}', 'TEXT', name) for at, name in enumerate(names)), ('Show item 3', 'BOOLEAN', True), ('Show item 4', 'BOOLEAN', False)], make, columns=2, sample=lambda size, selected: {'Show item 4': selected == 'Fourth'})


@family('tabs', 'Tabs', cell=560, group='Navigation')
def tabs(kit):
    """Parts of one page, side by side. On a phone the row runs off the edge, so people see that it scrolls."""
    names = kit.words['tabs']

    def make(size, selected):
        items = []
        for at, name in enumerate(names):
            chosen = SPOTS[at] == selected
            count = shown(kit.text(kit.words['count'], 'label/sm', 'text/secondary', name='Count', link=f'Count {at + 1}'), f'Show count {at + 1}')
            item = row(f'Tab {at + 1}', kit.text(name, 'label/md', 'text/primary' if chosen else 'text/secondary', name='Label', link=f'Label {at + 1}'), count, gap=kit.d(6), h=48 if size == 'Large' else 40,
                       **({'stroke': {'color': kit.c('selected/edge'), 'width': [0, 0, 2, 0], 'align': 'inside'}} if chosen else {}))
            items.append(link(item, 'visible', f'Show tab {at + 1}') if at > 1 else item)
        return row('', *items, gap=kit.d(24), align='end', w=544, stroke={'color': kit.c('border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'}, clipsContent=True, overflowDirection='HORIZONTAL')
    kit.variants('tabs', {'Size': ('Medium', 'Large'), 'Selected': SPOTS}, [row for at, name in enumerate(names) for row in ((f'Label {at + 1}', 'TEXT', name), (f'Count {at + 1}', 'TEXT', kit.words['count']), (f'Show count {at + 1}', 'BOOLEAN', False),
                                                                                                                           *([(f'Show tab {at + 1}', 'BOOLEAN', True)] if at > 1 else []))], make, columns=1,
                 only=lambda size, selected: size == kit.size)


@family('radio-group', 'Radio group', cell=344, group='Choices')
def radio_group(kit):
    """A question with two to five answers. Every radio inside is exposed."""
    w = kit.words

    def make(state):
        wrong = state == 'Error'
        # The message says what is wrong; red descriptions would say it five times.
        rows = [{**kit.use('radio', {'Label': label, 'Description': note}, name_as=label, w='fill', Selected='On' if at == 0 and not wrong else 'Off', State='Disabled' if state == 'Disabled' else 'Default'), 'isExposedInstance': True} for at, (label, note) in enumerate(w['answers'])]
        return col('', kit.text(w['question'], 'body/md-strong', 'text/disabled' if state == 'Disabled' else 'text/primary', name='Question', link='Question', w='fill'), col('Answers', *rows, gap=kit.d(12), w='fill'),
                   row('Message', kit.icon('alert', 16, 'Danger', name='Error icon'), kit.text(w['question.error'], 'body/sm', 'danger/text', name='Text', link='Error text', w='fill'), gap=kit.d(4), w='fill') if wrong else None, gap=kit.d(12), w=320)
    kit.variants('radio-group', {'State': ('Default', 'Error', 'Disabled')}, [('Question', 'TEXT', w['question']), ('Error text', 'TEXT', w['question.error'])], make)


def _calendar(kit, first, days, chosen, today, marked, width=7 * 44):
    """Rows of one month from exposed calendar days."""
    names = kit.words['week']
    numbers = [None] * first + list(range(1, days + 1))
    numbers += [None] * (-len(numbers) % 7)
    weeks = [row('Weekdays', *(kit.text(name, 'body/sm', 'text/secondary', w=44, textAlignHorizontal='CENTER') for name in names), gap=0)]
    for at in range(0, len(numbers), 7):
        part = numbers[at:at + 7]
        lead = next((place for place, number in enumerate(part) if number), 0)
        week = row('Week', *({**kit.use('day', {'Day': str(number), 'Show mark': number in marked and number != chosen}, name_as=str(number), State='Selected' if number == chosen else 'Today' if number == today else 'Default'), 'isExposedInstance': True} for number in part if number), gap=0)
        # The first week starts at its weekday through padding, not through empty cells.
        week['padding'] = [0, 0, 0, 44 * lead]
        weeks.append(week)
    return col('Month', *weeks, gap=kit.d(2), w=width)


@family('date-picker', 'Date picker', cell=360, group='Fields')
def date_picker(kit):
    """The date field with its calendar open. Days with a mark have classes; people can also type the date."""
    w = kit.words

    def make():
        head = row('Head', kit.text(w['month'], 'heading/sm', name='Month', link='Month', w='fill'), *({**kit.use('icon-button', {'Icon': f'icon/chevron-{way}'}, name_as=name, Size='Small'), 'isExposedInstance': True} for way, name in (('left', 'Previous month'), ('right', 'Next month'))), gap=kit.d(4), w='fill')
        panel = col('Calendar', head, _calendar(kit, 6, 31, 14, 12, (17, 19, 21, 24, 26, 28)), gap=kit.d(12), padding=kit.d(16), radius=kit.d('radius/card'), fill=kit.c('bg/overlay'), effectStyle='craft.e/lg')
        return col('', {**kit.use('date-field', {'Value': w['date.value'], 'Show helper': False}, w='fill', Filled='On', State='Open'), 'isExposedInstance': True}, panel, gap=kit.d(4), w=340)
    kit.component('date-picker', [('Month', 'TEXT', w['month'])], make)


@family('combobox', 'Combobox', cell=304, group='Fields')
def combobox(kit):
    """A field that filters its list while people type. The list says when nothing matches and offers a way on."""
    w = kit.words

    def make(state):
        field = _field(kit, 'Focus', (w['select'], w['combo.value'], w['helper.select'], ''), [kit.icon('search', 20, 'Muted'), kit.text(w['combo.value'], 'body/md', name='Value', link='Value', w='fill', maxLines=1)], height=HEIGHT[kit.size])
        del field['children'][2], field['children'][0]['children'][0]['_link'], field['children'][0]['_link'], field['children'][0]['children'][1]['_link']
        field['children'][0]['children'] = field['children'][0]['children'][:1]
        option = lambda at, name, note, on: row(f'Option {at + 1}', col('Words', kit.text(name, 'body/md-strong' if on else 'body/md', name='Name', link=f'Option {at + 1}', w='fill', maxLines=1), kit.text(note, 'body/sm', 'text/secondary', w='fill', maxLines=1), gap=0, w='fill'),
                                                kit.icon('check', 20, 'Selected') if on else None, gap=kit.d(8), padding=[kit.d(8), kit.d(12)], w='fill', radius=kit.d('radius/4'), **({'fill': kit.c('fill/neutral-hover')} if at == 0 else {}))
        body = [option(at, name, note, at == 1) for at, (name, note) in enumerate(w['combo.options'])] if state == 'Open' else [col('Nothing', kit.text(w['combo.none'], 'body/md', name='Message', w='fill'), kit.text(w['combo.add'], 'label/md', 'accent/text', name='Action', w='fill'), gap=kit.d(8), padding=kit.d(12), w='fill')]
        return col('', {**field, 'name': 'Field', 'w': 'fill'}, col('List', *body, gap=kit.d(2), padding=kit.d(4), w='fill', radius=kit.d('radius/card'), fill=kit.c('bg/overlay'), effectStyle='craft.e/lg'), gap=kit.d(4), w=280)
    kit.variants('combobox', {'State': ('Open', 'No match')}, [('Value', 'TEXT', w['combo.value']), *((f'Option {at + 1}', 'TEXT', name) for at, (name, _) in enumerate(w['combo.options']))], make)


@family('accordion', 'Accordion item', cell=424, group='Data display')
def accordion(kit):
    """A question that opens to its answer. Items stack without a gap; several can be open at once."""
    w = kit.words

    def make(open, state):
        ink = 'text/disabled' if state == 'Disabled' else 'text/primary'
        head = row('Head', kit.text(w['faq'], 'body/md-strong', ink, name='Title', link='Title', w='fill'), kit.icon('minus' if open == 'On' else 'plus', 20, 'Disabled' if state == 'Disabled' else 'Default', name='Sign'), gap=kit.d(16), align='start', w='fill')
        text = kit.text(w['faq.text'], 'body/md', 'text/secondary', name='Text', link='Text', w='fill') if open == 'On' else None
        look = kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c('border/default'), 'width': [0, 0, 1, 0], 'align': 'inside'}}
        return col('', head, text, gap=kit.d(8), padding=[kit.d(16), kit.d(12)], w=400, **({'fill': kit.c('fill/hover')} if state == 'Hover' else {}), **look)
    kit.variants('accordion', {'Open': ('Off', 'On'), 'State': ('Default', 'Hover', 'Focus', 'Disabled')}, [('Title', 'TEXT', w['faq']), ('Text', 'TEXT', w['faq.text'])], make, columns=2, only=lambda open, state: open == 'Off' or state != 'Disabled')


@family('drawer', 'Drawer', cell=424, group='Overlays')
def drawer(kit):
    """Details or a short form next to the page, from the right edge. The page behind it stays readable."""
    w = kit.words
    kit.component('drawer', [('Title', 'TEXT', w['sheet.title']), ('Body', 'TEXT', w['sheet.text'])], lambda: col('',
        row('Head', kit.text(w['sheet.title'], 'heading/md', name='Title', link='Title', w='fill'), kit.use('icon-button', {'Icon': 'icon/close'}, name_as='Close'), gap=kit.d(12), padding=[kit.d(16), kit.d(16), kit.d(16), kit.d(24)], w='fill', stroke={'color': kit.c('border/default'), 'width': [0, 0, 1, 0], 'align': 'inside'}),
        col('Content', kit.text(w['sheet.text'], 'body/md', 'text/secondary', name='Body', link='Body', w='fill'), *({**kit.use(name, {'Show helper': False}, w='fill', Filled=filled), 'isExposedInstance': True} for name, filled in (('select', 'On'), ('date-field', 'Off'))), gap=kit.d(20), padding=kit.d(24), w='fill', h='fill'),
        row('Actions', kit.button(w['cancel'], 'Secondary', w='fill', isExposedInstance=True), kit.button(w['sheet.action'], w='fill', isExposedInstance=True), gap=kit.d(8), padding=[kit.d(16), kit.d(24)], w='fill', stroke={'color': kit.c('border/default'), 'width': [1, 0, 0, 0], 'align': 'inside'}),
        gap=0, size=[400, 560], fill=kit.c('bg/overlay'), effectStyle='craft.e/xl'))


@family('steps', 'Progress steps', cell=536, group='Navigation')
def steps(kit):
    """Where people are in a task of two to four steps. Done steps have a check and can be opened again. Where the line is too long, only the current step keeps its label."""
    names = kit.words['steps']

    def make(current):
        now, parts = SPOTS.index(current), []
        for at, name in enumerate(names):
            done, here = at < now, at == now
            look = {'fill': kit.c('selected/solid')} if done or here else {'stroke': {'color': kit.c('border/control'), 'width': 1, 'align': 'inside'}}
            sign = kit.icon('check', 16, 'On selected', name='Done') if done else kit.text(str(at + 1), 'label/sm', 'selected/on-solid' if here else 'text/secondary', name='Number')
            step = row(f'Step {at + 1}', row('Sign', sign, gap=0, justify='center', size=[24, 24], radius=kit.d('radius/full'), **look),
                       kit.text(name, 'body/md-strong' if here else 'body/md', 'text/primary' if done or here else 'text/secondary', name='Label', link=f'Step {at + 1}'), gap=kit.d(8))
            if not here:
                link(step['children'][1], 'visible', 'Show other labels')
            # A step up to the current one is always there: a task of three steps has no fourth to stand on.
            free = at > 1 and at > now
            rule = frame('Line', w=24, h=1, fill=kit.c('border/control')) if at else None
            parts += [link(rule, 'visible', f'Show step {at + 1}') if free else rule, link(step, 'visible', f'Show step {at + 1}') if free else step]
        return row('', *parts, gap=kit.d(8))
    kit.variants('steps', {'Current': SPOTS[:4]}, [*((f'Step {at + 1}', 'TEXT', name) for at, name in enumerate(names)), ('Show step 3', 'BOOLEAN', True), ('Show step 4', 'BOOLEAN', False), ('Show other labels', 'BOOLEAN', True)], make, columns=1)


@family('stepper', 'Quantity stepper', cell=168, group='Fields')
def stepper(kit):
    """A small number changed one by one. The minus stops at the lowest value."""
    def make(size, state):
        side = 48 if size == 'Large' else 40
        off = state == 'Disabled'
        sign = lambda name, glyph, dead: row(name, kit.icon(glyph, 16, 'Disabled' if dead else 'Default'), gap=0, justify='center', size=[side, side - 2])
        look = kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c('border/subtle' if off else 'border/control'), 'width': 1, 'align': 'inside'}}
        return row('', sign('Less', 'minus', off or state == 'Lowest'), kit.text('1', 'label/md', 'text/disabled' if off else 'text/primary', name='Value', link='Value', w=28, textAlignHorizontal='CENTER'), sign('More', 'plus', off), gap=0, h=side, radius=kit.d('radius/control'), fill=kit.c('fill/disabled' if off else 'bg/surface'), **look)
    kit.variants('stepper', {'Size': ('Medium', 'Large'), 'State': ('Default', 'Focus', 'Lowest', 'Disabled')}, [('Value', 'TEXT', '1')], make, columns=4)


@family('slider', 'Slider', cell=304, group='Fields')
def slider(kit):
    """A value on a scale where the exact number matters little. The value is written out next to the label."""
    def make(level, state):
        share, off = int(level) / 100, state == 'Disabled'
        whole, title = 280, {'0': 'Lowest value', '50': 'Value', '100': 'Highest value'}[level]
        ring = {'color': kit.c('border/default' if off else 'text/secondary' if state in ('Hover', 'Pressed') else 'border/control'), 'width': 1, 'align': 'inside'}
        knob = {'effectStyle': f'craft.e/{"md" if state == "Pressed" else "sm"}'} if not off else {}
        track = frame('Scale', frame('Rest', x=0, y=10, size=[whole, 4], radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover')), frame('Done', x=0, y=10, size=[max(1, whole * share), 4], radius=kit.d('radius/full'), fill=kit.c('text/disabled' if off else 'accent/mark')) if share else None,
                      frame('Knob', x=(whole - 24) * share, y=0, size=[24, 24], radius=kit.d('radius/full'), fill=kit.c('fill/disabled' if off else 'fill/hover' if state == 'Pressed' else 'control/thumb'), **(kit.focus() if state == 'Focus' else {'stroke': ring}), **knob), size=[whole, 24])
        ink = 'text/disabled' if off else 'text/primary'
        return col('', row('Head', kit.text(kit.words['slider'], 'label/md', ink, name='Label', link='Label', w='fill'), kit.text(f'{level}%', 'body/md', ink, name='Value', link=title), gap=kit.d(8), w='fill'), track, gap=kit.d(8), w=whole)
    kit.variants('slider', {'Level': ('0', '50', '100'), 'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Disabled')}, [('Label', 'TEXT', kit.words['slider']), ('Lowest value', 'TEXT', '0%'), ('Value', 'TEXT', '50%'), ('Highest value', 'TEXT', '100%')], make,
                 alias=lambda level, state: {'Value': {'0': 'Lowest value', '50': 'Value', '100': 'Highest value'}[level]})


@family('upload', 'File upload', cell=360, group='Fields')
def upload(kit):
    """Files by drag or by choice. Limits stand in the box before anybody fails on them."""
    w = kit.words

    def make(state):
        off, wrong, over = state == 'Disabled', state == 'Error', state == 'Drag over'
        if state in ('Uploading', 'Done', 'Error'):
            share = {'Uploading': .6, 'Done': 1, 'Error': .3}[state]
            note = {'Uploading': w['upload.busy'], 'Done': w['upload.done'], 'Error': w['upload.error']}[state]
            bar = row('Track', frame('Bar', w=round(248 * share), h=4, radius=kit.d('radius/full'), fill=kit.c('accent/mark')), gap=0, w='fill', h=4, radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover'), clipsContent=True) if state == 'Uploading' else None
            return row('', kit.icon('alert' if wrong else 'check-circle' if state == 'Done' else 'file', 24, 'Danger' if wrong else 'Success' if state == 'Done' else 'Muted'), col('File', kit.text('kiln-2-log.csv', 'body/md-strong', name='Name', link='File name', w='fill', maxLines=1), bar, kit.text(note, 'body/sm', 'danger/text' if wrong else 'text/secondary', name='Note', w='fill'), gap=kit.d(4), w='fill'),
                       kit.icon('refresh' if wrong else 'close', 20, name='Retry' if wrong else 'Remove'), gap=kit.d(12), padding=kit.d(16), w=336, radius=min(kit.px('radius/card'), 16), fill=kit.c('danger/subtle' if wrong else 'bg/surface'), stroke={'color': kit.c('danger/fill' if wrong else 'border/default'), 'width': 1, 'align': 'inside'})
        ink = 'text/disabled' if off else 'text/primary'
        edge = {'color': kit.c('border/focus' if over or state == 'Focus' else 'border/default' if off else 'border/control'), 'width': 2 if over or state == 'Focus' else 1, 'align': 'inside'}
        return col('', kit.icon('upload', 24, 'Disabled' if off else 'Selected' if over else 'Muted'), col('Words', kit.text(w['upload'], 'body/md-strong', ink, name='Title', link='Title', w='fill', textAlignHorizontal='CENTER'), kit.text(w['upload.note'], 'body/sm', 'text/disabled' if off else 'text/secondary', name='Limits', link='Limits', w='fill', textAlignHorizontal='CENTER'), gap=kit.d(2), w='fill'),
                   gap=kit.d(8), align='center', justify='center', padding=[kit.d(24), kit.d(16)], w=336, radius=min(kit.px('radius/card'), 16), fill=kit.c('fill/disabled' if off else 'selected/fill' if over else 'bg/surface'), stroke=edge, **({} if state == 'Focus' else {'dashPattern': [4, 4]}))
    kit.variants('upload', {'State': ('Default', 'Focus', 'Drag over', 'Uploading', 'Done', 'Error', 'Disabled')}, [('Title', 'TEXT', w['upload']), ('Limits', 'TEXT', w['upload.note']), ('File name', 'TEXT', 'kiln-2-log.csv')], make, columns=2)


@family('table', 'Table', cell=800, group='Data display')
def table(kit):
    """Header and rows from table cells. Names take the room that is left, dates and numbers only what they need. Every cell is exposed."""
    w = kit.words

    def make():
        cell = lambda name, values, width, **axes: {**kit.use(name, values, w=width, **axes), 'isExposedInstance': True}
        wide = [kit.fit([name, *(entry[place] for entry in w['table.rows'])]) for name, place in zip(w['table.head'], (2, 3, 4))]
        head = row('Header', cell('table-header', {'Label': w['th']}, 'fill'), *(cell('table-header', {'Label': name}, size, Align='Right' if at == 2 else 'Left') for at, (name, size) in enumerate(zip(w['table.head'], wide))), gap=0, w='fill')
        rows = [row(f'Row {at + 1}', cell('table-cell', {'Text': item, 'Detail': number}, 'fill', Type='Title', State=state), cell('table-cell', {'Text': who}, wide[0], State=state), cell('table-cell', {'Text': day}, wide[1], Type='Muted', State=state), cell('table-cell', {'Text': total}, wide[2], Type='Number', State=state), gap=0, w='fill')
                for at, ((number, item, who, day, total), state) in enumerate(zip(w['table.rows'], ('Default', 'Selected', 'Hover', 'Default')))]
        return col('', head, *rows, gap=0, w=720, radius=kit.d('radius/card'), fill=kit.c('bg/surface'), stroke={'color': kit.c('border/subtle'), 'width': 1, 'align': 'inside'}, clipsContent=True)
    kit.component('table', [], make)


# Pieces of content ------------------------------------------------------------------------------------

def _pressed(kit, state, radius='radius/card', chosen=False):
    """Look of a whole card or tile that people press: border, fill and ring per state. One that is full is empty of colour, not grey: it cannot be pressed, but it is no hole either."""
    if chosen and state != 'Disabled':
        look = {'fill': kit.c('selected/fill'), **(kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c('selected/edge'), 'width': 2, 'align': 'inside'}})}
        return {'radius': min(kit.px(radius), 20), **look, **({'effectStyle': 'craft.e/sm'} if state == 'Hover' else {})}
    fill = {'Selected': 'selected/fill', 'Disabled': 'fill/disabled', 'Hover': 'fill/hover'}.get(state, 'bg/surface')
    edge = kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c({'Selected': 'selected/edge', 'Hover': 'border/control', 'Disabled': 'border/subtle', 'Full': 'border/subtle'}.get(state, 'border/default')), 'width': 2 if state == 'Selected' else 1, 'align': 'inside'}}
    return {'radius': min(kit.px(radius), 20), 'fill': kit.c(fill), **edge}


def _inks(state):
    return ('text/tertiary', 'text/tertiary') if state in ('Disabled', 'Full', 'Sold out') else ('text/primary', 'text/secondary')


@family('status', 'Order status', cell=144, group='Data display')
def status(kit):
    """The states an order can have, each with one word. Colour is kept for the two that need somebody: green is ready to go, red is a problem. Rows take it through their Status property. The outlined type is for selected rows."""
    def make(type, status):
        label, tone = kit.statuses[status]
        return row('', {**kit.use('badge', {'Label': label}, name_as='Badge', Tone=tone, Emphasis='Outline' if type == 'On colour' else 'Subtle'), 'isExposedInstance': True}, gap=0)
    kit.variants('status', {'Type': ('Plain', 'On colour'), 'Status': [name.capitalize() for name in kit.statuses]}, [], lambda type, status: make(type, next(name for name in kit.statuses if name.capitalize() == status)))


@family('time-slot', 'Time slot', cell=304, group='Content')
def time_slot(kit):
    """One time that can be booked. Full times stay visible, so people see the pattern of the week."""
    time, name, seats = kit.words['slot']

    def make(state):
        ink, quiet = _inks(state)
        return row('', kit.text(time, 'body/md-strong', ink, name='Time', link='Time', w=max(48, kit.wide('00:00', 'body/md-strong') + 8)), col('Words', kit.text(name, 'body/md-strong', ink, name='Name', link='Name', w='fill'), kit.text(seats, 'body/sm', quiet, name='Seats', link='Seats', w='fill'), gap=kit.d(2), w='fill'),
                   kit.icon('check', 20, 'Selected', name='Check') if state == 'Selected' else None, gap=kit.d(12), padding=[kit.d(12), kit.d(16)], w=288, minHeight=64, **_pressed(kit, state, 'radius/control'))
    kit.variants('time-slot', {'State': (*STATES[:4], 'Full')}, [('Time', 'TEXT', time), ('Name', 'TEXT', name), ('Seats', 'TEXT', seats)], make, columns=3)


def _slot(kit, field='Picture', **props):
    """Place for a picture component."""
    from design_pattern_art import blank
    return {'type': 'INSTANCE', 'name': 'Picture', 'component': blank(kit), '_link': {'mainComponent': field}, **props}


def _example(kit, shape, glaze, high):
    """A drawn piece for the documentation; the component itself starts with an empty picture."""
    from design_pattern_art import component
    return component(kit, {'name': kit.words['card.title'], 'shape': shape, 'glaze': glaze}, high)


@family('choice-tile', 'Choice tile', cell=374, group='Content')
def choice_tile(kit):
    """An option with a picture, chosen by pressing anywhere on it. The check box says that more than one can be chosen."""
    title, note = kit.words['choice']

    def make(layout, selected, state):
        ink, quiet = _inks(state)
        on, off = selected == 'On', state == 'Disabled'
        box = _box(kit, 'Disabled' if off else 'Default', on, 'radius/4', kit.icon('check', 16, 'Disabled' if off else 'On check', name='Mark') if on else None)
        words = col('Words', kit.text(title, 'body/md-strong', ink, name='Title', link='Title', w='fill'), kit.text(note, 'body/sm', quiet, name='Note', link='Note', w='fill'), gap=kit.d(2), w='fill')
        look = _pressed(kit, state, chosen=on)
        if layout == 'Row':
            return row('', _slot(kit, size=[72, 72], radius=kit.d('radius/4')), words, box, gap=kit.d(12), padding=[kit.d(8), kit.d(16), kit.d(8), kit.d(8)], w=350, **look)
        return col('', _slot(kit, w='fill', h=152), row('Choice', words, box, gap=kit.d(12), align='start', padding=kit.d(16), w='fill'), gap=0, w=280, **{**look, 'clipsContent': True})
    kit.variants('choice-tile', {'Layout': ('Card', 'Row'), 'Selected': ('Off', 'On'), 'State': ('Default', 'Hover', 'Focus', 'Disabled')}, [('Picture', 'INSTANCE_SWAP', 'picture/blank'), ('Title', 'TEXT', title), ('Note', 'TEXT', note)], make,
                 sample=lambda layout, selected, state: {'Picture': _example(kit, 'bowl', 'celadon', 72 if layout == 'Row' else 152)})


@family('option', 'Priced option', cell=360, group='Content')
def option(kit):
    """One of a few ways that exclude each other, with its price: delivery, plan or payment."""
    title, note, price = kit.words['option']

    def make(selected, state):
        ink, quiet = _inks(state)
        on = selected == 'On'
        dot = {'type': 'ELLIPSE', 'name': 'Dot', 'size': [8, 8], 'fill': kit.c('text/disabled' if state == 'Disabled' else 'check/on-fill')} if on else None
        control = col('Control area', _box(kit, 'Disabled' if state == 'Disabled' else 'Default', on, 'radius/full', dot), gap=0, justify='center', h=kit.line('body/md'))
        return row('', control, col('Words', kit.text(title, 'body/md-strong', ink, name='Title', link='Title', w='fill'), kit.text(note, 'body/sm', quiet, name='Note', link='Note', w='fill'), gap=kit.d(2), w='fill'), kit.text(price, 'body/md-strong', ink, name='Price', link='Price'),
                   gap=kit.d(12), align='start', padding=kit.d(16), w=336, **_pressed(kit, state, 'radius/control', chosen=on))
    kit.variants('option', {'Selected': ('Off', 'On'), 'State': ('Default', 'Hover', 'Focus', 'Disabled')}, [('Title', 'TEXT', title), ('Note', 'TEXT', note), ('Price', 'TEXT', price)], make, columns=2)


@family('product-card', 'Product card', cell=264, group='Content')
def product_card(kit):
    """A piece in the shop. The picture carries it, so there is no box around it; the heart saves it for later."""
    w = kit.words
    high = {'Small': 176, 'Medium': 240, 'Large': 280}

    def make(size, state):
        ink, quiet = _inks(state)
        narrow = size == 'Small'
        busy = lambda width, line: row('Text line', frame('Bar', w=width, h=12, radius=kit.d('radius/4'), fill=kit.c('fill/neutral')), gap=0, h=line)
        curve = min(kit.px('radius/card'), 12)
        if state == 'Loading':
            return col('', frame('Picture', w='fill', h=high[size], radius=curve, fill=kit.c('fill/neutral')), col('Words', busy(120, kit.line('body/md')), busy(80, kit.line('body/sm')), *([busy(64, kit.line('body/md'))] if narrow else []), gap=kit.d(2), w='fill'), gap=kit.d(12), w=240)
        # The disc is small, the target around it is not.
        disc = row('Disc', kit.icon('heart', 16, name='Heart'), gap=0, justify='center', size=[32, 32], radius=kit.d('radius/full'), fill=kit.c('bg/surface'))
        heart = link(row('Save', disc, gap=0, justify='center', size=[44, 44], layoutPositioning='ABSOLUTE', x=240 - 46, y=2, constraints={'horizontal': 'MAX', 'vertical': 'MIN'}), 'visible', 'Show save')
        look = {'radius': curve, 'clipsContent': True, **(kit.focus() if state == 'Focus' else {})}
        picture = col('Picture area', _slot(kit, w='fill', h='fill', **({'opacity': .5} if state == 'Sold out' else {})), heart, gap=0, w='fill', h=high[size], **look)
        name, price = kit.text(w['card.title'], 'body/md-strong', 'accent/text' if state == 'Hover' else ink, name='Name', link='Name', w='fill', maxLines=2), kit.text(w['card.meta'], 'body/md', ink, name='Price', link='Price')
        note = kit.text(w['sold'] if state == 'Sold out' else w['maker'], 'body/sm', quiet, name='Note', link='Sold out note' if state == 'Sold out' else 'Note', w='fill', maxLines=1)
        # Two columns on a phone leave no room for name and price side by side.
        words = col('Words', name, note, price, gap=kit.d(2), w='fill') if narrow else col('Words', row('Head', name, price, gap=kit.d(8), align='start', w='fill'), note, gap=kit.d(2), w='fill')
        link(price, 'visible', 'Show price')
        return col('', picture, words, gap=kit.d(12), w=240)
    kit.variants('product-card', {'Size': tuple(high), 'State': ('Default', 'Hover', 'Focus', 'Sold out', 'Loading')},
                 [('Picture', 'INSTANCE_SWAP', 'picture/blank'), ('Name', 'TEXT', w['card.title']), ('Price', 'TEXT', w['card.meta']), ('Note', 'TEXT', w['maker']), ('Sold out note', 'TEXT', w['sold']), ('Show price', 'BOOLEAN', True), ('Show save', 'BOOLEAN', False)], make, columns=5,
                 sample=lambda size, state: {} if state == 'Loading' else {'Picture': _example(kit, 'jar', 'porcelain', high[size]), 'Show save': True})


@family('order-row', 'Order row', cell=376, group='Content')
def order_row(kit):
    """An order in a list or on a phone: what, for whom, how much, how far. In a narrow list the status moves under the name."""
    w = kit.words
    number, item, who, day, total = w['table.rows'][0]

    def make(width, state):
        ink, quiet = _inks(state)
        fill = {'Hover': 'fill/hover', 'Selected': 'selected/fill'}.get(state)
        badge = {'type': 'INSTANCE', 'name': 'Status', 'component': kit.path('status', {'Type': 'On colour' if state == 'Selected' else 'Plain', 'Status': next(iter(kit.statuses)).capitalize()}), '_link': {'mainComponent': 'Status on colour' if state == 'Selected' else 'Status'}}
        name, detail, sum_ = kit.text(item, 'body/md-strong', ink, name='Item', link='Item', w='fill', maxLines=1), kit.text(f'{number}, {who}', 'body/sm', quiet, name='Detail', link='Detail', w='fill', maxLines=1), kit.text(total, 'body/md-strong', ink, name='Total', link='Total')
        date = kit.text(day, 'body/sm', quiet, name='Date', link='Date')
        if width == 'Narrow':
            body = [col('Words', row('Head', name, sum_, gap=kit.d(12), align='baseline', w='fill'), detail, row('State', badge, date, gap=kit.d(8)), gap=kit.d(4), w='fill')]
        else:
            body = [col('Words', name, detail, gap=kit.d(2), w='fill'), date, badge, sum_]
        ring = {**kit.focus(), 'radius': kit.d('radius/4')} if state == 'Focus' else {'stroke': {'color': kit.c('border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'}}
        return row('', *body, gap=kit.d(16), padding=[kit.d(12), kit.d(20 if kit.size == 'Large' else 16)], w=360, minHeight=64, **({'fill': kit.c(fill)} if fill else {}), **ring)
    kit.need('status')
    first = next(iter(kit.statuses)).capitalize()
    kit.variants('order-row', {'Width': ('Narrow', 'Wide'), 'State': ('Default', 'Hover', 'Focus', 'Selected')},
                 [('Item', 'TEXT', item), ('Detail', 'TEXT', f'{number}, {who}'), ('Date', 'TEXT', day), ('Total', 'TEXT', total), ('Status', 'INSTANCE_SWAP', kit.path('status', {'Type': 'Plain', 'Status': first})), ('Status on colour', 'INSTANCE_SWAP', kit.path('status', {'Type': 'On colour', 'Status': first}))], make, columns=2,
                 alias=lambda width, state: {'Status': 'Status on colour'} if state == 'Selected' else {})


@family('thread-row', 'Conversation row', cell=344, group='Content')
def thread_row(kit):
    """One conversation in the inbox. New ones have weight and a dot; an open one is read, so it has neither."""
    who, initials, subject, text, when = kit.words['thread']

    def make(state):
        new = state == 'New'
        face = row('Avatar', kit.text(initials, 'label/sm', 'text/primary', name='Initials', link='Initials'), gap=0, justify='center', size=[40, 40], radius=kit.d('radius/full'), fill=kit.c('fill/neutral-hover'))
        words = col('Words', row('Head', kit.text(who, 'body/md-strong', name='Name', link='Name', w='fill', maxLines=1), kit.text(when, 'body/sm', 'text/secondary', name='Time', link='Time'), gap=kit.d(8), align='baseline', w='fill'),
                    row('Topic', kit.text(subject, 'body/md-strong' if new else 'body/md', name='Subject', link='Subject', w='fill', maxLines=1), frame('Unread', size=[8, 8], radius=kit.d('radius/full'), fill=kit.c('accent/mark')) if new else None, gap=kit.d(8), w='fill'),
                    kit.text(text, 'body/sm', 'text/secondary', name='Text', link='Text', w='fill', maxLines=1), gap=kit.d(2), w='fill')
        fill = {'Hover': 'fill/hover', 'Selected': 'selected/fill'}.get(state)
        ring = {**kit.focus(), 'radius': kit.d('radius/4')} if state == 'Focus' else {'stroke': {'color': kit.c('border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'}}
        return row('', face, words, gap=kit.d(12), align='start', padding=[kit.d(12), kit.d(20 if kit.size == 'Large' else 16)], w=320, **({'fill': kit.c(fill)} if fill else {}), **ring)
    kit.variants('thread-row', {'State': ('Default', 'New', 'Hover', 'Focus', 'Selected')}, [('Name', 'TEXT', who), ('Initials', 'TEXT', initials), ('Subject', 'TEXT', subject), ('Text', 'TEXT', text), ('Time', 'TEXT', when)], make, columns=3)


@family('chat-bubble', 'Message bubble', cell=456, group='Content')
def chat_bubble(kit):
    """One message. Own messages are solid and on the right. The bubble is as wide as its text, up to three quarters of the conversation."""
    w = kit.words

    def make(side, state):
        out, failed = side == 'Out', state == 'Failed'
        fill, ink = ('danger/subtle', 'text/primary') if failed else ('band/fill', 'band/on-fill') if out else ('fill/neutral', 'text/primary')
        small, big = kit.d('radius/4'), kit.d('radius/16')
        bubble = col('Bubble', kit.text(w['message'], 'body/md', ink, name='Text', link='Text', maxWidth=kit.chat - 32), gap=0, padding=[kit.d(8), kit.d(16)], radius=[big, big, small if out else big, big if out else small], fill=kit.c(fill))
        note = row('Note', kit.icon('alert', 16, 'Danger'), kit.text(w['message.failed'], 'body/sm', 'danger/text', name='Problem'), gap=kit.d(4)) if failed else kit.text(w['time'], 'body/sm', 'text/secondary', name='Time', link='Time')
        return col('', bubble, note, gap=kit.d(4), align='end' if out else 'start')
    kit.variants('chat-bubble', {'Side': ('In', 'Out'), 'State': ('Sent', 'Failed')}, [('Text', 'TEXT', w['message']), ('Time', 'TEXT', w['time'])], make, only=lambda side, state: side == 'Out' or state == 'Sent')


@family('composer', 'Message composer', cell=424, group='Content')
def composer(kit):
    """Where a reply is written. It grows with the text; sending is off while it is empty."""
    w = kit.words

    def make(state):
        size, off, wrong = 'Large' if kit.size == 'Large' else 'Small', state == 'Disabled', state == 'Error'
        edge = {'color': kit.c({'Typing': 'border/focus', 'Disabled': 'border/subtle', 'Error': 'danger/fill'}.get(state, 'border/control')), 'width': 2 if state in ('Typing', 'Error') else 1, 'align': 'inside'}
        look = {'w': 400, 'radius': min(kit.px('radius/card'), 16), 'fill': kit.c('fill/disabled' if off else 'bg/surface'), 'stroke': edge}
        picture = {**kit.use('icon-button', {'Icon': 'icon/image'}, name_as='Add a picture', Size=size, State='Disabled' if off or state == 'Sending' else 'Default'), 'isExposedInstance': True}
        if state == 'Empty':
            # At rest it is one line high and leaves the room to the conversation.
            return row('', picture, kit.text(w['write'], 'body/md', 'text/tertiary', name='Text', link='Hint', w='fill', maxLines=1), {**kit.use('icon-button', {'Icon': 'icon/send'}, name_as='Send', Size=size, State='Disabled'), 'isExposedInstance': True}, gap=kit.d(8), padding=kit.d(8), **look)
        send = {**kit.button(w['send'], size=size, trailing='send', state={'Disabled': 'Disabled', 'Sending': 'Loading'}.get(state, 'Default')), 'isExposedInstance': True}
        note = row('Problem', kit.icon('alert', 16, 'Danger'), kit.text(w['message.failed'], 'body/sm', 'danger/text', name='Text', link='Problem', w='fill'), gap=kit.d(4), w='fill') if wrong else None
        return col('', kit.text(w['message'], 'body/md', 'text/disabled' if off else 'text/secondary' if state == 'Sending' else 'text/primary', name='Text', link='Text', w='fill'), note,
                   row('Tools', picture, send, gap=kit.d(8), justify='between', w='fill'), gap=kit.d(12), padding=[kit.d(12), kit.d(12), kit.d(12), kit.d(16)], **look)
    kit.variants('composer', {'State': ('Empty', 'Typing', 'Sending', 'Error', 'Disabled')}, [('Hint', 'TEXT', w['write']), ('Text', 'TEXT', w['message']), ('Problem', 'TEXT', w['message.failed'])], make, columns=3)


def figure(value):
    """A number and the unit behind it: 2,430 and 만 원. Signs that belong to the number stay with it."""
    found = re.fullmatch(r'(\D*[\d.,]*\d)\s*([^\d\s%‰°.,].*)', value)
    return (found[1], found[2]) if found else (value, '')


@family('kpi', 'Key figure', cell=224, group='Content')
def kpi(kit):
    """One number that says how it goes, and what it is compared with. The arrow shows the direction, its colour whether that is good: fewer cracks point down and are green. The unit is smaller than the number."""
    label, value, *notes = kit.words['kpi']
    ways = ('Up', 'Down', 'None')

    def make(direction, sentiment):
        if sentiment == 'Loading':
            bar = lambda width, high, line: row('Text line', frame('Bar', w=width, h=high, radius=kit.d('radius/4'), fill=kit.c('fill/neutral')), gap=0, h=line)
            return col('', bar(96, 12, kit.line('body/md')), bar(128, 24, kit.line('metric/md')), bar(160, 10, kit.line('body/sm')), gap=kit.d(4), w=200)
        tone = {'Good': 'Success', 'Bad': 'Danger', 'Neutral': 'Muted'}[sentiment]
        number, unit = figure(value)
        unit = shown(kit.text(unit or '%', 'metric/unit', name='Unit', link='Unit'), 'Show unit')
        return col('', kit.text(label, 'body/md', 'text/secondary', name='Label', link='Label', w='fill'), row('Figure', kit.text(number, 'metric/md', name='Value', link='Value'), unit, gap=kit.d(2), align='baseline'),
                   row('Compared', kit.icon(f'arrow-{direction.lower()}', 16, tone, name='Trend') if direction != 'None' else None, kit.text(notes[ways.index(direction)], 'body/sm', 'text/secondary', name='Note', link=f'Note {direction.lower()}', w='fill'), gap=kit.d(4), align='start', w='fill'), gap=kit.d(4), w=200)
    kit.variants('kpi', {'Direction': ways, 'Sentiment': ('Good', 'Bad', 'Neutral', 'Loading')}, [('Label', 'TEXT', label), ('Value', 'TEXT', figure(value)[0]), ('Unit', 'TEXT', figure(value)[1] or '%'), ('Show unit', 'BOOLEAN', bool(figure(value)[1])), *((f'Note {way.lower()}', 'TEXT', note) for way, note in zip(ways, notes))], make,
                 only=lambda direction, sentiment: (direction == 'None') == (sentiment == 'Loading') or sentiment == 'Neutral', alias=lambda direction, sentiment: {'Note': f'Note {direction.lower()}'})


@family('bar', 'Chart bar', cell=112, group='Content')
def bar(kit):
    """One column of a bar chart; its height is set on the instance. Only the period in question is strong."""
    def make(emphasis):
        strong = emphasis == 'Strong'
        return col('', kit.text('5.2', 'label/sm' if strong else 'body/sm', 'text/primary' if strong else 'text/secondary', name='Value', link='Value'), frame('Bar', w='fill', h='fill', radius=[kit.d('radius/4'), kit.d('radius/4'), 0, 0], fill=kit.c('chart/strong' if strong else 'chart/quiet')), gap=kit.d(6), align='center', size=[64, 160])
    kit.variants('bar', {'Emphasis': ('Quiet', 'Strong')}, [('Value', 'TEXT', '5.2')], make)


@family('event', 'Calendar event', cell=184, group='Content')
def event(kit):
    """A class in the week. Height follows its length. One with seats has a tint of the brand; a full one is grey with a line around it, so the two differ without colour."""
    name, time, seats = kit.words['event']

    def make(state):
        chosen, full = state == 'Selected', state == 'Full'
        ink, quiet = ('selected/on-solid', 'selected/on-solid') if chosen else ('text/secondary', 'text/secondary') if full else ('text/primary', 'text/primary')
        look = {'fill': kit.c({'Selected': 'selected/solid', 'Full': 'bg/surface', 'Hover': 'event/hover', 'Pressed': 'event/pressed'}.get(state, 'accent/subtle'))}
        look.update(kit.focus() if state == 'Focus' else {'stroke': {'color': kit.c('border/default'), 'width': 1, 'align': 'inside'}} if full else {})
        return col('', kit.text(name, 'body/md-strong', ink, name='Name', link='Name', w='fill', maxLines=2), kit.text(time, 'body/sm', quiet, name='Time', link='Time', w='fill', maxLines=1), kit.text(seats, 'body/sm', quiet, name='Seats', link='Seats', w='fill', maxLines=1), gap=0, padding=[kit.d(6), kit.d(8)], size=[160, 88], radius=kit.d('radius/4'), clipsContent=True, **look)
    kit.variants('event', {'State': ('Default', 'Hover', 'Focus', 'Pressed', 'Selected', 'Full')}, [('Name', 'TEXT', name), ('Time', 'TEXT', time), ('Seats', 'TEXT', seats)], make)


@family('site-bar', 'Compact navigation bar', cell=784, group='Navigation')
def site_bar(kit):
    """The top of a website on a phone or tablet: the word mark, what people come back for, and the menu."""
    def make():
        big = 'Large' if kit.size == 'Large' else 'Medium'
        return row('', row('Brand', kit.use('wordmark', name_as='Word mark'), gap=0, w='fill'), *({**kit.use('icon-button', {'Icon': f'icon/{icon}'}, name_as=name, Size=big), 'isExposedInstance': True} for icon, name in (kit.basket, ('menu', 'Menu'))),
                   gap=0, padding=[0, kit.edge(20, big), 0, kit.d(20)], size=[390, 64], fill=kit.c('bg/surface'), stroke={'color': kit.c('border/subtle'), 'width': [0, 0, 1, 0], 'align': 'inside'})
    kit.component('site-bar', [], make)


@family('footer', 'Footer', cell=1040, group='Navigation')
def footer(kit):
    """The end of a public page: who, where, when and how to get in touch."""
    lines = kit.words['foot']

    def make(layout):
        parts = [kit.text(text, 'body/sm', 'text/secondary', name=f'Line {at + 1}', link=f'Line {at + 1}') for at, text in enumerate(lines)]
        name = kit.use('wordmark', name_as='Word mark')
        look = {'padding': [kit.d(32), kit.d(32)], 'fill': kit.c('bg/surface'), 'stroke': {'color': kit.c('border/subtle'), 'width': [1, 0, 0, 0], 'align': 'inside'}}
        return col('', name, col('Lines', *parts, gap=kit.d(8)), gap=kit.d(16), w=390, **{**look, 'padding': [kit.d(32), kit.d(20)]}) if layout == 'Column' else row('', name, row('Lines', *parts, gap=kit.d(32)), gap=kit.d(32), justify='between', w=1016, **look)
    kit.variants('footer', {'Layout': ('Row', 'Column')}, [(f'Line {at + 1}', 'TEXT', text) for at, text in enumerate(lines)], make, columns=1)
