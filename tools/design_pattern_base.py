"""What every screen pattern shares: the registry, width classes, page shells, tables and pictures."""
from __future__ import annotations

import design_pattern_art as art
from design_kit_blocks import SPOTS
from design_kit_core import col, frame, row
from design_kit_text import natural
from design_pattern_content import in_order

PATTERNS = {}
# Below PHONE the page has one column and 44 px targets; from DESKTOP it has room for side navigation.
PHONE, DESKTOP, ROOMY = 600, 1100, 1360
# Order of the places in the ``admin`` list of the content.
OVERVIEW, ORDERS, MESSAGES, PLAN, CALENDAR, PEOPLE, SETTINGS = range(7)
SIDE = 248


def pattern(name, title, surface, variants, serif=False, width=1440):
    """Register a screen. ``variants`` maps a composition name to its builder; each takes a ``Screen`` and returns the page layers."""
    PATTERNS[name] = {'title': title, 'surface': surface, 'variants': variants, 'serif': serif, 'width': width}


class Screen:
    def __init__(self, kit, words, width, name, sections=(), gone=()):
        self.kit, self.t, self.width, self.name, self.sections, self.gone = kit, words, width, name, sections, gone
        self.phone, self.desktop = width < PHONE, width >= DESKTOP
        self.tablet = not self.phone and not self.desktop
        self.ja = kit.locale == 'ja'
        if self.phone:
            kit.size = 'Large'
        kit.sign, kit.statuses, kit.card, kit.basket = self._sign(), words['status'], self.pick('Small', 'Medium', 'Large'), tuple(words['basket'])
        # What the assembled components say before a screen changes it.
        kit.words = {**kit.words, 'brand': words['brand'], 'value': words['brand'], 'nav': words['nav'], 'prev': words['pages'][0], 'next': words['pages'][1], 'tabbar': words['tabbar'], 'send': words['inbox']['send'], 'foot': words['landing']['foot']}
        self.height = self.pick(844, 1024, 900)
        # Working pages stop growing at 1600: beyond it a row is too long to follow with the eye.
        self.pad = 20 if self.phone else 32 if self.tablet else max(40, (width - SIDE - 1600) // 2)
        self.room = width - 2 * self.pad - (SIDE if self.desktop else 0)
        # Public pages: text starts on one line from the bar to the footer, and lines stop growing at 1248.
        self.side = self.pick(20, 40, max(96, (width - 1248) // 2))
        self.d, self.c, self.text = kit.d, kit.c, kit.text

    def _sign(self):
        mark = self.t['art'].get('mark')
        return {'image': mark} if isinstance(mark, str) else mark

    def pick(self, phone, tablet, desktop):
        return phone if self.phone else tablet if self.tablet else desktop

    def facts(self, *parts):
        """Short facts on one line. Japanese has a wide space for it, not a Latin comma."""
        return ('　' if self.ja else ', ').join(part for part in parts if part)

    # Small pieces ------------------------------------------------------------------------------------

    def line(self, name='Divider', **props):
        return {'type': 'RECTANGLE', 'name': name, 'w': 'fill', 'h': 1, 'fill': self.c('border/subtle'), **props}

    def edge(self, side, role='border/subtle', width=1):
        return {'color': self.c(role), 'width': [width * (side == name) for name in ('top', 'right', 'bottom', 'left')], 'align': 'inside'}

    def panel(self, name, *children, **props):
        """A surface with a quiet border; the page uses it only where content needs a frame of its own."""
        return col(name, *children, **{'gap': self.d(20), 'padding': self.d(self.pick(20, 24, 24)), 'fill': self.c('bg/surface'), 'stroke': {'color': self.c('border/subtle'), 'width': 1, 'align': 'inside'},
                                       'radius': self.d('radius/card'), 'w': 'fill', **props})

    @property
    def scenic(self):
        """Name of the scene that stands in for pottery, for content about something else."""
        return self.t['art'].get('scene')

    def stand(self, shape, glaze, size):
        """A piece without a background, as tall as ``size``. ``art`` in the content puts an image or a scene in its place."""
        image = self.t['art'].get(shape)
        if image:
            return {'type': 'RECTANGLE', 'name': shape.capitalize(), 'size': [size, size], 'fill': art.paint(image, 'FIT')}
        if self.scenic:
            return self.picture({'name': 'Picture', 'scene': self.scenic}, size, size, radius=self.d('radius/card'))
        return art.stand(self.kit, shape, glaze, size)

    def picture(self, item, w, h, share=.8, floor=.14, **props):
        return art.picture(self.kit, item, w, h, share, floor, **props)

    def slot(self, item, h, share=.8):
        """The picture as a component, for the Picture property of a card."""
        return art.component(self.kit, item, h, share)

    def badge(self, status, on=False):
        return self.kit.use('status', name_as=self.t['status'][status][0], Type='On colour' if on else 'Plain', Status=status.capitalize())

    def actions(self, *buttons, room=None, justify='start'):
        """Buttons side by side, or below each other over the whole width where their labels need more."""
        if room is not None and sum(natural(button, self.kit) for button in buttons) + 8 * (len(buttons) - 1) > room:
            # The main one stands on top.
            return col('Actions', *({**button, 'w': 'fill'} for button in (buttons if justify == 'start' else reversed(buttons))), gap=self.d(8), w='fill')
        return row('Actions', *buttons, gap=self.d(8), justify=justify, w='hug' if room is None else 'fill')

    def feature(self, name):
        """The product that illustrates a part of a page; the content says which."""
        return self.t['products'][self.t['landing'][f'{name}.picture']]

    def link(self, label, glyph=None):
        """A text action that ends on the edge of its column; a tertiary button would sit inside it."""
        return row(label, self.text(label, 'label/md', 'accent/text'), self.kit.icon(glyph, 16, 'Accent') if glyph else None, gap=self.d(4), h=44 if self.phone else 32)

    def status_bar(self, **props):
        """Space the phone keeps for itself, with time and battery."""
        ink = self.c('text/primary')
        signal = row('Signal', *({'type': 'RECTANGLE', 'name': 'Bar', 'size': [3, 3 + at * 3], 'radius': 1, 'fill': ink} for at in range(4)), gap=self.d(2), align='end')
        battery = row('Battery', {'type': 'RECTANGLE', 'name': 'Charge', 'size': [17, 8], 'radius': 2, 'fill': ink}, gap=0, padding=self.d(2), size=[24, 12], radius=self.d('radius/4'), stroke={'color': ink, 'width': 1, 'align': 'inside'})
        return row('Status bar', self.text(self.t['clock'], 'label/md', w='fill'), signal, battery, **{'gap': self.d(8), 'padding': [0, 28], 'w': 'fill', 'h': 44, 'fill': self.c('bg/surface'), **props})

    def avatar(self, initials, size='Medium'):
        return self.kit.use('avatar', {'Initials': initials}, Size=size)

    def segments(self, names, chosen=0, **props):
        # The segmented control has four labels.
        if len(names) > 4 or self.phone and sum(max(56, self.kit.wide(name, 'label/md') + 24) + 2 for name in names) > self.width - 80:
            return self.kit.use('select', {'Value': names[chosen], 'Show label': False, 'Show helper': False}, name_as='View', w='fill' if self.phone else 240, Filled='On')
        values = {f'Label {at + 1}': name for at, name in enumerate(names)}
        return self.kit.use('segmented', {**values, 'Show item 3': len(names) > 2, 'Show item 4': len(names) > 3}, name_as='View', Size=self.kit.size, Selected=SPOTS[chosen], **props)

    def tabs(self, names, chosen=0, room=None):
        """Tabs on one line. When they need more than the column, the row runs to the edge of the phone and a tab is cut there."""
        if len(names) > 5:
            raise ValueError(f'a row of tabs takes at most 5 names, got {len(names)}')
        room = room or self.room
        whole = sum(self.kit.wide(name, 'label/md') for name in names) + 24 * (len(names) - 1)
        values = {key: value for at in range(5) for key, value in ((f'Label {at + 1}', names[at] if at < len(names) else ''), (f'Show tab {at + 1}', at < len(names))) if not (key.startswith('Label') and at >= len(names)) and not (key.startswith('Show') and at < 2)}
        tabs = self.kit.use('tabs', values, w='fill', Selected=SPOTS[chosen])
        return self.bleed(col('Tabs area', tabs, gap=0, padding=[0, 0, 0, self.d(20)], w='fill')) if whole > room and self.phone else tabs

    def heading(self, title, lead=None, *actions, style='heading/lg', shown=False):
        """Page title with its actions. On a phone the top bar already names the page, so only the lead stays."""
        if self.phone and not shown:
            return self.text(lead, 'body/md', 'text/secondary', w='fill') if lead else None
        words = col('Heading', self.text(title, style, w='fill'), self.text(lead, 'body/md', 'text/secondary', w='fill') if lead else None, gap=self.d(12 if style.startswith(('display', 'heading/xl')) else 8), w='fill')
        if not actions:
            return words
        return col('Header', words, self.actions(*actions, room=self.width - 40), gap=self.d(16), w='fill') if self.phone else row('Header', words, self.actions(*actions), gap=self.d(24), align='start' if lead else 'center', w='fill')

    def field(self, label, value, family='input', state='Default', filled=True, helper=None, more=None, **props):
        values = {'Label': label, 'Value' if filled else 'Placeholder': value, 'Show helper': bool(helper), **(more or {})}
        if helper:
            values['Error text' if state.startswith('Error') else 'Helper text'] = helper
        return self.kit.use(family, values, name_as=label, State=state, Filled='On' if filled else 'Off', **{'w': 'fill', **props})

    def search(self, hint, w='fill', value=None, size=None):
        values = {'Show label': False, 'Show helper': False, 'Show leading icon': True, **({'Value': value, 'Show clear': True} if value else {'Placeholder': hint})}
        return self.kit.use('input', values, name_as='Search', w=w, Filled='On' if value else 'Off', Size=size or self.kit.size)

    def bottom(self, *children):
        """Bar at the end of a phone screen with the one action of the page, above the home indicator."""
        return col('Action bar', *children, gap=self.d(8), padding=[self.d(12), self.d(20), self.d(32), self.d(20)], w='fill', fill=self.c('bg/surface'), stroke=self.edge('top'))

    # Shells ------------------------------------------------------------------------------------------

    def arrange(self, parts):
        """The parts of the page that the content asks for; asked once, by the shell that has them."""
        wanted, self.sections = self.sections, ()
        return in_order(parts, wanted)

    def follows(self, name, before, usual):
        """Whether the part ``name`` comes right after ``before``; ``usual`` is the answer while the content does not say."""
        wanted = [str(part).casefold() for part in self.sections or ()]
        pair = [before.casefold(), name.casefold()]
        return before not in self.gone and (any(wanted[at:at + 2] == pair for at in range(len(wanted))) if wanted else usual)

    def root(self, *children, layout='column', fill='bg/canvas', fixed=False, **props):
        """The page. ``fixed`` is for app screens that scroll inside; other pages grow with their content."""
        return {'type': 'FRAME', 'name': f'{self.name}, {self.width}', 'layout': layout, 'gap': 0, 'w': self.width, **({'h': self.height} if fixed else {'minHeight': self.height}), 'fill': self.c(fill), 'clipsContent': True, **props,
                'children': [child for child in children if child]}

    def tall(self, fixed, taken):
        """Height of the main part: it fills a fixed page and has a floor on a growing one, where FILL has nothing to fill."""
        return {'h': 'fill'} if fixed else {'minHeight': self.height - taken}

    def admin(self, active, *main, title=None, flush=False, fixed=False, action=None, waiting=True):
        """Working screens: side navigation on a desktop, a top bar on a tablet, top and tab bar on a phone. ``action`` is ``(label, icon)`` for the top bar of the phone."""
        names, icons = zip(*self.t['admin'])
        main = self.arrange(main)
        main = self._edge_to_edge(main) if self.phone and not flush else main
        flush = flush or self.phone
        body = {'gap': self.d(self.pick(24, 32, 32)), 'padding': ([self.d(8), 0, self.d(32), 0] if self.phone and not fixed else 0) if flush else [self.d(self.pick(8, 32, 40)), self.d(self.pad), self.d(self.pick(32, 32, 40)), self.d(self.pad)], 'w': 'fill'}
        if self.phone:
            # Four places and More: the bar stays the same on every screen.
            shown = (OVERVIEW, ORDERS, MESSAGES, CALENDAR)
            short = self.t['bar']
            tabs = {key: value for at, glyph in enumerate([*(icons[place] for place in shown), 'menu']) for key, value in ((f'Label {at + 1}', short[at]), (f'Icon {at + 1}', f'icon/{glyph}'))}
            if max(self.kit.wide(name, 'caption') for name in short) * 1.06 > (self.width - 8) / 5 - 4:
                # Half a word says less than the icon alone.
                tabs['Show labels'] = False
            top = {'Title': title or names[active], 'Show action': bool(action), **({'Action icon': f'icon/{action[1]}'} if action else {})}
            return self.root(self.status_bar(), self.kit.use('top-bar', top, w='fill', Level='Root'), col('Content', *main, **{**body, **self.tall(fixed, 184)}),
                             self.kit.use('tab-bar', tabs, w='fill', Selected=SPOTS[shown.index(active) if active in shown else 4]), fill='bg/surface', fixed=fixed)
        user = self.t['user']
        if self.tablet:
            bar = row('Top bar', self.kit.use('icon-button', {'Icon': 'icon/menu'}, name_as='Menu'), row('Brand', self.kit.use('wordmark', name_as='Word mark'), gap=0, w='fill'), self.kit.use('icon-button', {'Icon': 'icon/bell'}, name_as='Notifications'), self.avatar(user['initials']),
                      gap=self.d(12), padding=[0, self.d(24)], w='fill', h=64, fill=self.c('bg/surface'), stroke=self.edge('bottom'))
            return self.root(bar, col('Content', *(self._plain(main)), **body, **self.tall(fixed, 64)), fixed=fixed)
        items = [self.kit.use('nav-item', {'Label': name, 'Icon': f'icon/{icon}', **({'Show count': True, 'Count': self.t['waiting']} if at == ORDERS and waiting else {})}, name_as=name, w='fill', State='Selected' if at == active else 'Default')
                 for at, (name, icon) in enumerate(self.t['admin'])]
        person = row('Account', self.avatar(user['initials']), col('Person', self.text(user['name'], 'body/md-strong', w='fill', maxLines=1), self.text(user['role'], 'body/sm', 'text/secondary', w='fill', maxLines=1), gap=0, w='fill'), self.kit.icon('chevron-up', 16, 'Muted'),
                     gap=self.d(12), padding=[self.d(8), self.d(12)], w='fill')
        main = self._plain(main)
        top = col('Navigation', self.brand(padding=[self.d(8), self.d(12)]), col('Places', *items, gap=self.d(2), w='fill'), gap=self.d(24), w='fill')
        side = col('Side navigation', top, person, gap=self.d(24), justify='between', padding=[self.d(20), self.d(12)], w=SIDE, h='fill', fill=self.c('bg/surface'), stroke=self.edge('right'))
        return self.root(side, col('Content', *main, **body, **self.tall(fixed, 0)), layout='row', align='start', fixed=fixed)

    @staticmethod
    def bleed(layer):
        """Marks a part whose rows reach both edges of a phone; their text keeps the page margin."""
        return {**layer, '_bleed': True}

    @staticmethod
    def _plain(children):
        for child in children:
            child.pop('_bleed', None)
        return children

    def _edge_to_edge(self, children):
        """Parts of a phone page: those that bleed stand alone, the ones between them share one inset column."""
        out = []
        for child in children:
            if child.pop('_bleed', False):
                out.append(child)
            elif out and out[-1].get('_inset'):
                out[-1]['children'].append(child)
            else:
                out.append({**col(child['name'], child, gap=self.d(24), padding=[0, self.d(self.pad)], w='fill'), '_inset': True})
        for part in out:
            part.pop('_inset', None)
        return out

    def brand(self, room=SIDE - 48, lines=2, **props):
        """The word mark in a narrow place. A long name gets two lines next to the sign instead of running over the edge; in a bar, which has one line, the sign stands alone."""
        if self.kit.wide(self.t['brand'], 'brand/md') + 28 <= room:
            return row('Brand', self.kit.use('wordmark', name_as='Word mark'), gap=0, w='fill', **props)
        from design_kit_blocks import mark
        wide, name = self.kit.wide, self.t['brand']
        if lines == 1:
            fits = wide(name, 'label/md') * 1.06 + 28 <= room
            return row('Brand', mark(self.kit), self.text(name, 'label/md', w='fill', maxLines=1) if fits else None, gap=self.d(8), w='fill', **props)
        # Smaller when a word is wider than the place or two lines cannot hold the name.
        small = max(map(wide, name.split()), default=0) * 1.2 > room - 28 or wide(name, 'brand/md') > 1.7 * (room - 28)
        return row('Brand', mark(self.kit), self.text(name, 'label/md' if small else 'brand/md', w='fill', maxLines=2), gap=self.d(8), align='start', w='fill', **props)

    def site(self, selected, *sections, fill='bg/surface', search=True):
        """Public pages: navigation bar, sections that span the page, footer."""
        sections = self.arrange(sections)
        names = self.t['nav']
        brand = min(240, self.kit.wide(self.t['brand'], 'brand/md')) + 28
        # 48 on both sides of the links and 76 for the two actions; their drawings, not their targets, end on the margin.
        if self.desktop and brand + sum(self.kit.wide(name, 'label/md') + 32 for name in names) - 32 + 172 <= self.width - 2 * self.side:
            values = {**{f'Link {at + 1}': name for at, name in enumerate(names)}, 'Show search': search}
            # The component has 32 of its own padding; the band around it brings the brand to the page margin.
            bar = row('Navigation band', self.kit.use('nav-bar', values, name_as='Navigation', w='fill', Selected=selected), gap=0, padding=[0, self.d(self.side - 32)], w='fill', fill=self.c('bg/surface'), stroke=self.edge('bottom'))
        elif brand > self.width - 2 * self.side - 96:
            size = {'Size': 'Large' if self.kit.size == 'Large' else 'Medium'}
            bar = row('Navigation', self.brand(self.width - 2 * self.side - 96, lines=1), *(self.kit.use('icon-button', {'Icon': f'icon/{icon}'}, name_as=name, **size) for icon, name in (self.kit.basket, ('menu', 'Menu'))), gap=0, padding=[self.d(8), self.kit.edge(self.side, size['Size']), self.d(8), self.d(self.side)], w='fill',
                      minHeight=64, fill=self.c('bg/surface'), stroke=self.edge('bottom'))
        else:
            bar = row('Navigation band', self.kit.use('site-bar', name_as='Navigation', w='fill'), gap=0, padding=[0, self.d(self.side - 20)], w='fill', fill=self.c('bg/surface'), stroke=self.edge('bottom'))
        foot = self.t['landing']['foot']
        whole = sum(self.kit.wide(part, 'body/sm') for part in foot) + 32 * len(foot) + brand
        level = whole <= self.width - 2 * self.side
        inset = 32 if level else 20
        footer = row('Footer band', self.kit.use('footer', {f'Line {at + 1}': part for at, part in enumerate(foot)}, name_as='Footer', w='fill', Layout='Row' if level else 'Column'), gap=0, padding=[0, self.d(max(0, self.side - inset))], w='fill', fill=self.c('bg/surface'), stroke=self.edge('top'))
        return self.root(bar, *sections, footer, fill=fill)

    # Tables ------------------------------------------------------------------------------------------

    def columns(self, rows, room, extra=0):
        """Widths of the five columns. Dates, states and sums always get what they need; when room runs short the customer goes under the item (width 0) before the item loses a letter."""
        names, fit = self.t['columns'], self.kit.fit
        cells = lambda at: [entry[at + 1] for entry in rows]
        date, state = max(fit(cells(2)), fit([names[2]], 'label/sm', 20)), max(fit([self.t['status'][entry[4]][0] for entry in rows], 'label/sm', 16), fit([names[3]], 'label/sm'))
        total = max(fit(cells(4), 'body/md'), fit([names[4]], 'label/sm'))
        item, customer = fit(cells(0), 'body/md-strong'), fit(cells(1))
        rest = room - extra - date - state - total
        if rest < item * .9 + customer:
            return ['fill', 0, date, state, total]
        # On a wide page every column gets some of the spare room, not only the first.
        spare = max(0, rest - item - customer)
        return ['fill', *(round(width + spare * share) for width, share in ((customer, .3), (date, .13), (state, .13), (total, .08)))]

    def orders(self, rows, select=(), check=False, sort=True, room=None, busy=False):
        """Orders as a table; where a table has no room the same facts become rows with the state under the name. ``busy`` keeps every line and shows bars for the text."""
        names, room = self.t['columns'], room or self.room
        wide = self.columns(rows, room, 44 if check else 0)
        if room < 560:
            lines = [self.order_row(entry, 'Selected' if at in select else 'Default') for at, entry in enumerate(rows)]
            return col('Orders', *(self.busy_row(entry, room) for entry in rows) if busy else self.ended(lines), gap=0, w='fill')
        use = self.kit.use
        head = [use('table-header', {'Label': name}, name_as=name, Align='Right' if at == 4 else 'Left', Sort='Descending' if at == 2 and sort else 'None', w=wide[at]) for at, name in enumerate(names) if wide[at]]
        if check:
            head.insert(0, use('table-check', name_as='Select all', State='Header', Checked='Mixed' if select else 'Off'))
        lines = []
        for at, entry in enumerate(rows):
            number, item, customer, date, status, total = entry
            state = 'Selected' if at in select else 'Default'
            box = use('table-check', name_as='Select', State=state, Checked='On' if at in select else 'Off') if check else None
            if busy:
                bars = [self.busy_cell(name, width, [(share, 'body/md'), *([(.3, 'body/sm')] if place == 0 else [])], place == 4) for place, (name, width, share) in enumerate(zip(names, wide, (.5, .6, .6, .7, .6))) if width]
                lines.append(row('Loading row', box, *bars, gap=0, w='fill'))
                continue
            status = {'Status': self.kit.path('status', {'Type': 'On colour' if at in select else 'Plain', 'Status': status.capitalize()})}
            self.kit.need('status')
            lines.append(row(number, box, use('table-cell', {'Text': item, 'Detail': number if wide[1] else self.facts(number, customer)}, name_as=names[0], w='fill', Type='Title', State=state),
                             use('table-cell', {'Text': customer}, name_as=names[1], w=wide[1], State=state) if wide[1] else None, use('table-cell', {'Text': date}, name_as=names[2], w=wide[2], Type='Muted', State=state),
                             use('table-cell', status, name_as=names[3], w=wide[3], Type='Status', State=state), use('table-cell', {'Text': total}, name_as=names[4], w=wide[4], Type='Number', State=state), gap=0, w='fill'))
        return col('Orders', row('Header', *head, gap=0, w='fill'), *lines[:-1], *({**line, 'children': self.ended(line['children'], all=True)} for line in lines[-1:]), gap=0, w='fill')

    @staticmethod
    def ended(layers, all=False):
        """The last of a list has no rule: the edge of the panel or the next part ends it."""
        return [{**layer, 'strokes': []} if all or at == len(layers) - 1 else layer for at, layer in enumerate(layers)]

    # While it loads ----------------------------------------------------------------------------------

    def bar(self, width, style, high=None):
        """A bar in the line box of the text it stands for, so that nothing moves when the text arrives."""
        line = self.kit.line(style)
        return row('Text line', frame('Bar', w=round(width), h=high or round(line * .5), radius=self.d('radius/4'), fill=self.c('fill/neutral')), gap=0, h=line)

    def busy_cell(self, name, width, bars, right=False):
        whole = 280 if width == 'fill' else width - 24
        return col(name, *(self.bar(whole * share, style) for share, style in bars), gap=0, justify='center', align='end' if right else 'start', padding=[0, self.d(12)], w=width, h=56 if self.kit.px('row') >= 48 else 40, stroke=self.edge('bottom'))

    def busy_row(self, entry, room):
        """The narrow order row as bars."""
        head = row('Head', row('Item', self.bar(room * .42, 'body/md'), gap=0, w='fill'), self.bar(64, 'body/md'), gap=self.d(12), w='fill')
        return col('Loading row', head, self.bar(room * .5, 'body/sm'), row('State', frame('Badge', size=[64, 20], radius=self.d('radius/tag'), fill=self.c('fill/neutral')), self.bar(48, 'body/sm'), gap=self.d(8)), gap=self.d(4), padding=[self.d(12), self.d(20)], w='fill', stroke=self.edge('bottom'))

    def order_row(self, entry, state='Default', width='Narrow'):
        number, item, customer, date, status, total = entry
        self.kit.need('status')
        kind = 'On colour' if state == 'Selected' else 'Plain'
        return self.kit.use('order-row', {'Item': item, 'Detail': self.facts(number, customer), 'Date': date, 'Total': total, 'Status': self.kit.path('status', {'Type': kind, 'Status': status.capitalize()})}, name_as=number, w='fill', Width=width, State=state)
