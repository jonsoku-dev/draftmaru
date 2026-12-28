#!/usr/bin/env python3
"""Craft lint over a design-look snapshot (the flat node list the Figma bridge returns).

Thresholds, severities and sources live in ``library/design-ops/craft.json``. A profile decides which rules apply,
so a sober dashboard is not punished for equal cards. Findings carry the node id, the measured and the expected
value and, when the repair is deterministic, a design-ops operation. Reads JSON only; never talks to Figma.
"""
import sys
if __name__ == '__main__':
    sys.dont_write_bytecode = True
    import host_versions
    host_versions.use_environment()

import argparse
from collections import Counter, defaultdict
import copy
import json
import math
from pathlib import Path
import re

import design_craft as dc
from design_lint_sample import sample_texts
from design_lint_snapshot import (
    BOXES, FRAMES, GLYPHS, PAINTED, Snapshot, box_around, layout_of, line_px, main_size, num, over, paint_colors, paints, plain, radii, rgb,
    script_of, segments, shadows, solid, solid_paint, text_em, track_em, variable_tokens,
)

SEVERITIES = ('error', 'warn', 'advice')
WEIGHT = {'error': 12, 'warn': 4, 'advice': 1}
CORNERS = ('topLeftRadius', 'topRightRadius', 'bottomRightRadius', 'bottomLeftRadius')
PADS = ('paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft')
DEFAULT_NAME = re.compile(r'(Frame|Group|Rectangle|Ellipse|Vector|Line|Polygon|Star|Component|Section|Image|프레임|그룹|직사각형|타원|벡터|フレーム|グループ|長方形|楕円形)(?: ?\d+)?')
JUNK = re.compile(r'lorem|ipsum|dolor sit|asdf|qwerty|\bfoo\b|\b(?:test ){1,}test\b|x{4,}|injected failure|로렘|입숨|ㅁㄴㅇㄹ|ダミーテキスト|ああああ', re.I)
STOCK = re.compile(r'(button|heading|subtitle|list item|menu item|placeholder|your text here|type something|todo|tbd|test|john doe|jane doe|홍길동|버튼|제목)(?: ?\d+)?', re.I)
STOCK_REPEATED = re.compile(r'(title|label|text|description|item|name|내용|텍스트)(?: ?\d+)?', re.I)
NUMERIC = re.compile(r'[\s+\-−(]*[$€£¥₩]?\s?\d[\d,. ]*\s?(?:%|k|m|b|bn|원|円|만|억|ms|pt|px)?\)?', re.I)
CHROME = re.compile(r'\b(header|nav|navbar|navigation|toolbar|dialog|modal|sheet|drawer|sidebar|side panel|footer|toast|banner|헤더|푸터|다이얼로그|사이드바)\b', re.I)
DISABLED = re.compile(r'disabled|inactive|비활성|無効', re.I)
STATE_PROP = re.compile(r'\bstate\b|상태|状態', re.I)
SWITCHED = re.compile(r'\b(?:disabled|enabled)\b|비활성|無効', re.I)
OPENING = ('「', '『', '（', '【', '《', '〈')
CHOSEN = re.compile(r'\b(?:selected|checked|current|active|today)\b|선택|選択', re.I)
FIGURE = re.compile(r'[\d.,:%+\-−/$€£¥₩원円만억\s]')


