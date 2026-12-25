"""Working screens: overview, orders, settings, messages, booking and the states a list can be in."""
from __future__ import annotations

import math

from design_kit_blocks import figure
from design_kit_core import col, frame, row
from design_kit_text import natural
from design_pattern_base import CALENDAR, MESSAGES, ORDERS, OVERVIEW, PLAN, ROOMY, SETTINGS, pattern


# Dashboard --------------------------------------------------------------------------------------------

def _figures(s):
    """Key figures as one strip with rules between them; four boxes would shout four times."""
    entries = [(name, *figure(value), *rest) for name, value, *rest in s.t['dashboard']['kpis']]
    cells = [s.kit.use('kpi', {'Label': name, 'Value': number, **({'Unit': unit} if unit else {}), 'Show unit': bool(unit), 'Note': note}, name_as=name, w='fill', Direction=way, Sentiment=mood) for name, number, unit, note, way, mood in entries]
    # A number that is broken over two lines cannot be read, so long ones share the width by two.
    widest = max(s.kit.wide(number, 'metric/md') + (s.kit.wide(unit, 'metric/unit') + 2 if unit else 0) for _, number, unit, *_ in entries) * 1.08
    pad, gap = (0, 16) if s.phone else (24, s.pick(0, 16, 24))
    if s.phone or widest > (s.room - 2 * pad - 3 * (2 * gap + 1)) / 4:
        many = 2 if widest <= (s.room - 2 * pad - 24) / 2 else 1
        grid = col('Key figures', *(row('Figures', *cells[at:at + many], gap=s.d(gap if s.phone else 24), align='start', w='fill') for at in range(0, len(cells), many)), gap=s.d(24), w='fill')
        return grid if s.phone else s.panel('Key figures', grid)
    parts = [part for cell in cells for part in (frame('Rule', w=1, h='fill', fill=s.c('border/subtle')), cell)][1:]
    return s.panel('Key figures', row('Figures', *parts, gap=s.d(gap), align='start', w='fill'), padding=[s.d(20), s.d(pad)])


def _bars(s):
    """Weekly bars in one hue. Only this week is strong; the number on each bar makes an axis unnecessary."""
    t = s.t['dashboard']
    if min(t['values']) < 0:
        raise ValueError('dashboard.values takes no value below 0')
    top, height = max(t['values']) or 1, s.pick(140, 170, 190)
    last, gap = len(t['values']) - 1, s.d(s.pick(4, 8, 8))
    # Thin columns in equal fields: a bar as wide as its field would be a box, not a length.
    bars = [row(week, s.kit.use('bar', {'Value': t['chart.now'] if at == last else f'{value:,g}'}, name_as='Bar', w=min(48, (s.width - 80) // len(t['values']) - 10) if s.phone else 48, h=round(height * value / top) + 26, Emphasis='Strong' if at == last else 'Quiet'), gap=0, justify='center', w='fill') for at, (week, value) in enumerate(zip(t['weeks'], t['values']))]
    weeks = [s.text(week, 'body/sm', 'text/primary' if at == last else 'text/secondary', w='fill', textAlignHorizontal='CENTER') for at, week in enumerate(t['weeks'])]
    return col('Chart', row('Plot', *bars, gap=gap, align='end', w='fill', stroke=s.edge('bottom', 'border/control')), row('Weeks', *weeks, gap=gap, w='fill'), gap=s.d(8), w='fill')


def _kilns(s, width):
    rows = []
    for name, state, share, note in s.t['dashboard']['kilns']:
        track = row('Track', frame('Done', w=max(6, round(width * share / 100)), h=6, radius=s.d('radius/full'), fill=s.c('accent/mark')) if share else None, gap=0, w='fill', h=6, radius=s.d('radius/full'), fill=s.c('fill/neutral-hover'), clipsContent=True)
        rows.append(col(name, row('Head', s.text(name, 'body/md-strong', w='fill'), s.text(state, 'body/md', 'text/primary' if share else 'text/secondary'), gap=s.d(8), w='fill'), track, s.text(note, 'body/sm', 'text/secondary', w='fill'), gap=s.d(8), w='fill'))
    return col('Progress', *rows, gap=s.d(24), w='fill')


def _latest(s, count, room=None):
    """The last orders with a way to all of them. Text of the head and of the table starts on one line."""
    t = s.t['dashboard']
    side = 20 if s.phone else 12
    head = row('Head', s.text(t['table'], 'heading/sm', w='fill'), s.link(t['all'], 'arrow-right'), gap=s.d(16), padding=[0, s.d(side)], w='fill')
    room = room or s.room
    table = s.orders(s.t['orders'][:count], sort=False, room=room - 24)
    if s.phone:
        return s.bleed(col('Latest orders', head, table, gap=s.d(4), w='fill'))
    return s.panel('Latest orders', head, table, gap=s.d(8), padding=[s.d(20), s.d(12), s.d(12), s.d(12)])


def dashboard_overview(s):
    t = s.t['dashboard']
    views, words = s.segments(t['ranges']), max(s.kit.wide(t['chart'], 'heading/sm'), min(200, s.kit.wide(t['chart.note'], 'body/sm')))
    stacked = s.phone or natural(views, s.kit) + words + 16 > (s.room - 408 if s.desktop else s.room - 48)
    chart = s.panel('Sales', (col if stacked else row)('Head', col('Title', s.text(t['chart'], 'heading/sm', w='fill'), s.text(t['chart.note'], 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), views, gap=s.d(16), align='start', w='fill'), _bars(s))
    width = s.pick(s.width - 40, s.width - 64, 336)
    kilns = s.panel('In progress', s.text(t['side'], 'heading/sm', w='fill'), _kilns(s, width - s.pick(40, 48, 48)), **({'w': width, 'h': 'fill'} if s.desktop else {}))
    middle = row('Sales and progress', chart, kilns, gap=s.d(24), align='start', w='fill') if s.desktop else col('Sales and progress', *((kilns, chart) if s.phone else (chart, kilns)), gap=s.d(24), w='fill')
    head = s.heading(t['title'], t['lead'], s.kit.button(t['action'], icon='plus'))
    return s.admin(OVERVIEW, head, _figures(s), middle, _latest(s, 5), action=(t['action'], 'plus'))


def dashboard_plan(s):
    """The day seen from the kilns: a plan across the week, then what is left to do."""
    t = s.t['dashboard']
    today = t['today']
    running = lambda day, days: day + days - 1 >= today
    if s.phone:
        rows = []
        for kiln, day, days, label in sorted(t['loads'], key=lambda load: (load[1], load[0])):
            now = running(day, days)
            rows.append(row(label, s.text(t['days'][day], 'body/md', 'text/primary' if now else 'text/secondary', w=56), col('Load', s.text(label, 'body/md-strong', w='fill'), s.text(t['kilns'][kiln][3] if now else t['kilns'][kiln][0], 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), w='fill'),
                            s.kit.use('badge', {'Label': t['kilns'][kiln][0]}, name_as='Now', Tone='Accent') if now else None, gap=s.d(12), padding=[s.d(12), 0], w='fill', stroke=s.edge('bottom')))
        plan = col('Plan', *rows, gap=0, w='fill')
    else:
        high, lead = 72, s.pick(0, 120, 148)
        kilns, week = len(t['kilns']), len(t['days'])
        tall = 32 + high * kilns
        # Cells of a grid cannot lie on each other, so the columns of the days are a layer behind it.
        back = [frame(day, w='fill', h='fill', **({'radius': s.d('radius/control'), 'fill': s.c('selected/fill')} if at == today else {'stroke': s.edge('left')})) for at, day in enumerate(t['days'])]
        back = row('Days', *back, gap=s.d(4), x=lead + 4, y=0, size=[s.room - 44 - lead, tall], layoutPositioning='ABSOLUTE', constraints={'horizontal': 'STRETCH', 'vertical': 'STRETCH'})
        cells = [row(day, s.text(day, 'label/md', 'selected/text' if at == today else 'text/secondary'), gap=0, padding=[0, s.d(12)], gridCell=[0, at + 1], w='fill', h=32) for at, day in enumerate(t['days'])]
        for kiln, (name, state, _, note) in enumerate(t['kilns']):
            cells.append(col(name, s.text(name, 'body/md-strong', w='fill'), s.text(state, 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), justify='center', gridCell=[kiln + 1, 0], w='fill', h=high))
        for kiln, day, days, label in t['loads']:
            now = running(day, days)
            when = t['days'][day] if days == 1 else f"{t['days'][day]} – {t['days'][day + days - 1]}"
            look = {'fill': s.c('accent/subtle'), 'stroke': {'color': s.c('accent/border'), 'width': 1, 'align': 'inside'}} if now else {'fill': s.c('fill/neutral')}
            cells.append(col(label, s.text(label, 'body/md-strong', w='fill', maxLines=1), s.text(t['kilns'][kiln][3] if now else when, 'body/sm', 'text/primary' if now else 'text/secondary', w='fill', maxLines=1), gap=s.d(2), justify='center', gridCell=[kiln + 1, day + 1], gridColumnSpan=days, w='fill', h=high - 8, padding=[0, s.d(12)],
                             radius=s.d('radius/4'), clipsContent=True, **look))
        plan = {'type': 'FRAME', 'name': 'Loads', 'layout': 'grid', 'gridRowCount': kilns + 1, 'gridColumnCount': week + 1, 'gridColumnSizes': [{'type': 'FIXED', 'value': lead}] + [{'type': 'FLEX', 'value': 1}] * week,
                'gridRowSizes': [{'type': 'FIXED', 'value': 32}] + [{'type': 'FIXED', 'value': high}] * kilns, 'gap': [0, s.d(4)], 'w': 'fill', 'h': tall, 'clipsContent': False, 'children': cells}
        plan = col('Plan', back, plan, gap=0, w='fill')
    tasks = col('Tasks', s.text(t['tasks'], 'heading/sm', w='fill'), *(s.kit.use('checkbox', {'Label': label, 'Show description': False}, name_as=label, w='fill', Checked='On' if done else 'Off') for label, done in t['todo']), gap=s.d(16), w=304 if s.desktop else 'fill')
    head = s.heading(t['plan'], t['plan.lead'], s.kit.button(t['plan.action'], icon='plus'))
    if s.desktop:
        lower = [row('Work', _latest(s, 4, s.room - 352), s.panel('Before you leave', *tasks['children'], w=328, gap=s.d(16), h='fill'), gap=s.d(24), align='start', w='fill')]
    else:
        lower = [tasks, _latest(s, 4)]
    return s.admin(PLAN, head, plan if s.phone else s.panel('Plan of the week', plan, padding=[s.d(12), s.d(20), s.d(20), s.d(20)]), *lower, title=t['plan'], action=(t['plan.action'], 'plus'))


# Orders -----------------------------------------------------------------------------------------------

def _filters(s, export=True):
    t = s.t['table']
    chips = [s.kit.use('tag', {'Label': name}, name_as=name, State='Selected' if at == 0 else 'Default') for at, name in enumerate(t['filters'])]
    if s.phone:
        # The chips run off the edge, so people see that there are more.
        return [s.search(t['search']), s.bleed(row('Status', *chips, gap=s.d(8), padding=[0, s.d(20)], w='fill', clipsContent=True, overflowDirection='HORIZONTAL'))]
    field, status = s.search(t['search'], w=320 if s.desktop else 256), row('Status', *chips, gap=s.d(8))
    save = s.kit.button(t['export'], 'Tertiary', icon='download') if s.desktop and export else None
    if sum(natural(part, s.kit) + 12 for part in (field, status, save) if part) > s.room - 24:
        return [col('Filters', row('Search', {**field, 'w': 'fill'}, save, gap=s.d(12), w='fill'), status, gap=s.d(12), w='fill')]
    left = row('Search and status', field, status, gap=s.d(12))
    return [row('Filters', left, save, gap=s.d(12), justify='between', w='fill')]


def _pages(s, shown):
    """Where in the whole list the rows are. The number of pages follows from the number of orders."""
    t = s.t['table']
    summary, last = t['range'].format(1, shown, t['count']), math.ceil(t['count'] / shown)
    if last < 5:
        return row('Pages', s.text(summary, 'body/md', 'text/secondary', w='fill'), s.kit.button(t['more'], 'Secondary', 'Small') if last > 1 else None, gap=s.d(12), padding=[s.d(12), s.d(12), s.d(4), s.d(12)], w='fill')
    return row('Pages', s.kit.use('pagination', {'Summary': summary, 'Last page': str(last)}, w='fill', Position='First page'), gap=0, padding=[s.d(12), s.d(12), s.d(4), s.d(12)], w='fill')


def table_list(s):
    t, orders = s.t['table'], s.t['orders']
    if s.phone:
        order = row('Order', s.text(t['range'].format(1, len(orders), t['count']), 'body/md', 'text/secondary', w='fill'), s.link(s.t['columns'][2], 'arrow-down'), gap=s.d(12), w='fill')
        return s.admin(ORDERS, *_filters(s), order, s.bleed(s.orders(orders)), s.kit.button(t['more'], 'Secondary', w='fill'), action=(t['action'], 'plus'))
    # As high as the fields above it.
    chosen = row('Chosen', s.text(t['selected'], 'label/md', 'selected/text'), row('Actions', *(s.kit.button(name, 'Tertiary', 'Small') for name in t['bulk']), gap=s.d(4)), gap=s.d(16))
    bulk = row('Selection', chosen, s.kit.use('icon-button', {'Icon': 'icon/close'}, name_as='Clear selection', Size='Small'), gap=s.d(12), justify='between', padding=[0, s.d(4), 0, s.d(12)], w='fill', h=40, radius=s.d('radius/control'), fill=s.c('selected/fill'))
    table = s.orders(orders, select=(1, 2), check=True, room=s.room - 24)
    body = s.panel('Order list', *_filters(s), bulk, table, _pages(s, len(orders)), gap=s.d(12), padding=s.d(12))
    return s.admin(ORDERS, s.heading(t['title'], None, s.kit.button(t['action'], icon='plus')), body)


def _detail(s, item, chosen, act):
    """One order: what is wrong and what to do about it, then the piece, who waits for it and what happened."""
    t = s.t['table']
    small = lambda text: s.text(text, 'body/md', 'text/secondary', w='fill')
    alert = s.kit.use('alert', {'Title': t['alert'][0], 'Body': t['alert'][1]}, w='fill', Tone='Danger')
    return [col('Problem', alert, act, gap=s.d(12), w='fill') if act else alert,
            row('Piece', s.picture(item, 72, 72, radius=s.d('radius/control')), col('Words', s.text(chosen[1], 'body/md-strong', w='fill'), s.text(item['note'], 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), s.text(chosen[5], 'body/md-strong'), gap=s.d(12), w='fill'), s.line(),
            col('Customer', small(t['customer']), s.text(chosen[2], 'body/md', w='fill'), s.text(t['address'], 'body/md', w='fill'), gap=s.d(4), w='fill'), s.line(),
            col('History', small(t['history']), *(row(event, frame('Dot', size=[8, 8], radius=s.d('radius/full'), fill=s.c('danger/fill' if at == 0 else 'border/control')), s.text(event, 'body/md', w='fill'), s.text(when, 'body/sm', 'text/secondary'), gap=s.d(12), w='fill') for at, (event, when) in enumerate(t['events'])), gap=s.d(12), w='fill')]


def table_split(s):
    """List and detail side by side: the eye stays in the list while the order opens next to it."""
    t = s.t['table']
    item, chosen = s.t['products'][4], s.t['orders'][3]
    offer, refund = s.kit.button(t['primary'], **({'w': 'fill'} if s.phone else {})), s.kit.button(t['secondary'], 'Secondary', **({'w': 'fill'} if s.phone else {}))
    if s.phone:
        bar = {'Title': chosen[0], 'Action icon': 'icon/more'}
        return s.root(s.status_bar(), s.kit.use('top-bar', bar, w='fill', Level='Detail with action'), col('Order', *_detail(s, item, chosen, None), gap=s.d(24), padding=[s.d(8), s.d(20), s.d(32), s.d(20)], w='fill', minHeight=s.height - 100 - 165), s.bottom(offer, refund), fill='bg/surface')
    # Both heads are equally high, so that one line runs through the page.
    lot = {'h': 80, 'w': 'fill', 'padding': [0, s.d(24)], 'stroke': s.edge('bottom')}
    named = row('Head', col('Title', s.text(t['detail'], 'heading/md', w='fill'), s.text(s.facts(chosen[2], chosen[3]), 'body/md', 'text/secondary', w='fill'), gap=0, w='fill'), s.kit.use('icon-button', {'Icon': 'icon/more'}, name_as='More'), gap=s.d(12), **lot)
    body = col('Facts', *_detail(s, item, chosen, s.actions(offer, refund, room=352 if s.desktop else s.width - 48)), gap=s.d(24), padding=s.d(24), w='fill')
    pane = col('Order', named, body, gap=0, w=400 if s.desktop else 'fill', **({'h': 'fill'} if s.desktop else {}), fill=s.c('bg/surface'), stroke=s.edge('left' if s.desktop else 'top'))
    room = s.width - (SIDE_AND_PANE if s.desktop else 0) - 16
    narrow = room < 480
    entries = s.t['orders'][:min(9, (s.height - 80 - 72) // (92 if narrow else 61)) if s.desktop else 6]
    rows = s.ended([s.order_row(entry, 'Selected' if entry[0] == chosen[0] else 'Default') if narrow else _wide_row(s, entry, entry[0] == chosen[0]) for entry in entries])
    find = row('Filters', s.search(t['search']), s.kit.button(s.t['search']['filters'], 'Secondary', icon='filter'), gap=s.d(8), padding=[s.d(16), s.d(24)], w='fill')
    top = row('Head', s.text(t['title'], 'heading/lg', w='fill'), s.kit.button(t['action'], 'Secondary', icon='plus'), gap=s.d(16), **lot)
    listing = col('List', top, find, col('Orders', *rows, gap=0, padding=[0, s.d(8), s.d(8), s.d(8)], w='fill'), gap=0, w='fill')
    return s.admin(ORDERS, (row if s.desktop else col)('List and detail', listing, pane, gap=0, w='fill', **({'align': 'start', 'h': 'fill'} if s.desktop else {})), flush=True, fixed=s.desktop)


SIDE_AND_PANE = 648


def _wide_row(s, entry, chosen):
    """A row whose date, state and sum stand in columns; the component leaves them where the text ends."""
    number, item, who, date, status, total = entry
    wide = s.kit.wide
    # Columns as wide as their longest entry and 8 percent, for a face that runs wider than the measured one.
    dates, states, sums = (round(max(measure(other) for other in s.t['orders']) * 1.08) + more for measure, more in ((lambda row: wide(row[3], 'body/sm'), 4), (lambda row: wide(s.t['status'][row[4]][0], 'label/sm'), 20), (lambda row: wide(row[5], 'body/md-strong'), 4)))
    return row(number, col('Words', s.text(item, 'body/md-strong', w='fill', maxLines=1), s.text(s.facts(number, who), 'body/sm', 'text/secondary', w='fill', maxLines=1), gap=s.d(2), w='fill'), s.text(date, 'body/sm', 'text/secondary', w=dates), row('State', s.badge(status, chosen), gap=0, w=states),
               s.text(total, 'body/md-strong', w=sums, textAlignHorizontal='RIGHT'), gap=s.d(16), padding=[s.d(10), s.d(16)], w='fill', minHeight=60, stroke=s.edge('bottom'), **({'fill': s.c('selected/fill')} if chosen else {}))


# Settings ---------------------------------------------------------------------------------------------

def _ruled(s, name, rows):
    """Rows with a rule between them that starts where their text does."""
    side = s.d(20 if s.phone else 16)
    return col(name, *[part for line in rows for part in (row('Rule', s.line(), gap=0, padding=[0, side], w='fill'), line)][1:], gap=0, w='fill')


def _phone_group(s, at, name, note, content):
    """One group of settings on a phone, under a rule that spans the screen."""
    if at == 0:
        return col(name, _intro(s, name, note), content, gap=s.d(20), w='fill')
    return s.bleed(col(name, {**_intro(s, name, note), 'padding': [0, s.d(20)]}, content, gap=s.d(8), padding=[s.d(24), 0, 0, 0], w='fill', stroke=s.edge('top')))


def _setting_groups(s):
    t = s.t['settings']
    name, mail, about, place = s.field(*t['fields'][0]), s.field(*t['fields'][1]), s.field(*t['fields'][2], family='textarea'), s.field(*t['place'], family='select')
    fields = [name, mail, about, place]
    if s.desktop:
        fields = [row('Pair', name, mail, gap=s.d(16), align='start', w='fill'), about, row('Pair', place, frame('Rest', w='fill', h=1), gap=s.d(16), align='start', w='fill')]
    # Only text needs saving; hours and switches apply at once, so the button stands with the fields. Nothing has changed yet.
    save = row('Save', s.kit.button(t['save'], state='Disabled', **({'w': 'fill'} if s.phone else {})), gap=0, w='fill')
    quiet = {'Show icon': False}
    hours = _ruled(s, 'Hours', (s.kit.use('list-row', {'Title': day, 'Meta': time, 'Show description': False, **quiet}, name_as=day, w='fill') for day, time in t['hours']))
    toggles = _ruled(s, 'Switches', (s.kit.use('list-row', {'Title': name, 'Description': note, 'Show meta': False, **quiet, 'End': s.kit.path('switch', {'On': 'On' if on else 'Off', 'State': 'Default'})}, name_as=name, w='fill') for name, note, on in t['toggles']))
    return [col('Fields', *fields, save, gap=s.d(20), w='fill'), hours, toggles]


def _intro(s, name, note, **props):
    return col('Intro', s.text(name, 'heading/sm', w='fill'), s.text(note, 'body/md', 'text/secondary', w='fill'), gap=s.d(4), **{'w': 'fill', **props})


def settings_sections(s):
    """Explanation on the left, controls on the right; the line length of the controls stays readable."""
    t = s.t['settings']
    blocks = []
    for at, ((name, note), content) in enumerate(zip(t['sections'], _setting_groups(s))):
        if s.phone:
            blocks.append(_phone_group(s, at, name, note, content))
            continue
        body = s.panel('Controls', content, gap=0, padding=s.d(24) if at == 0 else [s.d(4), s.d(8)], maxWidth=880)
        blocks.append((row if s.desktop else col)(name, _intro(s, name, note, **({'w': 280} if s.desktop else {})), body, gap=s.d(s.pick(16, 16, 64)), w='fill', **({'align': 'start'} if s.desktop else {})))
    return s.admin(SETTINGS, s.heading(t['title']), *blocks)


def settings_tabs(s):
    """One tab at a time: this one holds the words and the hours of the studio. The other groups are behind their own tabs."""
    t = s.t['settings']
    groups = list(zip(t['sections'], _setting_groups(s)))[:2]
    if s.phone:
        return s.admin(SETTINGS, s.tabs(t['tabs']), *(_phone_group(s, at, name, note, content) for at, ((name, note), content) in enumerate(groups)))
    (first, words), (second, hours) = groups
    cards = [s.panel(first[0], _intro(s, *first), words), s.panel(second[0], {**_intro(s, *second), 'padding': [0, s.d(16)]}, hours, gap=s.d(8), padding=[s.d(20), s.d(8), s.d(8), s.d(8)])]
    body = row('Groups', cards[0], {**cards[1], 'w': 360}, gap=s.d(24), align='start', w='fill') if s.desktop else col('Groups', *cards, gap=s.d(24), w='fill')
    return s.admin(SETTINGS, s.heading(t['title']), s.tabs(t['tabs']), body)


# Messages ---------------------------------------------------------------------------------------------

def _threads(s, width):
    t = s.t['inbox']
    rows = [s.kit.use('thread-row', {'Name': who, 'Initials': initials, 'Subject': subject, 'Text': text, 'Time': when}, name_as=who, w='fill', State='Selected' if at == 0 and not s.phone else 'New' if new else 'Default') for at, (who, initials, subject, text, when, new) in enumerate(t['threads'])]
    side = s.d(20 if s.phone else 16)
    head = col('Head', None if s.phone else s.text(t['title'], 'heading/lg', w='fill'), s.search(t['search']), gap=s.d(16), padding=[s.d(8 if s.phone else 24), side, s.d(16), side], w='fill')
    return col('Threads', head, col('List', *rows, gap=0, w='fill', stroke=s.edge('top')), gap=0, w=width, h='fill', fill=s.c('bg/surface'), **({} if s.phone else {'stroke': s.edge('right')}))


def _talk(s, room, width='fill', draft=True):
    """The conversation, with the last message next to the reply; ``room`` is the width it gets, so that a message never fills the whole line."""
    t = s.t['inbox']
    s.kit.chat = min(440, round((room - 40) * .82))
    lines = [row('Day', s.text(t['today'], 'body/sm', 'text/secondary'), gap=0, justify='center', w='fill')]
    lines += [row(f'Message, {when}', s.kit.use('chat-bubble', {'Text': text, 'Time': when}, name_as='Bubble', Side=side.capitalize()), gap=0, justify='end' if side == 'out' else 'start', w='fill') for side, text, when in t['talk']]
    reply = s.kit.use('composer', {'Text': t['draft']} if draft else {'Hint': t['write']}, name_as='Reply', w='fill', State='Typing' if draft else 'Empty')
    side = s.d(20 if s.phone else 24)
    return col('Conversation', col('Messages', *lines, gap=s.d(16), w='fill'), reply, gap=s.d(24), justify='end', padding=[s.d(16), side, s.d(32 if s.phone else 24), side], w=width, h='fill', clipsContent=True)


def inbox_threads(s):
    t = s.t['inbox']
    if s.phone:
        return s.admin(MESSAGES, _threads(s, 'fill'), flush=True, fixed=True, action=(t['write'], 'edit'))
    chosen, item, who = s.t['orders'][3], s.t['products'][4], t['threads'][0]
    aside = s.width >= ROOMY
    head = row('Header', s.avatar(who[1]), col('Person', s.text(who[0], 'body/md-strong', w='fill'), s.text(who[2], 'body/sm', 'text/secondary', w='fill'), gap=0, w='fill'), s.kit.use('icon-button', {'Icon': 'icon/more'}, name_as='More'), gap=s.d(12), padding=[s.d(12), s.d(24)], w='fill', h=72, stroke=s.edge('bottom'))
    if not aside:
        # Without the column on the right the order is one press away.
        head['children'].insert(2, s.kit.button(t['about'], 'Secondary', 'Small'))
    middle = col('Open conversation', head, _talk(s, s.width - (SIDE_AND_PANE - 80 if s.desktop else 280) - (280 if aside else 0), draft=False), gap=0, w='fill', h='fill', fill=s.c('bg/surface'))
    facts = col('Facts', s.picture(item, 232, 168, radius=s.d('radius/card')), col('Piece', s.text(chosen[1], 'body/md-strong', w='fill'), s.text(item['note'], 'body/sm', 'text/secondary', w='fill'), gap=s.d(2), w='fill'), s.badge(chosen[4]), s.line(),
               col('Customer', s.text(chosen[2], 'body/md', w='fill'), s.text(s.t['table']['address'], 'body/sm', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), s.kit.button(s.t['table']['primary'], 'Secondary', w='fill'), gap=s.d(16), padding=s.d(24), w='fill')
    # Its title stands in a head as high as the one of the conversation.
    side = col('Order', row('Head', s.text(t['about'], 'heading/sm', w='fill'), gap=0, padding=[0, s.d(24)], w='fill', h=72, stroke=s.edge('bottom')), facts, gap=0, w=280, h='fill', stroke=s.edge('left'), fill=s.c('bg/surface')) if aside else None
    return s.admin(MESSAGES, row('Messages', _threads(s, 320 if s.desktop else 280), middle, side, gap=0, align='start', w='fill', h='fill'), flush=True, fixed=True)


def inbox_conversation(s):
    """One conversation with its order on top, for people who answer between two firings."""
    t, item, chosen = s.t['inbox'], s.t['products'][4], s.t['orders'][3]
    who = t['threads'][0]
    status = s.badge(chosen[4])
    # The state goes below the words where it would leave them less than their longer line.
    folds = s.phone and max(s.kit.wide(chosen[1], 'body/md-strong'), s.kit.wide(t['about'], 'body/sm')) + natural(status, s.kit) + 144 > s.width

    def order(side):
        words = col('Words', s.text(chosen[1], 'body/md-strong', w='fill', maxLines=1), s.text(t['about'], 'body/sm', 'text/secondary', w='fill'), status if folds else None, gap=s.d(4 if folds else 2), w='fill')
        return row('Order', s.picture(item, 48, 48, radius=s.d('radius/control')), words, None if folds else status, s.kit.icon('chevron-right', 20, 'Muted'), gap=s.d(12), padding=[s.d(12), s.d(side)], w='fill', stroke=s.edge('bottom'), fill=s.c('bg/surface'))
    if s.phone:
        return s.root(s.status_bar(), s.kit.use('top-bar', {'Title': who[0], 'Action icon': 'icon/more'}, w='fill', Level='Detail with action'), order(20), _talk(s, s.width), fill='bg/surface', fixed=True)
    head = row('Header', s.kit.use('icon-button', {'Icon': 'icon/chevron-left'}, name_as='Back'), s.avatar(who[1]), col('Person', s.text(who[0], 'heading/sm', w='fill'), s.text(who[2], 'body/sm', 'text/secondary', w='fill'), gap=0, w='fill'), s.kit.use('icon-button', {'Icon': 'icon/more'}, name_as='More'), gap=s.d(12), padding=[s.d(12), s.d(24)], w='fill', h=72)
    width = 720 if s.desktop else 'fill'
    page = col('Column', head, order(24), _talk(s, 720), gap=0, w=width, h='fill', fill=s.c('bg/surface'), **({'stroke': {'color': s.c('border/subtle'), 'width': [0, 1, 0, 1], 'align': 'inside'}} if s.desktop else {}))
    return s.admin(MESSAGES, row('Middle', page, gap=0, justify='center', align='start', w='fill', h='fill'), flush=True, fixed=True)


# Booking ----------------------------------------------------------------------------------------------

def _month(s, width):
    t = s.t['booking']
    column = width // 7
    weeks = [row('Weekdays', *(s.text(name, 'body/sm', 'text/secondary', w=column, textAlignHorizontal='CENTER') for name in t['week']), gap=0)]
    numbers = [None] * t['start'] + list(range(1, t['days'] + 1))
    for at in range(0, len(numbers), 7):
        part = numbers[at:at + 7]
        days = []
        for number in filter(None, part):
            state = 'Selected' if number == t['chosen'] else 'Today' if number == t['today'] else 'Default' if number in t['open'] else 'Disabled' if number < t['today'] else 'Empty'
            days.append(row(f'Day {number}', s.kit.use('day', {'Day': str(number), 'Show mark': number in t['open'] and number != t['chosen']}, name_as=str(number), State=state), gap=0, justify='center', w=column))
        weeks.append(row('Week', *days, gap=0, padding=[0, 0, 0, column * part.count(None)]))
    head = row('Month', s.text(t['month'], 'heading/md', w='fill'), s.kit.use('icon-button', {'Icon': 'icon/chevron-left'}, name_as='Previous month', State='Disabled'), s.kit.use('icon-button', {'Icon': 'icon/chevron-right'}, name_as='Next month'), gap=s.d(4), w=column * 7)
    return col('Calendar', head, col('Days', *weeks, gap=s.d(4)), gap=s.d(16))


def _slots(s):
    t = s.t['booking']
    rows = [s.kit.use('time-slot', {'Time': time, 'Name': name, 'Seats': s.facts(seats, more)}, name_as=time, w='fill', State='Full' if seats == s.t['full'] else 'Selected' if at == 2 else 'Default') for at, (time, name, seats, more) in enumerate(t['slots'])]
    return col('Times', s.text(t['times'], 'heading/sm', w='fill'), col('Slots', *rows, gap=s.d(8), w='fill'), gap=s.d(16), w='fill')


def booking_month(s):
    t = s.t['booking']
    when = s.facts(t['times'], t['slots'][2][0])
    if s.phone:
        body = col('Booking', _month(s, s.width - 40), _slots(s), gap=s.d(32), padding=[s.d(8), s.d(20), s.d(32), s.d(20)], w='fill')
        words = row('Choice', col('Class', s.text(t['sum'], 'body/md-strong', w='fill', maxLines=1), s.text(when, 'body/sm', 'text/secondary', w='fill'), gap=0, w='fill'), s.text(t['price'], 'heading/sm'), gap=s.d(16), w='fill')
        return s.root(s.status_bar(), s.kit.use('top-bar', {'Title': t['title']}, w='fill', Level='Detail'), body, s.bottom(words, s.kit.button(t['go'], w='fill')), fill='bg/surface')
    total = s.panel('Summary', col('Class', s.text(t['sum'], 'heading/md', w='fill'), s.text(t['sum.lead'], 'body/md', 'text/secondary', w='fill'), gap=s.d(4), w='fill'), s.line(),
                    row('Price', s.text(when, 'body/md', w='fill'), s.text(t['price'], 'heading/md'), gap=s.d(16), w='fill'), s.kit.button(t['go'], size='Large', w='fill'), w=s.pick(0, 280, 432))
    width = min(728, s.width - 2 * s.side - s.pick(0, 312, 496))
    main = row('Booking', col('Date and time', _month(s, width), _slots(s), gap=s.d(32), w=width // 7 * 7), total, gap=s.d(s.pick(0, 32, 64)), align='start', justify='between', w='fill')
    side = s.d(s.side)
    return s.site('Second', col('Page', s.text(t['title'], 'heading/xl', w='fill'), main, gap=s.d(32), padding=[s.d(s.pick(0, 40, 48)), side, s.d(80), side], w='fill'))


def booking_week(s):
    """Everything on one week, so that people can compare evenings."""
    t = s.t['booking']
    today = s.t['dashboard']['today']
    if s.phone:
        rows = [s.kit.use('time-slot', {'Time': _clock(start), 'Name': name, 'Seats': seats}, name_as=name, w='fill', State='Full' if seats == s.t['full'] else 'Default') for day, start, _, name, seats in sorted(t['blocks']) if day == today]
        # The strip of days takes the place of the columns; a dot says that there are classes.
        busy = {block[0] for block in t['blocks']}
        days = []
        for at, name in enumerate(t['days.short']):
            word, number = name.split(' ')
            days.append(col(name, s.text(word, 'body/sm', 'text/secondary'), s.kit.use('day', {'Day': number, 'Show mark': at in busy and at != today}, name_as=number, State='Selected' if at == today else 'Default'), gap=s.d(4), align='center'))
        later = [s.kit.use('list-row', {'Title': name, 'Description': s.facts(t['days.short'][day], _clock(start)), 'Meta': seats, 'Show icon': False}, name_as=name, w='fill') for day, start, _, name, seats in sorted(t['blocks']) if day != today]
        # Seven targets of 44 need more than the column of a small phone.
        strip = row('Week', *days, gap=0, justify='between', w='fill')
        if s.room < 308:
            strip = s.bleed({**strip, 'padding': [0, (s.width - 308) // 2]})
        week = row('Week and pages', s.text(t['week.title'], 'heading/sm', w='fill'), *(s.kit.use('icon-button', {'Icon': f'icon/chevron-{way}'}, name_as=name, Size='Large') for way, name in (('left', 'Previous week'), ('right', 'Next week'))), gap=0, w='fill')
        return s.admin(CALENDAR, week, strip, col('Today', s.text(s.facts(s.t['inbox']['today'], t['days.short'][today]), 'heading/sm', w='fill'), *rows, gap=s.d(8), w='fill'), s.text(t['rest'], 'heading/sm', w='fill'), s.bleed(col('This week', *later, gap=0, w='fill')), action=(t['add'], 'plus'))
    hour, lead, top = 46, 56, 44
    # The day is longer when a class or the line of the time needs it.
    first = min(9, *(int(start) for _, start, *_ in t['blocks']), int(t['now']))
    last = max(21, *(math.ceil(start + length) for _, start, length, *_ in t['blocks']), math.ceil(t['now']))
    inner = s.room - 40
    column, high = (inner - lead) / 7, top + (last - first) * hour
    axis = col('Hours', *(s.text(f'{at % 24}:00', 'body/sm', 'text/secondary', h=hour, w='fill') for at in range(first, last + 1)), gap=0, w=lead, padding=[s.d(32), 0, 0, 0])
    lines = col('Hour lines', *(s.line('Hour line') for _ in range(first, last + 1)), gap=hour - 1, x=lead, y=top, w=round(inner - lead), layoutPositioning='ABSOLUTE', constraints={'horizontal': 'STRETCH', 'vertical': 'MIN'})
    days = []
    for at, name in enumerate(t['days.short']):
        parts = [s.kit.use('event', {'Name': label, 'Time': _clock(start), 'Seats': seats}, name_as=label, x=4, y=round((start - first) * hour) + 2, size=[round(column) - 8, round(length * hour) - 4], constraints={'horizontal': 'STRETCH', 'vertical': 'MIN'}, State='Full' if seats == s.t['full'] else 'Default') for day, start, length, label, seats in t['blocks'] if day == at]
        if at == today:
            parts.append(row('Now', frame('Dot', size=[8, 8], radius=s.d('radius/full'), fill=s.c('danger/fill')), frame('Now line', w='fill', h=2, fill=s.c('danger/fill')), gap=0, x=-4, y=round((t['now'] - first) * hour) - 4, size=[round(column) + 4, 8], constraints={'horizontal': 'STRETCH', 'vertical': 'MIN'}))
        if at == 6 and not parts:
            parts.append(s.text(t['closed'], 'body/sm', 'text/secondary', x=12, y=12))
        label = row('Label', s.text(name, 'label/md', 'selected/on-solid' if at == today else 'text/primary'), gap=0, padding=[s.d(2), s.d(8)], **({'radius': s.d('radius/full'), 'fill': s.c('selected/solid')} if at == today else {}))
        days.append(col(name, row('Date', label, gap=0, align='start', w='fill', h=top), frame('Classes', *parts, w='fill', h=(last - first) * hour, stroke=s.edge('left'), **({'fill': s.c('bg/sunken')} if at == 6 and len(parts) == 1 and at != today else {})), gap=0, gridCell=[0, at], w='fill', h=high))
    # Tracks of a grid have their width from the start; in a row every new day would squeeze the classes of the days before it.
    days = {'type': 'FRAME', 'name': 'Days', 'layout': 'grid', 'gridRowCount': 1, 'gridColumnCount': 7, 'gridColumnSizes': [{'type': 'FLEX', 'value': 1}] * 7, 'gridRowSizes': [{'type': 'FIXED', 'value': high}], 'gap': 0, 'w': 'fill', 'h': high, 'clipsContent': False, 'children': days}
    grid = row('Week', lines, axis, days, gap=0, align='start', w='fill')
    head = s.heading(t['calendar'], t['week.title'], s.kit.use('icon-button', {'Icon': 'icon/chevron-left'}, name_as='Previous week', Emphasis='Secondary'), s.kit.use('icon-button', {'Icon': 'icon/chevron-right'}, name_as='Next week', Emphasis='Secondary'), s.kit.button(t['add'], icon='plus'))
    return s.admin(CALENDAR, head, s.panel('Calendar', grid, padding=[s.d(20), s.d(20), s.d(12), s.d(20)]))


def _clock(value):
    return f'{int(value)}:{round(value % 1 * 60):02d}'


# States -----------------------------------------------------------------------------------------------

def _message(s, sign, title, body, *actions):
    """One picture or sign, one sentence and what to do. On a phone the button is as wide as the text."""
    buttons = [s.kit.button(label, emphasis, **({'w': 'fill'} if s.phone else {})) for label, emphasis in zip(actions, ('Primary', 'Secondary'))]
    act = col('Actions', *buttons, gap=s.d(8), w='fill') if s.phone else s.actions(*buttons, room=416)
    words = col('Message', sign, col('Words', s.text(title, 'heading/md', w='fill'), s.text(body, 'body/md', 'text/secondary', w='fill'), gap=s.d(8), w='fill'), act, gap=s.d(24), w='fill' if s.phone else 416)
    return row('Place', words, gap=0, justify='start' if s.phone else 'center', align='center', w='fill', h='fill', padding=[0, 20] if s.phone else 0)


def _state(s, *middle, **props):
    return s.admin(ORDERS, s.heading(s.t['states']['title']), *middle, fixed=True, **props)


def states_empty(s):
    """What will be here, and the one thing that fills it. The count in the navigation is gone too."""
    return _state(s, s.bleed(_message(s, s.picture(s.t['products'][1], 'fill' if s.phone else 416, 200, share=.8, radius=s.d('radius/card')), *s.t['states']['empty'])), waiting=False)


def states_error(s):
    # The disc stands on the edge of the text; the drawing of a bare icon would start inside it.
    sign = row('Sign', s.kit.icon('x-circle', 24, 'Danger', name='Error'), gap=0, justify='center', size=[48, 48], radius=s.d('radius/full'), fill=s.c('danger/subtle'))
    return _state(s, s.bleed(_message(s, sign, *s.t['states']['error'])))


def states_loading(s):
    """The list keeps its real rows, columns and tools while it loads, so nothing moves when the orders arrive."""
    note = row('Status', s.kit.icon('loader', 20, 'Muted', name='Spinner'), s.text(s.t['states']['loading'], 'body/md', 'text/secondary', w='fill'), gap=s.d(8), w='fill')
    if s.phone:
        return _state(s, *_filters(s), {**note, 'h': 44}, s.bleed(s.orders(s.t['orders'][:6], busy=True)))
    table = s.orders(s.t['orders'], check=True, busy=True, room=s.room - 24)
    return _state(s, s.panel('Order list', *_filters(s), {**note, 'h': 40, 'padding': [0, s.d(12)]}, table, gap=s.d(12), padding=s.d(12), clipsContent=True))


pattern('dashboard', 'Studio overview', 'product', {'overview': dashboard_overview, 'plan': dashboard_plan})
pattern('table', 'Orders', 'product', {'list': table_list, 'split': table_split})
pattern('settings', 'Settings', 'product', {'sections': settings_sections, 'tabs': settings_tabs})
pattern('inbox', 'Messages', 'product', {'threads': inbox_threads, 'conversation': inbox_conversation})
pattern('booking', 'Class booking', 'product', {'month': booking_month, 'week': booking_week})
pattern('states', 'Empty, error and loading', 'product', {'empty': states_empty, 'error': states_error, 'loading': states_loading})