class Lint:
    def __init__(self, nodes, profile, theme, tokens):
        craft = dc.craft()
        options = {'surface': profile} if isinstance(profile, str) else dict(profile or {})
        unknown = set(options) - {'surface', 'platform', 'ignore'}
        self.surface, self.platform = options.get('surface', 'product'), options.get('platform', 'web')
        self.notes = []
        if unknown or self.surface not in craft['profiles']['surface'] or self.platform not in craft['profiles']['platform']:
            raise ValueError(f'Unknown lint profile {profile!r}; surface is one of {", ".join(craft["profiles"]["surface"])}, '
                             f'platform one of {", ".join(craft["profiles"]["platform"])}, plus an ignore list')
        self.ignore = set(options.get('ignore', ()))
        if self.ignore - set(craft['rules']):
            raise ValueError(f'Unknown rule in ignore: {", ".join(sorted(self.ignore - set(craft["rules"])))}')
        self.craft, self.rules = craft, craft['rules']
        platform = craft['profiles']['platform'][self.platform]
        self.limits = {**craft['profiles']['surface'][self.surface], **{k: v for k, v in platform.items() if k != 'target'}}
        self.target = self.limits.get('target', platform['target']) if self.platform == 'web' else platform['target']
        self.snap = Snapshot(nodes)
        self.only = self.limits.get('only')
        self.brand_hue = dc.rgb_to_oklch(dc.parse_color(theme['brand']))[2] if theme else None
        self.tokens = tokens if tokens is not None else dc.tokens(theme) if theme else []
        self.token_names = {t['ref']: t.get('name', t['ref']) for t in self.tokens}
        self.by_mode = {}
        self.findings = []

    def on(self, rule):
        severity = self.rules[rule]['severity']
        if isinstance(severity, dict):
            severity = severity.get(self.surface, severity['default'])
        return None if rule in self.ignore or self.only and rule not in self.only else severity

    def value(self, rule):
        return self.rules[rule].get('values', {})

    def add(self, rule, node, measured, expected, fix=None, severity=None, message=None, nodes=None):
        level = self.on(rule)
        # A context row is a layer around the inspected ones: it is there to show the background, not to be judged.
        if level is None or node.get('context'):
            return
        self.findings.append({'rule': rule, 'severity': severity or level, 'node': node['id'], 'name': node.get('name', ''), 'measured': measured,
                              'expected': expected, 'message': message or self.rules[rule]['title'], **({'nodes': nodes} if nodes else {}),
                              **({'fix': fix} if fix and not self.snap.inner(node) else {})})

    def run(self):
        for check in (self.contrast, self.ui_contrast, self.text_box, self.cut_art, self.target_overlap, self.type_rules, self.type_system, self.spacing, self.stacks, self.alignment,
                      self.radius, self.strokes, self.shadow, self.targets, self.primary, self.names, self.unbound, self.auto_layout, self.tables,
                      self.content, self.dark, self.states, self.motion, self.tells, self.palette):
            check()
        order = {s: i for i, s in enumerate(SEVERITIES)}
        # Screens first: a component sheet has its own findings, and they repeat what its instances show on the screens.
        self.findings.sort(key=lambda f: (self.snap.in_component(self.snap.by_id[f['node']]), order[f['severity']], self.snap.order[f['node']]))
        self.judge_by_eye()
        counts = Counter(f['severity'] for f in self.findings)
        by_rule = defaultdict(list)
        for f in self.findings:
            by_rule[f['rule']].append(WEIGHT[f['severity']])
        # Repeats of one rule count logarithmically: a long table must not lose to a short bad poster.
        penalty = sum(max(w) * (1 + math.log2(len(w))) for w in by_rule.values())
        return {'profile': {'surface': self.surface, 'platform': self.platform, 'ignore': sorted(self.ignore)}, 'nodes': len(self.snap.nodes),
                'score': round(100 * math.exp(-penalty / 80), 1), 'counts': {s: counts[s] for s in SEVERITIES}, 'findings': self.findings, **({'notes': self.notes} if self.notes else {})}

    def judge_by_eye(self):
        if not self.only:
            return
        layers = [n for n in self.snap.nodes if self.snap.shown[n['id']] and (
            n.get('blendMode', 'NORMAL') not in ('NORMAL', 'PASS_THROUGH') or any(p.get('gradientStops') for field in ('fills', 'strokes') for p in paints(n, field)))]
        if layers:
            self.say('judge by eye: blend modes and gradients', layers)

    def say(self, what, layers):
        names = list(dict.fromkeys(n.get('name', '') or n['id'] for n in layers))
        self.notes.append(f"{what}: {len(layers)} layer{'s' if len(layers) > 1 else ''} ({', '.join(names[:5])}{', ...' if len(names) > 5 else ''})")

    # --- tokens -------------------------------------------------------------------------------------

    def tokens_at(self, node):
        """Tokens with the value they have where ``node`` stands. ``sure`` is False when its mode cannot be told and the value depends on it."""
        chosen = self.snap.modes[node['id']]
        key = tuple(sorted(chosen.items()))
        if key not in self.by_mode:
            rows = self.by_mode[key] = []
            for token in self.tokens:
                if 'at' in token:
                    value, sure = token['at'](chosen)
                    rows.append({**token, 'value': value, 'sure': sure and value is not None})
                    continue
                values = token.get('values') or {}
                own = chosen.get(token.get('collection'))
                mode = own if own in values else next((name for name in chosen.values() if name in values), None)
                sure = mode is not None or not chosen or len(set(values.values())) < 2
                rows.append({**token, 'value': values.get(mode, token['value']), 'sure': sure})
        return self.by_mode[key]

    # --- colour -------------------------------------------------------------------------------------

    def disabled(self, node):
        """A State property counts on every layer around, a name only on the layer and its control: a screen called "Inactive users" is not disabled."""
        above, screen = self.snap.ancestors(node), self.snap.screen[node['id']]
        near = next((a for a in above if a['type'] in ('INSTANCE', 'COMPONENT') or self.snap.kind(a)), None)
        for n in (node, *above):
            if (n is node or n is near) and (n['id'] != screen or self.snap.kind(n)) and DISABLED.search(n.get('name', '')):
                return True
            for key, value in self.snap.settings(n).items():
                if STATE_PROP.search(key) and DISABLED.search(value) or (switch := SWITCHED.search(key)) and value.lower() in (('false', 'off', 'no') if switch[0].lower() == 'enabled' else ('true', 'on', 'yes')):
                    return True
        return False

    def ink_part(self, node):
        """Where the glyphs are inside a text box that may be much wider than its text."""
        w, h = node.get('w', 0), node.get('h', 0)
        if ink := node['text'].get('ink'):
            return max(0, ink[0]), 0, min(w, ink[0] + ink[2]) - max(0, ink[0]), h
        wide = min(w, max(text_em(line) for line in node['text']['characters'].split('\n')) * main_size(node))
        align = node['text'].get('align', 'LEFT')
        x = w - wide if align == 'RIGHT' else (w - wide) / 2 if align == 'CENTER' else 0
        # The left half of a full-width opening bracket is empty.
        return (x + wide / 2, 0, wide / 2, h) if node['text']['characters'] in OPENING else (x, 0, wide, h)

    def ink_box(self, node):
        return self.snap.part(node, *self.ink_part(node))

    def behind(self, node, part):
        layers = self.snap.rows(node, *part)
        x, y, w, h = part
        colors, image, known = [], False, True
        for u in (.04, .27, .5, .73, .96):
            for v in (.2, .5, .8):
                found, guess, covered = self.snap.backdrop(self.snap.corners(node, x + w * u, y + h * v, 0, 0)[0], layers)
                image, known = image or guess, known and (covered or self.snap.grounded[node['id']])
                colors += [c for c in found if c not in colors]
        if self.snap.blended[node['id']] or any(self.snap.blended[n['id']] for n in layers):
            known = None
        return colors, image, known

    def carrier(self, node):
        """The filled control or strong colour patch a text stands on, if one solid layer decides its background."""
        part = self.ink_part(node)
        for n in reversed(self.snap.rows(node, *part)):
            if paints(n) and all(self.snap.holds(n['id'], point, .5) for point in self.snap.corners(node, *part)):
                return n if len(paints(n)) == 1 and (color := solid(n)) and self.snap.alpha[n['id']] == 1 and dc.rgb_to_oklch(color)[1] >= .08 else None
        return None

    def fill_fix(self, node, ink, back, need):
        """A white label on a brand colour stays white: the fill gives way, not the label. Returns (how, fix) or None."""
        if dc.rgb_to_oklch(ink)[1] >= .06 or max(dc.rgb_to_oklch(b)[1] for b in back) < .08:
            return None
        box = self.carrier(node)
        if box is None:
            return 'a calmer background behind the text; the text keeps its colour', None
        how = f"a {'darker' if dc.luminance(ink) > .4 else 'lighter'} fill on {box.get('name') or box['id']}; the label keeps its colour"
        paint = paints(box)[0]
        if self.snap.inner(box) or (paint.get('boundVariables') or {}).get('color') or (box.get('styles') or {}).get('fill'):
            return f'{how} (change the token or the main component)', None
        lightness, chroma, hue = dc.rgb_to_oklch(solid(box))
        step = -.01 if dc.luminance(ink) > .4 else .01
        level = next((lightness + step * at for at in range(1, 100) if 0 <= lightness + step * at <= 1 and dc.contrast(dc.to_hex(dc.oklch_to_rgb(lightness + step * at, chroma, hue)), ink) >= need), None)
        return None if level is None else (how, {'op': 'set', 'target': box['id'], 'props': {'fills': [solid_paint(dc.to_hex(dc.oklch_to_rgb(level, chroma, hue)))]}})

    def contrast(self):
        limit, dark, blended = self.value('contrast-text'), [], []
        for node in self.snap.texts:
            if node.get('context') or self.disabled(node):
                continue
            back, image, known = self.behind(node, self.ink_part(node))
            if not known:
                (blended if known is None else dark).append(node)
                continue
            alpha, segs = self.snap.alpha[node['id']], list(segments(node))
            for seg in segs:
                fills = [p for p in seg['fills'] if isinstance(p, dict) and p.get('visible', True) is not False]
                if not fills or not seg['chars'].strip():
                    continue
                inks, _ = paint_colors(fills[-1])
                large = seg['fontSize'] >= limit['largeSize'] or seg['fontSize'] >= limit['largeBoldSize'] and seg['fontWeight'] >= limit['largeBoldWeight']
                need = limit['large'] if large else limit['normal']
                ratio, worst = min((dc.contrast(over(ink, a * alpha, b), b), dc.to_hex(b)) for ink, a in inks for b in back)
                if ratio >= need:
                    continue
                measured = {'ratio': math.floor(ratio * 100) / 100, 'background': worst, 'text': seg['chars'].strip()[:40]}
                if image:
                    self.add('contrast-image', node, measured, {'ratio': need, 'how': 'scrim or solid surface behind the text'})
                    continue
                want, fix = {'ratio': need}, None
                if fills[-1]['type'] == 'SOLID' and alpha == 1 and (turn := self.fill_fix(node, inks[0][0], back, need)):
                    want['how'], fix = turn
                elif fills[-1]['type'] == 'SOLID' and alpha == 1 and not seg.get('fillStyleId') and not (node.get('styles') or {}).get('fill') and (color := self.readable(node, inks[0][0], back, need)):
                    fix = self.text_fix(node, segs, seg, {'fills': [color]})
                self.add('contrast-text', node, measured, want, fix)
        if dark:
            self.say('contrast not checked, background unknown (inspect the layer that holds them)', dark)
        if blended:
            self.say('contrast not checked, judge by eye: text on or in a blend mode', blended)

    def readable(self, node, ink, back, need):
        """Nearest passing text token of the same hue (a pink never becomes "danger"), else the same hue and chroma at the nearest passing lightness."""
        lightness, chroma, hue = dc.rgb_to_oklch(ink)
        passes = lambda color: all(dc.contrast(color, b) >= need for b in back)
        def same_role(token):
            _, c, h = dc.rgb_to_oklch(dc.parse_color(token['value']))
            return c < .06 if chroma < .04 else c >= .04 and abs((h - hue + 180) % 360 - 180) <= 25
        named = [t for t in self.tokens_at(node) if t['sure'] and t['type'] == 'COLOR' and 'TEXT_FILL' in t.get('scopes', ()) and not re.search(r'on-|inverse|disabled', t.get('name', ''))
                 and same_role(t) and passes(t['value'])]
        if named:
            # A status colour says something; where the brand has the same hue, the brand is meant.
            near = min(named, key=lambda t: (bool(re.search(r'(^|/)(success|warning|danger|info)/', t.get('name', ''))), sum((p - q) ** 2 for p, q in zip(dc.parse_color(t['value']), ink))))
            return {'type': 'SOLID', 'color': {'$var': near['ref']}}
        for step in range(1, 101):
            for level in (lightness - step / 100, lightness + step / 100):
                if 0 <= level <= 1 and passes(color := dc.to_hex(dc.oklch_to_rgb(level, chroma, hue))):
                    return solid_paint(color)
        return None

    def ui_contrast(self):
        limit = self.value('contrast-ui')
        for node in self.snap.nodes:
            i = node['id']
            glyph = node['type'] in GLYPHS and max(node.get('w', 0), node.get('h', 0)) <= limit['iconMaxSize']
            if not self.snap.shown[i] or i in self.snap.art or not (glyph or self.snap.kind(node) == 'input') or self.disabled(node):
                continue
            inks = [c for field in ('strokes', 'fills') if (c := solid(node, field)) is not None]
            if not inks:
                continue
            back, image, known = self.behind(node, (0, 0, node.get('w', 0), node.get('h', 0)))
            if not known:
                continue
            ratio = max(min(dc.contrast(over(ink, self.snap.alpha[i], b), b) for b in back) for ink in inks)
            if ratio < limit['min'] and not image:
                self.add('contrast-ui', node, {'ratio': math.floor(ratio * 100) / 100}, {'ratio': limit['min']})

    # --- text ---------------------------------------------------------------------------------------

    def text_fix(self, node, segs, seg, props):
        if len(segs) == 1:
            return {'op': 'set', 'target': node['id'], 'props': props}
        return {'op': 'text-range', 'target': node['id'], 'ranges': [{'start': seg['start'], 'end': seg['end'], 'props': props}]}

    def lines(self, node, size, line, taller=0):
        """Rendered line count: exact from an auto-height box or from its letters, else estimated. ``taller``: what the highest part of the text adds to a line of this height."""
        text, h = node['text'], node.get('h', 0)
        if text.get('autoResize') in ('WIDTH_AND_HEIGHT', 'HEIGHT'):
            return max(1, round((h - taller) / line))
        if ink := text.get('ink'):
            return max(1, round((ink[3] - size * .9) / line) + 1)
        w = max(1, node.get('w', 1))
        return sum(max(1, math.ceil(text_em(p) * size / w)) for p in text['characters'].split('\n'))

    def text_box(self):
        snap = self.snap
        for node in snap.texts:
            text, w, h = node['text'], node.get('w', 0), node.get('h', 0)
            segs = list(segments(node))
            size, line = main_size(node), max(line_px(s) for s in segs)
            if node.get('hasMissingFont'):
                self.add('missing-font', node, segs[0].get('fontName'), 'an installed font')
            slack = self.value('text-clipped')['slack']
            fixed = text.get('autoResize') in ('NONE', 'TRUNCATE')
            need_h = self.lines(node, size, line) * line
            cut = fixed and (need_h > h * slack and need_h - h > line * .5)
            words = text['characters'].strip()
            if text.get('truncation') == 'ENDING' or text.get('autoResize') == 'TRUNCATE':
                room = w * (text.get('maxLines') or max(1, h // line))
                if text_em(text['characters']) * size > room * self.value('text-truncated')['slack']:
                    if self.figure(words):
                        self.add('number-truncated', node, {'text': words, 'width': plain(w)}, 'the whole number: a wider column or a shorter unit')
                    else:
                        self.add('text-truncated', node, {'characters': len(text['characters']), 'width': plain(w)}, 'full text, or a tooltip for the rest')
            elif cut:
                self.add('text-clipped', node, {'boxHeight': plain(h), 'textHeight': plain(need_h)}, 'a box that grows with its text',
                         {'op': 'set', 'target': node['id'], 'props': {'textAutoResize': 'HEIGHT'}})
            else:
                left, _, wide, _ = self.ink_part(node)
                for clip in snap.cut[node['id']]:
                    beyond, touches = self.outside(clip, snap.corners(node, left, 0, wide, min(h, need_h)))
                    if beyond > 2 and touches:
                        self.add('text-clipped', node, {'cutBy': plain(beyond), 'clippedBy': clip}, 'text inside its clipping parent', severity='warn')
                        break
            if size >= self.value('figure-wrapped')['minSize'] and '\n' not in words and self.figure(words) and self.lines(node, size, line) > 1:
                self.add('figure-wrapped', node, {'text': words, 'lines': self.lines(node, size, line)}, 'one line: a smaller size or a wider box')
        share = self.value('text-overlap')['share']
        boxes = sorted(((n, box) for n in snap.texts if (box := snap.visible_part(n, self.ink_box(n)))), key=lambda row: row[1][1])
        for index, (node, (x, y, w, h)) in enumerate(boxes):
            for other, (a, b, c, d) in boxes[index + 1:]:
                if b >= y + h:
                    break
                area = max(0, min(x + w, a + c) - max(x, a)) * max(0, min(y + h, b + d) - max(y, b))
                if area > 0 and (snap.slanted(node) or snap.slanted(other)):
                    parts = [(n, snap.corners(n, *self.ink_part(n))) for n in (node, other)]
                    area, (w, h), (c, d) = snap.shared(*parts), self.ink_part(node)[2:], self.ink_part(other)[2:]
                if area > share * max(1, min(w * h, c * d)) and snap.screen[node['id']] == snap.screen[other['id']]:
                    self.add('text-overlap', other, {'overlaps': node['id'], 'area': plain(area)}, 'no overlap', nodes=[node['id'], other['id']])

    @staticmethod
    def figure(words):
        """A key figure: mostly digits, with its unit."""
        return 2 <= len(words) <= 24 and any(c.isdigit() for c in words) and len(FIGURE.findall(words)) >= .6 * len(words)

    def outside(self, clip, corners):
        """How far a shape runs out of a layer that cuts it, on the side where that is most, and whether it touches the layer at all."""
        x, y, w, h = box_around([self.snap.local(clip, point) for point in corners])
        c, d = (self.snap.by_id[clip].get(side, 0) for side in 'wh')
        return max(-x, x + w - c, -y, y + h - d), x < c and x + w > 0 and y < d and y + h > 0

    def cut_art(self):
        """Icons and drawings that lose an edge to a frame. A drawing that runs far out of its frame is a bleed and stays quiet."""
        snap, limit = self.snap, self.value('art-cut')
        drawing = snap.drawing
        for node in snap.nodes:
            parent = snap.parent(node)
            if not snap.shown[node['id']] or not drawing[node['id']] or node['type'] == 'LINE' or not parent or drawing[parent['id']] and not parent.get('clips') or not snap.cut[node['id']] or node.get('mask'):
                continue
            cut = snap.by_id[snap.cut[node['id']][-1]]
            (x, y, w, h), c, d = box_around([snap.local(cut['id'], point) for point in snap.corners(node)]), cut.get('w', 0), cut.get('h', 0)
            sides = [(-x, w), (x + w - c, w), (-y, h), (y + h - d, h)]
            lost = max(sides, key=lambda row: row[0])
            if min(w, h) > 0 and limit['minPx'] < lost[0] <= limit['maxShare'] * lost[1]:
                self.add('art-cut', node, {'cutBy': plain(lost[0]), 'clippedBy': snap.cut[node['id']][-1]}, 'the whole drawing inside its frame, or a clear bleed')

    def type_rules(self):
        craft, min_rule, scale = self.craft, self.value('text-min-size'), self.value('type-scale')['published']
        track, wide = self.value('tracking'), self.value('measure')
        scale_limit, snap_box = self.value('type-scale')['displaySize'], lambda n: self.snap.box[self.snap.screen[n['id']] or n['id']]
        for node in self.snap.texts:
            if self.snap.inner(node):
                continue
            segs = list(segments(node))
            script = script_of(node['text']['characters'])
            chars, tall = len(node['text']['characters']), max(map(line_px, segs))
            low = min(map(line_px, [seg for seg in segs if seg['chars'].strip()] or segs))
            for seg in segs:
                if not seg['chars'].strip():
                    continue
                size, line = seg['fontSize'], line_px(seg)
                family = (seg.get('fontName') or {}).get('family', '')
                styled = bool(seg.get('textStyleId') or set(seg.get('boundVariables') or ()) & {'fontSize', 'lineHeight', 'letterSpacing'} or (node.get('styles') or {}).get('text'))
                count = self.lines(node, size, line, tall - line)
                paragraph = count >= 2 or chars > min_rule['paragraphChars']
                floor = self.limits['bodyMin'] if paragraph else self.limits['captionMin']
                goal = size
                if size < floor or size not in scale and not styled:
                    goal = min((s for s in scale if s >= floor), key=lambda s: (abs(s - size), -s))
                lead = {'unit': 'PIXELS', 'value': dc.leading(goal, script, paragraph)}
                # The size and tracking of display type are a decision, not a slip; the finding stays, the fix file leaves them alone.
                fix = lambda **props: None if styled or self.only or max(size, goal) > scale_limit else self.text_fix(node, segs, seg, props)
                if self.only:
                    short = min(snap_box(node)[2:]) or 0
                    floor = goal = max(floor, math.ceil(short * self.value('text-min-size')['graphicShare']))
                if size < floor:
                    self.add('text-min-size', node, plain(size), floor, fix(fontSize=goal, lineHeight=lead), 'error' if size < min_rule['floor'] else None)
                elif goal != size and size <= scale[-1]:
                    self.add('type-scale', node, plain(size), goal, fix(fontSize=goal, lineHeight=lead))
                if count >= 2:
                    band = next(b for b in dc.leading_spec(script)['bands'] if size <= b['to'])['lint']
                    ratio = line / size
                    if (seg.get('lineHeight') or {'unit': 'AUTO'}) == {'unit': 'AUTO'}:
                        self.add('line-height-auto', node, 'AUTO', lead['value'], fix(lineHeight=lead))
                    elif not band[0] - .005 <= ratio <= band[1] + .005:
                        self.add('line-height', node, round(ratio, 2), {'range': band, 'px': lead['value']}, fix(lineHeight=lead))
                self.check_tracking(node, seg, script, family, track, fix, goal)
            em = text_em(node['text']['characters']) / max(1, chars)
            size, width = main_size(node), node.get('w', 0)
            fits = '\n' not in node['text']['characters'].strip() and sum(text_em(seg['chars']) * seg['fontSize'] for seg in segs) < width * .9
            count = 1 if fits else self.lines(node, size, low, tall - low)
            longest = max(map(len, node['text']['characters'].splitlines()))
            per_line = min(longest, width / (size * em)) if em else 0
            limit = wide['latin'] if script == 'latin' else wide['cjk']
            if count >= 2 and per_line > limit * wide['slack']:
                best = round((65 * .5 if script == 'latin' else 36) * size)
                in_flow = layout_of(self.snap.parent(node) or {}) and not node.get('absolute')
                props = {'maxWidth': best} if in_flow else {'textAutoResize': 'HEIGHT', 'width': best}
                self.add('measure', node, {'charactersPerLine': round(per_line)}, {'max': limit, 'width': best}, {'op': 'set', 'target': node['id'], 'props': props})

    def check_tracking(self, node, seg, script, family, limit, fix, goal):
        em, size = track_em(seg), seg['fontSize']
        want = dc.tracking(goal, script, family)
        text = seg['chars']
        caps = seg.get('textCase') in ('UPPER', 'SMALL_CAPS_FORCED') or text.isupper() and script == 'latin' and sum(c.isalpha() for c in text) > 2
        if caps and size <= limit['bodySize']:
            bad = not -.01 <= em <= limit['capsMax'] + .001
            want = max(want, .04)
        elif script != 'latin':
            low, high = self.craft['type']['tracking'][script]['lint']
            bad = not low - .001 <= em <= high + .001
        elif size <= limit['bodySize']:
            bad = not limit['floor'] <= em <= limit['bodyMax']
        else:
            # Display text set at 0 is common and harmless next to loose or crushed tracking, so only the outer side warns.
            bad = em < limit['floor'] or em > max(want, 0) + limit['tolerance']
        if bad and len(text) > 1:
            value = {'unit': 'PERCENT', 'value': round(want * 100, 1)}
            self.add('tracking', node, {'em': round(em, 3), 'size': plain(size)}, {'em': round(want, 3)}, fix(letterSpacing=value))

    def type_system(self):
        by_screen = defaultdict(list)
        for node in self.snap.texts:
            if self.snap.screen[node['id']] and not (self.snap.in_component(node) and self.snap.by_id[self.snap.screen[node['id']]]['type'] != 'FRAME'):
                by_screen[self.snap.screen[node['id']]] += [(node, s) for s in segments(node) if s['chars'].strip()]
        for screen, rows in by_screen.items():
            root = self.snap.by_id[screen]
            weight = Counter()
            for _, seg in rows:
                weight[seg['fontSize']] += len(seg['chars'])
            sizes = sorted(weight)
            if len(sizes) > self.limits['maxSizes']:
                self.add('type-count', root, [plain(s) for s in sizes], {'max': self.limits['maxSizes']})
            known, ratio = self.value('type-scale')['published'], self.value('type-step')['minRatio']
            close = [[plain(a), plain(b)] for a, b in zip(sizes, sizes[1:]) if b / a < ratio and (a not in known or b not in known)]
            if close:
                self.add('type-step', root, close, {'minRatio': ratio})
            body = max([s for s in sizes if s <= 24] or sizes[:1], key=lambda s: (weight[s], -s))
            if len(rows) >= self.value('type-hierarchy')['minTexts'] and sizes[-1] / body < self.limits['hierarchy']:
                self.add('type-hierarchy', root, round(sizes[-1] / body, 2), {'minRatio': self.limits['hierarchy']})
            weights = {s['fontWeight'] for _, s in rows}
            families = {f for _, s in rows if (f := (s.get('fontName') or {}).get('family')) and 'mono' not in f.lower()}
            if len(weights) > self.value('type-weights')['max']:
                self.add('type-weights', root, sorted(weights), self.value('type-weights'))
            if len(families) > self.value('type-families')['max']:
                self.add('type-families', root, sorted(families), self.value('type-families'))

    # --- space --------------------------------------------------------------------------------------

    def own(self, *types):
        """Visible nodes whose structure can be edited here, not inside an instance."""
        return [n for n in self.snap.nodes if n['type'] in types and self.snap.shown[n['id']] and not self.snap.inner(n)]

    def spacing(self):
        space = self.craft['space']
        scale = sorted({*space['scale'], *(t['value'] for t in self.tokens if t['type'] == 'FLOAT' and 'GAP' in t.get('scopes', ()))})
        allowed = {*scale, *space['lintExtra']}
        seen = []
        for node in self.own(*FRAMES):
            layout = layout_of(node)
            kids = self.snap.kids(node)
            bound = node.get('bound') or {}
            if not layout:
                if (grid := node.get('layout') or {}).get('mode') == 'GRID':
                    self.check_scale(node, {'gridRowGap': grid.get('rowGap'), 'gridColumnGap': grid.get('columnGap'), **dict(zip(PADS, grid.get('pad') or ()))}, bound, scale, allowed)
                continue
            pad = layout.get('pad') or [0, 0, 0, 0]
            between = str(layout.get('primary', '')).startswith('SPACE_')
            fields = {} if kids and all(k['id'] in self.snap.art for k in kids) else dict(zip(PADS, pad))  # a picture stands where it looks right
            if len(kids) > 1 and not between:
                fields['itemSpacing'] = layout.get('gap', 0)
                seen.append(layout.get('gap', 0))
            if layout.get('wrap') == 'WRAP' or layout.get('wrap') is True:
                fields['counterAxisSpacing'] = layout.get('crossGap') or 0
            self.check_scale(node, fields, bound, scale, allowed)
            sides = (3, 1) if layout['mode'] == 'HORIZONTAL' else (0, 2)
            gap = fields.get('itemSpacing', 0)
            edge = min(pad[s] for s in sides)
            if len(kids) > 1 and 0 < edge < gap and node['id'] != self.snap.screen[node['id']] and self.snap.surface(node) and not self.snap.kind(node):
                goal = next((s for s in scale if s >= gap), gap)
                self.add('proximity', node, {'padding': plain(edge), 'gap': plain(gap)}, {'padding': goal},
                         {'op': 'set', 'target': node['id'], 'props': {PADS[s]: goal for s in sides}})
            parent = self.snap.parent(node)
            outer = layout_of(parent) if parent else None
            if (outer and outer['mode'] == layout['mode'] and len(kids) > 1 and len(self.snap.kids(parent)) > 1 and not between
                    and not str(outer.get('primary', '')).startswith('SPACE_') and not self.snap.surface(node) and gap > 0 and 0 < outer.get('gap', 0) <= gap):
                self.add('group-gap', node, {'inside': plain(gap), 'outside': plain(outer['gap'])}, 'smaller gap inside than outside')
            self.check_text_padding(node, kids, layout, scale)
        limit = self.value('spacing-monotony')
        if len(seen) >= limit['minValues'] and self.on('spacing-monotony'):
            value, count = Counter(seen).most_common(1)[0]
            if count / len(seen) > limit['share'] and len(set(seen)) <= limit['maxDistinct']:
                self.add('spacing-monotony', self.snap.nodes[0], {'gap': plain(value), 'share': round(count / len(seen), 2)}, 'different gaps inside groups and between sections')

    def check_scale(self, node, fields, bound, scale, allowed):
        off = {k: v for k, v in fields.items() if num(v) and v > 0 and k not in bound and v not in allowed}
        if off:
            props = {k: min(scale, key=lambda s: (abs(s - v), -s)) for k, v in off.items()}
            self.add('spacing-scale', node, {k: plain(v) for k, v in off.items()}, props, {'op': 'set', 'target': node['id'], 'props': props})

    def check_text_padding(self, node, kids, layout, scale):
        texts = [k for k in kids if k['type'] == 'TEXT']
        if not texts or node['id'] == self.snap.screen[node['id']] or not self.snap.surface(node):
            return
        limit, (x, y, w, h) = self.value('text-padding'), self.snap.box[node['id']]
        if w == h and all(len(t['text']['characters']) <= 3 for t in texts):
            return  # initials or a number in a disc
        size = max(main_size(t) for t in texts)
        need_v = max(limit['vMin'], limit['vRatio'] * size) if h > 24 else 0
        need_h = max(limit['hMin'], limit['hRatio'] * size) if h > 24 else limit['vMin']
        ink = [self.ink_box(t) for t in texts]
        gap_h = min(min(a - x, x + w - a - c) for a, _, c, _ in ink)
        gap_v = min(min(b - y, y + h - b - d) for _, b, _, d in ink)
        if gap_h < need_h - .5 or gap_v < need_v - .5:
            up = lambda v: next((s for s in scale if s >= v), math.ceil(v))
            pad, goal = layout.get('pad') or [0] * 4, {'paddingTop': need_v, 'paddingRight': need_h, 'paddingBottom': need_v, 'paddingLeft': need_h}
            props = {k: up(goal[k]) for k, now in zip(PADS, pad) if now < goal[k]}
            self.add('text-padding', node, {'horizontal': plain(max(0, gap_h)), 'vertical': plain(max(0, gap_v))},
                     {'horizontal': up(need_h), 'vertical': up(need_v)}, {'op': 'set', 'target': node['id'], 'props': props} if props else None)

    def stack(self, node):
        """Children in visual order with the gaps between them, if they form one column."""
        kids = [k for k in self.snap.kids(node) if not k.get('absolute')]
        rows = sorted(kids, key=lambda k: self.snap.box[k['id']][1])
        gaps = [self.snap.box[b['id']][1] - self.snap.box[a['id']][1] - self.snap.box[a['id']][3] for a, b in zip(rows, rows[1:])]
        return rows, gaps if all(g >= -.5 for g in gaps) else None

    def stacks(self):
        for node in self.own(*FRAMES):
            rows, gaps = self.stack(node)
            if gaps is None or len(rows) < 3:
                continue
            for i in range(1, len(rows) - 1):
                head, before, after = rows[i], rows[i - 1], rows[i + 1]
                follow = next((t for t in (after, *self.snap.under(after)) if t['type'] == 'TEXT' and t['id'] in self.snap.text_ids), None)
                if head['id'] not in self.snap.text_ids or not follow or self.snap.kind(after) or main_size(head) < 1.15 * main_size(follow):
                    continue
                if before['id'] in self.snap.text_ids and main_size(before) >= main_size(head):
                    continue
                # An eyebrow, an icon or a picture directly above belongs to the heading.
                if before['type'] == 'TEXT' and len(before['text'].get('characters', '')) <= 40 or before['type'] not in FRAMES | {'TEXT'} or before.get('h', 0) <= 72 and before['type'] != 'TEXT':
                    continue
                if gaps[i] > 0 and gaps[i - 1] < gaps[i] + self.value('heading-proximity')['slack']:
                    self.add('heading-proximity', head, {'above': plain(gaps[i - 1]), 'below': plain(gaps[i])}, {'above': plain(gaps[i] * 1.5)})

    def alignment(self):
        reach = self.value('align-near-miss')['maxOffset']
        for node in self.own(*FRAMES, 'GROUP'):
            if layout_of(node) or node.get('layout', {}).get('mode') == 'GRID':
                continue
            kids = [k for k in self.snap.kids(node) if not k.get('rotation') and k['type'] not in GLYPHS]
            moved = set()
            for axis, field in ((0, 'x'), (1, 'y')):
                spans = {k['id']: (self.snap.box[k['id']][axis], self.snap.box[k['id']][axis + 2]) for k in kids}
                for k in kids:
                    start, length = spans[k['id']]
                    peers = [spans[o['id']] for o in kids if o is not k and (axis == 0 or abs(o.get('h', 0) - k.get('h', 0)) <= 1 and o['type'] == k['type'])]
                    exact = [p for p in peers if min(abs(p[0] - start), abs(p[0] + p[1] - start - length), abs(p[0] + p[1] / 2 - start - length / 2)) <= .5]
                    near = Counter(p[0] for p in peers if .5 < abs(p[0] - start) <= reach)
                    if not near or exact:
                        continue
                    goal, votes = near.most_common(1)[0]
                    partner = next(o for o in kids if o is not k and spans[o['id']][0] == goal)
                    if votes == 1 and partner['id'] in moved:
                        continue
                    moved.add(k['id'])
                    moved_to = list(self.snap.box[k['id']])
                    moved_to[axis] += goal - start
                    # Between two different edges the right one is a decision; and a move must not end on top of a neighbour.
                    clear = len(near) == 1 and not self.collides(k, moved_to)
                    self.add('align-near-miss', k, {field: plain(k.get(field, 0)), 'off': plain(start - goal)}, {field: plain(k.get(field, 0) + goal - start)},
                             {'op': 'set', 'target': k['id'], 'props': {field: plain(k.get(field, 0) + goal - start)}} if clear else None, nodes=[k['id'], partner['id']])
            for k in kids:
                fields = {f: k.get(p, 0) for f, p in (('x', 'x'), ('y', 'y'), *((('width', 'w'), ('height', 'h')) if k['type'] in BOXES else ()))}
                off = {f: v for f, v in fields.items() if num(v) and abs(v - round(v)) > .01}
                if off and k['id'] not in moved and k['id'] not in self.snap.art:
                    self.add('subpixel', k, {f: round(v, 3) for f, v in off.items()}, {f: round(v) for f, v in off.items()},
                             {'op': 'set', 'target': k['id'], 'props': {f: round(v) for f, v in off.items()}})

    # --- shape --------------------------------------------------------------------------------------

    def radius(self):
        limit = self.value('nested-radius')
        for node in self.own(*BOXES):
            parent = self.snap.parent(node)
            if not parent or parent['type'] not in BOXES or not (paints(node) or paints(node, 'strokes')) or max(radii(parent)) <= 0:
                continue
            x, y, w, h = self.snap.box[node['id']]
            a, b, c, d = self.snap.box[parent['id']]
            edges = [(x - a, y - b), (a + c - x - w, y - b), (a + c - x - w, b + d - y - h), (x - a, b + d - y - h)]
            mine, outer, want = radii(node), radii(parent), {}
            if min(w, h) <= 0 or min(mine) >= min(w, h) / 2 - .5:
                continue
            for k, (dx, dy) in enumerate(edges):
                pad = min(dx, dy)
                if pad < 0 or max(dx, dy) > outer[k] + limit['cornerReach'] or pad == 0 and parent.get('clips'):
                    continue
                goal = outer[k] - pad
                if goal <= 0:
                    if mine[k] > outer[k]:
                        want[k] = outer[k]
                elif abs(mine[k] - goal) > limit['tolerance']:
                    want[k] = goal
            if want:
                goals = [want.get(k, mine[k]) for k in range(4)]
                props = {'cornerRadius': plain(goals[0])} if len(set(goals)) == 1 else {CORNERS[k]: plain(v) for k, v in want.items()}
                self.add('nested-radius', node, {'inner': [plain(r) for r in mine], 'outer': plain(max(outer))}, props, {'op': 'set', 'target': node['id'], 'props': props})

    def strokes(self):
        groups = defaultdict(list)
        weights = defaultdict(set)
        for node in self.own(*BOXES, *GLYPHS, 'ELLIPSE'):
            weight = node.get('strokeWeight')
            if not paints(node, 'strokes') or not num(weight) or node['id'] in self.snap.art:
                continue
            weights[self.snap.screen[node['id']]].add(weight)
            color = solid(node, 'strokes')
            if node['type'] in GLYPHS and max(node.get('w', 0), node.get('h', 0)) <= 48:
                groups['icon', self.snap.screen[node['id']], round(max(node.get('w', 0), node.get('h', 0)) / 8)].append(node)
            elif len(self.snap.kids(self.snap.parent(node) or node)) >= 3:
                groups[node.get('parent'), self.snap.signature(node), color].append(node)
        for rows in groups.values():
            common, votes = Counter(n['strokeWeight'] for n in rows).most_common(1)[0]
            if len(rows) >= 3 and votes > len(rows) / 2:
                for node in rows:
                    if node['strokeWeight'] != common:
                        self.add('stroke-consistency', node, plain(node['strokeWeight']), plain(common),
                                 {'op': 'set', 'target': node['id'], 'props': {'strokeWeight': plain(common)}})
        for screen, found in weights.items():
            if screen and len(found) > self.value('stroke-consistency')['maxWeights']:
                self.add('stroke-consistency', self.snap.by_id[screen], sorted(found), {'maxWeights': self.value('stroke-consistency')['maxWeights']}, severity='advice')

    def shadow(self):
        limit, recipes = self.value('shadow-quality'), set()
        levels = self.craft['shadow']['levels']
        for node in self.own(*BOXES, 'ELLIPSE', 'TEXT', 'GROUP'):
            found = shadows(node)
            if not found:
                continue
            recipes.add(json.dumps([[e.get('offset'), e.get('radius'), e.get('color')] for e in found], sort_keys=True))
            alpha = max(e.get('color', {}).get('a', 1) for e in found)
            blur, y = max(e.get('radius', 0) for e in found), max((e.get('offset') or {}).get('y', 0) for e in found)
            problems = [name for name, bad in (('too opaque', alpha > limit['maxAlpha']), ('blur smaller than offset', any(e.get('radius', 0) < (e.get('offset') or {}).get('y', 0) for e in found)),
                                               ('light from below', y < 0), ('single layer', len(found) < limit['minLayers'] and blur > limit['singleBlur'])) if bad]
            if not problems:
                continue
            level = min(levels, key=lambda k: abs(levels[k][1][2] - blur))
            alphas = self.craft['shadow']['alpha']['light']
            kept = [e for e in node['effects'] if e.get('type') != 'DROP_SHADOW']
            effects = dc.shadow_effects(level, lambda layer: {'r': 0, 'g': 0, 'b': 0, 'a': alphas[layer]}) + kept
            fix = None if (node.get('styles') or {}).get('effect') else {'op': 'set', 'target': node['id'], 'props': {'effects': effects}}
            self.add('shadow-quality', node, {'problems': problems, 'alpha': round(alpha, 2), 'blur': plain(blur), 'y': plain(y)}, {'layers': 2, 'level': level}, fix,
                     'advice' if problems == ['single layer'] else None)
        if len(recipes) > limit['maxRecipes']:
            self.add('shadow-quality', self.snap.nodes[0], {'recipes': len(recipes)}, {'max': limit['maxRecipes']}, severity='advice')

    # --- use ----------------------------------------------------------------------------------------

    def targets(self):
        hard, good = self.target
        controls = self.snap.controls()
        for node in controls:
            x, y, w, h = self.snap.box[node['id']]
            small = min(w, h)
            if small >= good or self.snap.in_component(node) and small >= hard:
                continue
            severity = 'warn'
            if small < hard:
                cx, cy, r = x + w / 2, y + h / 2, hard / 2
                crowded = any(math.hypot(max(a - cx, 0, cx - a - c), max(b - cy, 0, cy - b - d)) < r for o in controls if o is not node
                              for a, b, c, d in [self.snap.box[o['id']]])
                if not crowded and good == hard:
                    continue  # WCAG 2.5.8 spacing exception
                severity = 'error' if crowded or self.platform == 'ios' else 'warn'
            keys = {'minWidth': w, 'minHeight': h} if layout_of(node) else {'width': w, 'height': h}
            props = {k: good for k, v in keys.items() if v < good}
            grown = (x, y, max(w, good), max(h, good))
            free = not self.collides(node, grown, lambda o: good if o in controls else 0)
            self.add('target-size', node, [plain(w), plain(h)], {'min': good}, {'op': 'set', 'target': node['id'], 'props': props} if free else None, severity)

    def collides(self, node, box, least=lambda other: 0):
        """Whether a layer placed by hand would run into a sibling it does not touch now, which may grow to ``least`` itself, or leave its parent."""
        parent = self.snap.parent(node)
        if parent and (parent.get('layout') or {}).get('mode', 'NONE') != 'NONE' and not node.get('absolute'):
            return False
        hit = lambda one, two: min(one[0] + one[2], two[0] + two[2]) - max(one[0], two[0]) > .5 and min(one[1] + one[3], two[1] + two[3]) - max(one[1], two[1]) > .5
        now = self.snap.box[node['id']]
        for other in self.snap.kids(parent) if parent else ():
            a, b, w, h = self.snap.box[other['id']]
            if other is not node and not hit(now, (a, b, w, h)) and hit(box, (a, b, max(w, least(other)), max(h, least(other)))):
                return True
        a, b, w, h = self.snap.box[parent['id']] if parent else (0, 0, math.inf, math.inf)
        return bool(parent) and (box[0] + box[2] > max(a + w, now[0] + now[2]) + .5 or box[1] + box[3] > max(b + h, now[1] + now[3]) + .5)

    def target_overlap(self):
        """Two controls that share an area: one of them cannot be pressed there. A menu or dialog that lies over the page is no accident."""
        snap, slack = self.snap, self.value('target-overlap')['slack']
        controls = sorted(snap.controls(), key=lambda n: snap.box[n['id']][1])
        for index, node in enumerate(controls):
            x, y, w, h = snap.box[node['id']]
            for other in controls[index + 1:]:
                a, b, c, d = snap.box[other['id']]
                if b >= y + h - slack:
                    break
                if min(x + w, a + c) - max(x, a) <= slack or min(y + h, b + d) - max(y, b) <= slack or snap.screen[node['id']] != snap.screen[other['id']]:
                    continue
                if (snap.slanted(node) or snap.slanted(other)) and snap.shared((node, snap.corners(node)), (other, snap.corners(other))) <= slack ** 2:
                    continue
                shared = set(snap.path[node['id']]) & set(snap.path[other['id']])
                if any(paints(layer) for one in (node, other) for layer in snap.ancestors(one) if layer['id'] not in shared):
                    continue
                self.add('target-overlap', other, {'overlaps': node['id'], 'by': [plain(min(x + w, a + c) - max(x, a)), plain(min(y + h, b + d) - max(y, b))]}, 'controls side by side', nodes=[node['id'], other['id']])

    def primary(self):
        found = defaultdict(list)
        for node in self.snap.controls():
            screen = self.snap.screen[node['id']]
            if self.snap.kind(node) != 'button' or not screen or self.snap.by_id[screen]['type'] in ('COMPONENT', 'COMPONENT_SET') or self.disabled(node):
                continue
            if any(CHROME.search(re.sub(r'([a-z])([A-Z])', r'\1 \2', a.get('name', ''))) for a in self.snap.ancestors(node) if a['id'] != screen):
                continue
            settings = self.snap.settings(node)
            words = ' '.join(settings.values()) + ' ' + node.get('name', '')
            label = next((t['text']['characters'].strip() for t in self.snap.under(node) if t['type'] == 'TEXT'), node['id'])
            # A filled day, page or tab shows the current choice. It is not an action.
            if re.fullmatch(r'\d{1,3}', label) or any(CHOSEN.search(key) and value.lower() in ('true', 'on', 'yes') or STATE_PROP.search(key) and CHOSEN.search(value) for key, value in settings.items()):
                continue
            if re.search(r'secondary|tertiary|ghost|outline|subtle|plain|link|보조', words, re.I):
                continue
            color = solid(node)
            strong = bool(re.search(r'\bprimary\b|\bcta\b', words, re.I))
            if not strong and color is not None:
                back, _, _ = self.snap.backdrop(self.snap.corners(node, 1, node.get('h', 0) / 2, 0, 0)[0], self.snap.rows(node))
                strong = dc.contrast(color, back[0]) >= 3 or dc.rgb_to_oklch(color)[1] >= .1
            if strong:
                found[screen].append((label, node))
        for screen, rows in found.items():
            labels = list(dict.fromkeys(label for label, _ in rows))
            if len(labels) > self.value('one-primary')['max']:
                extra = [n['id'] for label, n in rows if label != labels[0]]
                self.add('one-primary', self.snap.by_id[screen], {'primaries': labels}, {'max': self.value('one-primary')['max']}, nodes=extra)

    def names(self):
        for node in self.own(*FRAMES, 'GROUP', 'RECTANGLE', 'ELLIPSE', 'LINE', 'SECTION'):
            parent = self.snap.parent(node)
            if node['id'] not in self.snap.art and DEFAULT_NAME.fullmatch(node.get('name', '')) and not (parent and max(parent.get('w', 0), parent.get('h', 0)) <= 48):
                self.add('default-name', node, node['name'], 'a semantic name', {'op': 'set', 'target': node['id'], 'props': {'name': self.semantic_name(node)}})

    def semantic_name(self, node):
        kind, texts = self.snap.kind(node), [t for t in self.snap.under(node) if t['id'] in self.snap.text_ids]
        label = ' '.join(max(texts, key=main_size)['text']['characters'].split()[:4])[:32] if texts else ''
        if any(p['type'] == 'IMAGE' for p in paints(node)):
            return 'Photo'
        if min(node.get('w', 0), node.get('h', 0)) <= 2 and node['type'] != 'ELLIPSE':
            return 'Divider'
        layout = layout_of(node)
        role = (kind.capitalize() if kind and kind != 'hotspot' else 'Screen' if node['id'] == self.snap.screen[node['id']] else 'Card' if node['type'] in FRAMES and self.snap.card(node)
                else ('Row' if layout['mode'] == 'HORIZONTAL' else 'Stack') if layout else 'Block' if self.snap.kids(node) else 'Shape')
        return f'{role} / {label}' if label else f'{role} shape' if role == 'Block' else role

    def unbound(self):
        # Values found on bound layers count only where the same modes are set.
        local, sure, named = defaultdict(set), {}, set()
        place = lambda node: tuple(sorted(self.snap.modes[node['id']].items()))
        for node in self.snap.nodes:
            for field, ref in (node.get('bound') or {}).items():
                ref = ref[0] if isinstance(ref, list) and ref else ref
                ref = ref.get('id') if isinstance(ref, dict) else ref
                if isinstance(ref, str) and (value := self.raw(node, field)) is not None:
                    local[place(node), self.usage(node, field), value].add(ref)
            for field in ('fills', 'strokes'):
                for p in self.painted(node, field):
                    ref = ((p.get('boundVariables') or {}).get('color') or {}).get('id')
                    if ref and p['type'] == 'SOLID':
                        local[place(node), self.usage(node, field), dc.to_hex(rgb(p['color']), p.get('opacity', 1))].add(ref)
            if self.tokens and place(node) not in named:
                named.add(place(node))
                for token in self.tokens_at(node):
                    sure[place(node), token['ref']] = token['sure']
                    for scope in token.get('scopes', ()):
                        local[place(node), scope, token['value']].add(token['ref'])
        if not local:
            return
        for node in self.own(*BOXES, 'ELLIPSE', 'TEXT', *GLYPHS):
            if node['id'] in self.snap.art:
                continue
            bound, styles = node.get('bound') or {}, node.get('styles') or {}
            measured, expected, props = {}, {}, {}
            for field, style in (('fills', 'fill'), ('strokes', 'stroke'), ('cornerRadius', None), ('itemSpacing', None), *((p, None) for p in PADS)):
                value = self.raw(node, field)
                taken = field in bound or style and (styles.get(style) or field == 'fills' and any(g.get('fillStyleId') for g in node.get('text', {}).get('segments') or ())) or field == 'cornerRadius' and any(c in bound for c in CORNERS)
                if taken or value in (None, 0) or style and any((p.get('boundVariables') or {}).get('color') for p in self.painted(node, field)):
                    continue
                refs = sorted(local.get((place(node), self.usage(node, field), value), ()))
                if not refs:
                    continue
                exact = [r for r in refs if r.endswith(f'/{value}')]
                pick = exact[0] if len(exact) == 1 else refs[0] if len(refs) == 1 else None
                measured[field] = value
                expected[field] = self.token_names.get(pick, pick) if pick else [self.token_names.get(r, r) for r in refs]
                if pick and not sure.get((place(node), pick), True):
                    continue
                if pick and style:
                    props[field] = [{'type': 'SOLID', 'color': {'$var': pick}}]
                elif pick:
                    props.setdefault('bind', {})[field] = {'$var': pick}
            if measured:
                self.add('unbound-token', node, measured, {'token': expected}, {'op': 'set', 'target': node['id'], 'props': props} if props else None)

    @staticmethod
    def usage(node, field):
        if field == 'fills':
            return 'TEXT_FILL' if node['type'] == 'TEXT' else 'FRAME_FILL' if node['type'] in FRAMES else 'SHAPE_FILL'
        return 'STROKE_COLOR' if field == 'strokes' else 'CORNER_RADIUS' if field.endswith('Radius') else 'GAP'

    @staticmethod
    def painted(node, field):
        """Paints of a layer; a text layer keeps its fill on the segments."""
        segs = node.get('text', {}).get('segments') or []
        return paints(segs[0] if field == 'fills' and len(segs) == 1 and 'fills' in segs[0] else node, field)

    @staticmethod
    def raw(node, field):
        """Current plain value of a bindable field, or None when it is mixed or absent."""
        if field in ('fills', 'strokes'):
            found = Lint.painted(node, field)
            return dc.to_hex(rgb(found[0]['color']), found[0].get('opacity', 1)) if len(found) == 1 and found[0]['type'] == 'SOLID' else None
        if field.endswith('Radius'):
            values = set(radii(node))
            return plain(values.pop()) if len(values) == 1 else None
        layout = layout_of(node)
        if not layout:
            return None
        value = layout.get('gap') if field == 'itemSpacing' else dict(zip(PADS, layout.get('pad') or [0] * 4)).get(field)
        return plain(value) if num(value) else None

    def auto_layout(self):
        limit = self.value('missing-auto-layout')
        for node in self.own('FRAME', 'COMPONENT'):
            kids = [k for k in self.snap.kids(node)]
            if (node.get('layout') or {}).get('mode', 'NONE') != 'NONE' or len(kids) < limit['minChildren'] or not any(k['type'] in FRAMES | {'TEXT'} for k in kids):
                continue
            boxes = [self.snap.box[k['id']] for k in kids]
            for axis, mode in ((1, 'VERTICAL'), (0, 'HORIZONTAL')):
                cross, order = 1 - axis, sorted(range(len(kids)), key=lambda i: boxes[i][axis])
                gaps = [boxes[b][axis] - boxes[a][axis] - boxes[a][axis + 2] for a, b in zip(order, order[1:])]
                if min(gaps) < -.5:
                    continue
                spots = {'MIN': [b[cross] for b in boxes], 'CENTER': [b[cross] + b[cross + 2] / 2 for b in boxes], 'MAX': [b[cross] + b[cross + 2] for b in boxes]}
                align = next((k for k, v in spots.items() if max(v) - min(v) <= limit['tolerance']), None)
                if align is None:
                    continue
                fix = None
                if order == list(range(len(kids))) and max(gaps) - min(gaps) <= .5 and all(max(v) - min(v) <= .01 for v in [spots[align]]):
                    a, b, c, d = self.snap.box[node['id']]
                    left, top = min(k[0] for k in boxes) - a, min(k[1] for k in boxes) - b
                    right, bottom = a + c - max(k[0] + k[2] for k in boxes), b + d - max(k[1] + k[3] for k in boxes)
                    if min(left, top, right, bottom) >= 0:
                        props = {'layoutMode': mode, 'itemSpacing': plain(gaps[0]), 'paddingTop': plain(top), 'paddingLeft': plain(left), 'paddingRight': plain(right),
                                 'paddingBottom': plain(bottom), 'counterAxisAlignItems': align, 'layoutSizingHorizontal': 'FIXED', 'layoutSizingVertical': 'FIXED'}
                        fix = {'op': 'set', 'target': node['id'], 'props': props}
                self.add('missing-auto-layout', node, {'layout': 'NONE', 'children': len(kids)}, {'layout': mode}, fix)
                break

    # --- content ------------------------------------------------------------------------------------

    def tables(self):
        limit = self.value('tabular-align')
        for node in self.snap.nodes:
            groups = defaultdict(list)
            for kid in self.snap.kids(node):
                if kid['type'] in FRAMES and kid.get('w', 0) > 3 * kid.get('h', 1):
                    groups[self.snap.signature(kid), round(self.snap.box[kid['id']][0])].append(kid)
            for rows in groups.values():
                cells = [[t for t in self.snap.under(r) if t['type'] == 'TEXT'] for r in rows]
                if len(rows) < limit['minRows'] or len(cells[0]) < 2:
                    continue
                for column in list(zip(*cells))[1:]:
                    numbers = [t for t in column if NUMERIC.fullmatch(t['text'].get('characters', ''))]
                    if len(numbers) < limit['minRows'] or len(numbers) < limit['share'] * len(column):
                        continue
                    ends = [b[0] + b[2] for t in numbers for b in [self.ink_box(t)]]
                    if all(t['text'].get('align') == 'RIGHT' for t in numbers) or max(ends) - min(ends) <= 1:
                        continue
                    wide = all(t['text'].get('autoResize') != 'WIDTH_AND_HEIGHT' for t in numbers) and len({(round(self.snap.box[t['id']][0]), round(t.get('w', 0))) for t in numbers}) == 1
                    ids = [t['id'] for t in numbers]
                    self.add('tabular-align', numbers[0], {'align': numbers[0]['text'].get('align', 'LEFT'), 'values': [t['text']['characters'] for t in numbers[:3]]}, {'align': 'RIGHT'},
                             {'op': 'set', 'targets': ids, 'props': {'textAlignHorizontal': 'RIGHT'}} if wide else None, nodes=ids)

    def content(self):
        texts = [(t, ' '.join(t['text']['characters'].split())) for t in self.snap.texts if not self.snap.in_component(t)]
        repeated = Counter(v.lower() for _, v in texts)
        for node, value in texts:
            if JUNK.search(value):
                self.add('placeholder-text', node, value[:60], 'real content')
            elif STOCK.fullmatch(value) or STOCK_REPEATED.fullmatch(value) and repeated[value.lower()] >= 3:
                self.add('placeholder-text', node, value[:60], 'real content', severity='warn')
        left = defaultdict(dict)
        for node, value in texts:
            if value in sample_texts():
                left[self.snap.screen[node['id']]].setdefault(value, node)
        for found in left.values():
            if len(found) >= self.value('sample-content')['min']:
                self.add('sample-content', next(iter(found.values())), {'texts': len(found), 'examples': [value[:60] for value in list(found)[:3]]}, 'text of the product; the patterns take it with --content')
        limit = self.value('duplicate-rows')['min']
        for node in self.snap.nodes:
            groups = defaultdict(list)
            for kid in self.snap.kids(node):
                words = tuple(t['text']['characters'].strip() for t in self.snap.under(kid) if t['id'] in self.snap.text_ids) if kid['type'] in FRAMES else ()
                if len(words) >= 2 and not self.snap.in_component(kid):
                    groups[words].append(kid['id'])
            for words, ids in groups.items():
                if len(ids) >= limit:
                    self.add('duplicate-rows', self.snap.by_id[ids[1]], {'copies': len(ids), 'text': list(words[:3])}, 'different, realistic records', nodes=ids)

    def dark(self):
        limit = self.value('dark-elevation')
        for node in self.own(*FRAMES):
            screen = self.snap.by_id.get(self.snap.screen[node['id']])
            base, mine = solid(screen) if screen else None, solid(node)
            if base is None or mine is None or node is screen or dc.rgb_to_oklch(base)[0] >= limit['darkL'] or not self.snap.card(node):
                continue
            below = next((c for a in self.snap.ancestors(node) if (c := solid(a)) is not None), base)
            if dc.rgb_to_oklch(mine)[0] < dc.rgb_to_oklch(below)[0] - limit['drop']:
                self.add('dark-elevation', node, {'surface': dc.to_hex(mine), 'below': dc.to_hex(below)}, 'a lighter step than the surface below')

    def states(self):
        table = self.craft['states']
        for node in self.own('COMPONENT_SET'):
            axes = defaultdict(set)
            for key, spec in (node.get('props') or {}).items():
                for option in (spec.get('variantOptions') or spec.get('options') or ()) if isinstance(spec, dict) and spec.get('type', 'VARIANT') == 'VARIANT' else ():
                    axes[key].add(str(option))
            for kid in self.snap.kids(node):
                for part in kid.get('name', '').split(','):
                    key, sep, option = part.partition('=')
                    if sep:
                        axes[key.strip()].add(option.strip())
            holes = math.prod(len(v) for v in axes.values()) - len(self.snap.kids(node)) if axes else 0
            if holes > 0 and self.snap.kids(node):
                self.add('state-completeness', node, {'variants': len(self.snap.kids(node))}, {'combinations': len(self.snap.kids(node)) + holes}, severity='advice', message='Variant matrix has holes')
            kind = self.snap.kind(node)
            if kind not in table:
                continue
            have = {o.lower() for k, options in axes.items() if re.search(r'state|status|상태|状態', k, re.I) for o in options}
            have |= {k.lower() for k, options in axes.items() if {o.lower() for o in options} <= {'true', 'false', 'on', 'off', 'yes', 'no'}}
            missing = [s for s in table[kind] if not have & set(table['synonyms'].get(s, [s])) and (s != 'default' or not axes)]
            if missing:
                self.add('state-completeness', node, {'has': sorted(have)}, {'missing': missing})

    def motion(self):
        limit = self.value('motion')['maxMs']
        for node in self.snap.nodes:
            fixed, problems = copy.deepcopy(node.get('reactions') or []), []
            for reaction in fixed:
                for action in reaction.get('actions') or [reaction.get('action') or {}]:
                    move = action.get('transition') or {}
                    ms = move.get('duration', 0) * 1000
                    if ms > limit:
                        problems.append(f'{round(ms)} ms')
                        move['duration'] = self.craft['motion']['duration']['screen'] / 1000
                    if (move.get('easing') or {}).get('type') == 'LINEAR' and move.get('type') != 'DISSOLVE':
                        problems.append('linear')
                        move['easing'] = {'type': 'EASE_OUT'}
            if problems:
                self.add('motion', node, problems, {'maxMs': limit, 'easing': 'ease out'}, {'op': 'set', 'target': node['id'], 'props': {'reactions': fixed}})

    # --- AI-look tells ------------------------------------------------------------------------------

    def tells(self):
        snap, value = self.snap, self.value
        for node in snap.texts:
            if any(p.get('gradientStops') for s in segments(node) for p in s['fills'] if isinstance(p, dict)):
                self.add('ai-gradient-text', node, 'gradient fill', 'solid fill')
            if main_size(node) > value('ai-oversized')['max']:
                self.add('ai-oversized', node, plain(main_size(node)), value('ai-oversized'))
        violet, stripe, glow = value('ai-violet-gradient'), value('ai-side-stripe'), value('ai-glow')
        tiles, hairlines, eyebrows, numbered = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
        for node in snap.nodes:
            i, screen = node['id'], snap.screen[node['id']]
            if not snap.shown[i]:
                continue
            kids = snap.kids(node)
            if node['type'] in PAINTED:
                for paint in paints(node):
                    hues = [dc.rgb_to_oklch(rgb(s['color'])) for s in paint.get('gradientStops') or []]
                    hit = [h for _, c, h in hues if violet['hue'][0] <= h <= violet['hue'][1] and c >= violet['minChroma']]
                    if hit and (self.brand_hue is None or abs(self.brand_hue - hit[0]) > 25):
                        self.add('ai-violet-gradient', node, {'hue': round(hit[0])}, 'one hue from the brand ramp')
                for e in shadows(node):
                    c = dc.rgb_to_oklch(rgb(e.get('color') or {}))[1]
                    if e.get('radius', 0) >= glow['minBlur'] and c >= glow['minChroma'] and e.get('color', {}).get('a', 1) >= .2:
                        self.add('ai-glow', node, {'blur': plain(e['radius']), 'chroma': round(c, 2)}, 'neutral layered shadow')
                        break
            if snap.card(node):
                x, y, w, h = snap.box[i]
                bar = next((k for k in kids if k['type'] in BOXES and (c := solid(k)) and dc.rgb_to_oklch(c)[1] >= .08 and k.get('w', 0) <= stripe['maxWidth'] < w
                            and k.get('h', 0) >= h * .8 and abs(snap.box[k['id']][0] - x) <= 1), None)
                sides = node.get('strokeWeight')
                if not bar and isinstance(sides, list) and sum(1 for v in sides if v) == 1 and max(sides) >= 2 and (c := solid(node, 'strokes')) and dc.rgb_to_oklch(c)[1] >= .08:
                    bar = node
                if bar:
                    self.add('ai-side-stripe', bar, {'width': plain(max(sides) if bar is node else bar.get('w', 0))}, 'a full subtle border or a tint')
                if any(snap.card(a) for a in snap.ancestors(node) if a['id'] != screen):
                    self.add('ai-nested-cards', node, 'card inside a card', 'spacing or a divider instead of a second container')
                if kids and kids[0]['type'] in BOXES and 24 <= kids[0].get('w', 0) <= 72 and abs(kids[0].get('w', 0) - kids[0].get('h', 0)) <= 1 and paints(kids[0]) and max(radii(kids[0])) > 0 \
                        and len(kids) > 1 and snap.box[kids[1]['id']][1] >= snap.box[kids[0]['id']][1] + kids[0].get('h', 0) - 1:
                    tiles[screen].append(i)
                if paints(node, 'strokes') and num(node.get('strokeWeight')) and node['strokeWeight'] <= 1 and any(e.get('radius', 0) >= value('ai-hairline-shadow')['minBlur'] for e in shadows(node)):
                    hairlines[node.get('parent')].append(i)
            for a, b in zip(kids, kids[1:]):
                if a['id'] in snap.text_ids and b['id'] in snap.text_ids:
                    seg, words = next(segments(a)), a['text']['characters'].strip()
                    loud = seg.get('textCase') == 'UPPER' or words.isupper() and words.isascii() or track_em(seg) >= .04
                    if len(words) <= value('ai-eyebrow')['maxChars'] and loud and main_size(b) >= 1.3 * main_size(a) and snap.box[b['id']][1] > snap.box[a['id']][1]:
                        eyebrows[screen].append(a['id'])
            if node['id'] in snap.text_ids and re.match(r'0\d(?:$|\s*[/.·—-])', node['text']['characters'].strip()):
                numbered[screen].append(i)
            groups = defaultdict(list)
            for kid in kids:
                if snap.card(kid):
                    groups[snap.signature(kid), round(kid.get('w', 0)), round(kid.get('h', 0))].append(kid['id'])
            for ids in groups.values():
                if len(ids) >= value('ai-identical-cards')['min']:
                    self.add('ai-identical-cards', snap.by_id[ids[0]], {'cards': len(ids)}, 'vary spans or feature one item', nodes=ids)
        for rule, found, want in (('ai-icon-tile', tiles, 'inline icons or none'), ('ai-hairline-shadow', hairlines, 'either the border or the shadow'),
                                  ('ai-eyebrow', eyebrows, 'at most one eyebrow'), ('ai-numbered', numbered, 'numbers only for a real sequence')):
            for ids in found.values():
                if len(ids) >= value(rule)['min']:
                    self.add(rule, snap.by_id[ids[0]], {'count': len(ids)}, want, nodes=ids)
        limit = value('ai-all-centered')
        by_screen = defaultdict(list)
        for t in snap.texts:
            if snap.screen[t['id']] and not any(snap.kind(a) for a in snap.ancestors(t)):
                by_screen[snap.screen[t['id']]].append(self.centred(t))
        for screen, flags in by_screen.items():
            if len(flags) >= limit['min'] and sum(flags) / len(flags) >= limit['share'] and snap.by_id[screen]['type'] == 'FRAME':
                self.add('ai-all-centered', snap.by_id[screen], round(sum(flags) / len(flags), 2), {'maxShare': limit['share']})

    def centred(self, text):
        if text['text'].get('align') == 'CENTER':
            return True
        layout = layout_of(self.snap.parent(text) or {})
        return bool(layout and layout['mode'] == 'VERTICAL' and layout.get('counter') == 'CENTER')

    def palette(self):
        limit, acid = self.value('colour-overload'), self.value('ai-acid-accent')
        screens = defaultdict(list)
        for node in self.snap.nodes:
            i = node['id']
            screen = self.snap.screen[i]
            if not screen or not self.snap.shown[i] or self.snap.by_id[screen]['type'] in ('COMPONENT', 'COMPONENT_SET'):
                continue
            if node['id'] in self.snap.text_ids:
                _, _, w, h = self.ink_part(node)
                screens[screen] += [(rgb(p['color']), w * h * .2) for s in segments(node) for p in s['fills'][-1:] if p.get('type') == 'SOLID']
            elif node['type'] in PAINTED | GLYPHS and (color := solid(node)) is not None:
                screens[screen].append((color, node.get('w', 0) * node.get('h', 0)))
        for screen, rows in screens.items():
            root = self.snap.by_id[screen]
            area = max(1, root.get('w', 0) * root.get('h', 0))
            hues = {'strong': [], 'neon': []}
            for color, size in sorted(rows, key=lambda r: -r[1]):
                _, chroma, hue = dc.rgb_to_oklch(color)
                for name, floor in (('strong', limit['minChroma']), ('neon', limit['neonChroma'])):
                    if chroma >= floor and size / area >= limit['minArea'] and all(abs((hue - h + 180) % 360 - 180) >= limit['hueGap'] for h in hues[name]):
                        hues[name].append(round(hue))
            if len(hues['strong']) > limit['maxHues'] or len(hues['neon']) > 1:
                self.add('colour-overload', root, {'hues': hues['strong'], 'neon': hues['neon']}, {'maxHues': limit['maxHues'], 'maxNeon': 1})
            base = solid(root)
            if base is None:
                continue
            light, chroma, hue = dc.rgb_to_oklch(base)
            accents = [dc.rgb_to_oklch(c) for c, _ in rows]
            if light < acid['maxL'] and len(hues['strong']) == 1 and any(c >= acid['minChroma'] and l >= .75 for l, c, _ in accents):
                self.add('ai-acid-accent', root, {'background': dc.to_hex(base), 'hue': hues['strong'][0]}, 'a palette with more than one idea')
            if light > .92 and .006 <= chroma <= .05 and 55 <= hue <= 115 and any(25 <= h <= 60 and .08 <= c <= .18 and .5 <= l <= .76 for l, c, h in accents):
                self.add('ai-cream-terracotta', root, {'background': dc.to_hex(base)}, 'a palette taken from the brand')


def lint_snapshot(nodes, *, profile='product', theme=None, tokens=None):
    """Lint a snapshot node list or a whole design-look result. ``profile`` is a surface name or {surface, platform, ignore}.

    ``theme`` (from design_craft), ``tokens`` (its ``tokens()`` shape) or the ``variables`` list of the look result let raw
    values be matched to variables; without them only the variables already bound inside the snapshot are used.
    Returns profile, score (0-100), counts and findings.
    """
    if isinstance(nodes, dict):
        if theme is None and tokens is None and (nodes.get('lists') or {}).get('variables'):
            tokens = variable_tokens(nodes['lists']['variables'])
        nodes = nodes.get('nodes') or (nodes.get('inspect') or {}).get('nodes') or []
    if not isinstance(nodes, list):
        raise ValueError('Expected a snapshot node list')
    lint = Lint(nodes, profile, theme, tokens)
    if not lint.snap.nodes:
        raise ValueError('The snapshot has no nodes')
    return lint.run()


def fix_ops(result):
    """Merge the fixes of a lint result into one design-ops document: one ``set`` per node, in finding order."""
    merged, ops = {}, []
    for finding in result['findings']:
        fix = finding.get('fix')
        if not fix:
            continue
        if fix['op'] != 'set':
            ops.append(fix)
            continue
        for target in fix.get('targets') or [fix['target']]:
            if target not in merged:
                merged[target] = {'op': 'set', 'target': target, 'props': {}}
                ops.append(merged[target])
            props = merged[target]['props']
            for key, value in fix['props'].items():
                if key == 'bind':
                    props.setdefault('bind', {}).update(value)
                else:
                    props.setdefault(key, value)
    for op in merged.values():
        props = op['props']
        if 'bind' in props:
            # A token for all four corners would undo a correction of one of them.
            props['bind'] = {key: value for key, value in props['bind'].items() if key not in props and not (key == 'cornerRadius' and props.keys() & set(CORNERS))}
            if not props['bind']:
                del props['bind']
    return {'ops': [op for op in ops if op.get('props', True)]}


def write_fixes(result, path):
    """Write the fix document. Without a mechanical fix there is no document, because an empty one is refused. Returns a sentence for the user."""
    document = fix_ops(result)
    if not document['ops']:
        return f'nothing to fix mechanically; {path} was not written'
    Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return f"{len(document['ops'])} fixes written to {path}"


def load_variables(path):
    """``lists.variables`` from a saved look result, or that list alone."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('variables') or (data.get('lists') or {}).get('variables')
    if not isinstance(data, list) or not all(isinstance(row, dict) and {'id', 'modes', 'variables'} <= set(row) for row in data):
        raise ValueError(f'{path} holds no variable list; save one with "design_ops.py look --list variables"')
    return data


def load_theme(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != dc.THEME_SCHEMA:
        raise ValueError(f'{path} is not a theme; save the output of "design_craft.py theme"')
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True).add_parser('lint', help='lint a snapshot or a design-look result')
    sub.add_argument('snapshot', type=Path)
    sub.add_argument('--profile', default='product', choices=list(dc.craft()['profiles']['surface']))
    sub.add_argument('--platform', default='web', choices=list(dc.craft()['profiles']['platform']))
    sub.add_argument('--ignore', default='', help='comma separated rule ids, for deliberate brand choices')
    sub.add_argument('--theme', type=Path, help='theme JSON from design_craft.py, to match raw values with tokens')
    sub.add_argument('--prefix', help='prefix the theme was created with, when it differs from the one in the theme file')
    sub.add_argument('--variables', type=Path, help='saved variable list of the file (look --list variables), to match raw values with its own tokens')
    sub.add_argument('--fix-out', type=Path, help='write the deterministic fixes as a design-ops document')
    args = parser.parse_args(argv)
    try:
        nodes = json.loads(args.snapshot.read_text(encoding='utf-8'))
        theme = load_theme(args.theme) if args.theme else None
        tokens = [*(dc.tokens(theme, args.prefix) if theme else ()), *(variable_tokens(load_variables(args.variables)) if args.variables else ())]
        result = lint_snapshot(nodes, profile={'surface': args.profile, 'platform': args.platform, 'ignore': [r for r in args.ignore.split(',') if r]},
                               theme=theme, tokens=tokens or None)
        if args.fix_out:
            print(write_fixes(result, args.fix_out), file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 1 if result['counts']['error'] else 0


if __name__ == '__main__':
    sys.exit(main())
