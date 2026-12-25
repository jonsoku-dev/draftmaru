#!/usr/bin/env python3
"""Bounded static token-consumer report and guarded generated CSS update."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
import stat
import tempfile
from pathlib import Path
import re
import sys

from design_system import compile_design, components_css, render
from design_system_render import changed_tokens, css_token_values, css_value
import graph_document
import local_endpoint
import private_io

VAR = re.compile(r'var\(\s*(--[\w-]+)')
RULE = re.compile(r'([^{}]+)\{([^{}]*)\}')
DECL = re.compile(r'([\w-]+)\s*:\s*([^;]+)')
CLASS = re.compile(r'\.([\w-]+)')
CSS_MASK_PATTERN = re.compile(r"""/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`""")
# CSS has no line comments, but it has url(https://...). In JavaScript a slash after one of these signs starts a regular expression, not a division.
MASK_PATTERN = re.compile(r'//[^\n]*|(?:(?<=[(,=:\[!&|?{;])|(?<==>)|(?<=\breturn))\s*/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/|' + CSS_MASK_PATTERN.pattern)
SIMPLE_CLASS = re.compile(r'\s*\.[\w-]+\s*')
HTML_STYLE = re.compile(r'<style\b|\bstyle\s*=', re.I)
JS_CLASS = re.compile(r"""\.(?:className\s*=|setAttribute\(\s*(['"])class\1\s*,|classList\.toggle\()\s*((['"])[^'"]*\3)|\.classList\.(?:add|remove|replace)\(([^()]*)""")
JS_CLASS_ARGUMENT = re.compile(r"""(?:^|,)\s*(['"])([^'"]*)\1""")
JS_STYLE = re.compile(r'\.style\b|\.setProperty\s*\(|\.cssText\b|<style\b|style\s*=')
SHA256_RE = local_endpoint.SHA256_RE
MAX_SOURCE_FILE_BYTES = 2_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


read_json = graph_document.read_json


def within(root, relative):
    return private_io.resolve_within(root, relative, message=f'unsafe project path: {relative}')


def mask_comments_and_strings(source, strings=True, pattern=MASK_PATTERN):
    # Preserve offsets and line numbers for source evidence.
    def mask(match):
        value = match.group()
        if not strings and value[0] in '"\'`':
            return value
        if '\n' not in value:
            return ' ' * len(value)
        return '\n'.join(' ' * len(part) for part in value.split('\n'))
    return pattern.sub(mask, source)


class HTMLUses(HTMLParser):
    def __init__(self, screens):
        super().__init__()
        self.screens, self.stack, self.uses = screens, [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        screen = attrs.get('id') if attrs.get('id') in self.screens else (self.stack[-1][1] if self.stack else None)
        if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
            self.stack.append((tag, screen))
        classes = (attrs.get('class') or '').split()
        if classes:
            line = self.getpos()[0]
            for name in classes:
                self.uses.append((name, line, screen, list(classes)))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break


def analyze(project, before, after, apply=False):
    root = Path(project).resolve(strict=True)
    before_data = read_json(before) if isinstance(before, (str, Path)) else before
    after_data = before_data if before is after else (read_json(after) if isinstance(after, (str, Path)) else after)
    same_design = before_data is after_data or before_data == after_data
    old = compile_design(before_data)
    new = old if same_design else compile_design(after_data)
    validated = {}

    def project_path(relative):
        path = validated.get(relative)
        if path is None:
            path = within(root, relative)
            validated[relative] = path
        return path

    graph, bindings = read_json(project_path('graph.json')), read_json(project_path('bindings.json'))
    if graph.get('version') != 1 or bindings.get('version') != 1 or not isinstance(graph.get('nodes'), list) or not isinstance(graph.get('edges'), list) or not isinstance(bindings.get('evidence'), dict):
        raise ValueError('invalid graph or bindings metadata')
    nodes = {n['id']: n['type'] for n in graph['nodes']}
    if len(nodes) != len(graph['nodes']) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in nodes.items()):
        raise ValueError('invalid or duplicate graph nodes')
    for edge in graph['edges']:
        if edge.get('from') not in nodes or edge.get('to') not in nodes or not isinstance(edge.get('type'), str):
            raise ValueError('invalid graph edge')
    for node, paths in bindings['evidence'].items():
        if node not in nodes or not isinstance(paths, list) or any(not isinstance(p, str) or not p for p in paths):
            raise ValueError('invalid binding evidence')
        for path in paths:
            project_path(path)
    screens = {k for k, v in nodes.items() if v == 'screen'}
    evidence = bindings['evidence']
    codepaths = {}
    for code, paths in evidence.items():
        if nodes.get(code) == 'code':
            for p in paths:
                if p.startswith('app/'):
                    codepaths.setdefault(p, []).append(code)
    changed = set() if same_design else changed_tokens(old, new)
    css_changed = {'--' + x.replace('.', '-') for x in changed}
    declarations, aliases, gaps, unknowns = [], {}, [], []

    def source_text(relative):
        try:
            return project_path(relative).read_text(encoding='utf-8')
        except UnicodeDecodeError:
            unknowns.append({'source': relative, 'reason': 'runtime file is not UTF-8 and was not inspected'})

    app = project_path('app')
    runtime_extensions = {'.html', '.htm', '.css', '.js', '.mjs', '.cjs', '.jsx', '.ts', '.tsx', '.vue', '.svelte'}
    inventory = []
    if not app.is_dir():
        raise ValueError('app directory is missing')
    for path in sorted(app.rglob('*')):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            unknowns.append({'source': rel, 'reason': 'symlinked runtime path was not inspected'})
            continue
        if path.is_file() and path.suffix.lower() in runtime_extensions:
            inventory.append(rel)
            if len(inventory) > 500:
                raise ValueError('runtime source inventory exceeds 500 files')
            if path.stat().st_size > MAX_SOURCE_FILE_BYTES:
                unknowns.append({'source': rel, 'reason': 'runtime file exceeds 2 MB and was not inspected'})
                continue
            if rel not in codepaths:
                unknowns.append({'source': rel, 'reason': 'runtime source is not bound to a graph code node'})
            elif path.suffix.lower() not in {'.css', '.html', '.js'}:
                unknowns.append({'source': rel, 'reason': 'runtime source language is unsupported'})
    sorted_codepaths = sorted(codepaths)
    codepath_stats = {}
    for path in sorted_codepaths:
        target = project_path(path)
        try:
            info = target.stat()
        except OSError:
            info = None
        codepath_stats[path] = info if (info is not None and stat.S_ISREG(info.st_mode)) else None
        if path.startswith('app/') and codepath_stats[path] is None:
            unknowns.append({'source': path, 'reason': 'bound runtime source is missing'})
    css_files = [p for p in sorted_codepaths if p.endswith('.css') and codepath_stats[p] is not None and codepath_stats[p].st_size <= MAX_SOURCE_FILE_BYTES]

    override_candidates = []
    for path in css_files:
        data = source_text(path)
        if data is None:
            continue
        if '@' in data or '/*' in data:
            gaps.append(f'{path}: nested rules, comments or at-rules may not be fully analyzed')
        clean = mask_comments_and_strings(data, pattern=CSS_MASK_PATTERN)
        for rule in RULE.finditer(clean):
            selector, body = rule.groups()
            selector_stripped = selector.strip()
            line = None
            names = None
            simple = None
            for decl in DECL.finditer(body):
                prop, value = decl.groups()
                refs = VAR.findall(value)
                if prop.startswith('--'):
                    aliases.setdefault(prop, set()).update(refs)
                    if selector_stripped != ':root':
                        if line is None:
                            line = data.count('\n', 0, rule.start() + len(selector) - len(selector.lstrip())) + 1
                        unknowns.append({'source': path, 'line': line, 'selector': selector_stripped, 'reason': 'scoped custom property definition may affect runtime cascade'})
                elif refs:
                    if names is None:
                        names = CLASS.findall(selector)
                    if simple is None:
                        simple = bool(SIMPLE_CLASS.fullmatch(selector))
                    if line is None:
                        line = data.count('\n', 0, rule.start() + len(selector) - len(selector.lstrip())) + 1
                    for name in names:
                        declarations.append((path, line, name, prop, refs, simple))
                    if not names:
                        unknowns.append({'source': path, 'line': line, 'selector': selector_stripped, 'property': prop, 'tokens': refs, 'reason': 'token consumer selector has no class and is not mapped'})
                    if not simple:
                        gaps.append(f'{path}: complex selector {selector_stripped!r} requires runtime verification')
                else:
                    if names is None:
                        names = CLASS.findall(selector)
                    if names:
                        if line is None:
                            line = data.count('\n', 0, rule.start() + len(selector) - len(selector.lstrip())) + 1
                        override_candidates.append((path, line, selector_stripped, names, prop, value.strip()))
    def reaches(name, seen=None):
        seen = set() if seen is None else seen
        if name in seen:
            return False
        seen.add(name)
        return name in css_changed or any(reaches(n, seen) for n in aliases.get(name, ()))
    relevant = [x for x in declarations if any(reaches(v) for v in x[4])] if css_changed else []
    relevant_by_class = {}
    for item in relevant:
        relevant_by_class.setdefault(item[2], []).append(item)
    impl_by_to = {}
    state_screens_by_to = {}
    if relevant:
        for edge in graph['edges']:
            etype = edge['type']
            if etype == 'implemented by':
                impl_by_to.setdefault(edge['to'], []).append(edge['from'])
            elif etype == 'has state' and edge['from'] in screens:
                state_screens_by_to.setdefault(edge['to'], []).append(edge['from'])
    uses = []
    for path in sorted_codepaths:
        if not path.endswith(('.html', '.js')) or codepath_stats[path] is None or codepath_stats[path].st_size > MAX_SOURCE_FILE_BYTES:
            continue
        data = source_text(path)
        if data is None:
            continue
        if path.endswith('.html'):
            parser = HTMLUses(screens)
            parser.feed(data)
            found = parser.uses
            for match in HTML_STYLE.finditer(data):
                unknowns.append({'source': path, 'line': data.count('\n', 0, match.start()) + 1, 'reason': 'inline style or style element is not analyzed'})
        else:
            found = []
            clean = mask_comments_and_strings(data, strings=False)
            code_only = mask_comments_and_strings(data)
            for match in JS_CLASS.finditer(clean):
                if not code_only[match.start():match.start() + 1].strip():
                    continue
                classes = [name for _, names in JS_CLASS_ARGUMENT.findall(match.group(2) or match.group(4) or '') for name in names.split()]
                line = data.count('\n', 0, match.start()) + 1
                for cls in classes:
                    found.append((cls, line, None, list(classes)))
            gaps.append(f'{path}: computed classes and runtime DOM placement are not resolved')
            for match in JS_STYLE.finditer(clean):
                unknowns.append({'source': path, 'line': data.count('\n', 0, match.start()) + 1, 'reason': 'dynamic or embedded style may use tokens and is not analyzed'})
        if not relevant_by_class or not found:
            continue
        owners = None
        inferred_screens = None
        sorted_traces = None
        for cls, line, screen, all_classes in found:
            matches = relevant_by_class.get(cls)
            if not matches:
                continue
            if owners is None:
                owners = sorted(codepaths[path])
                implementations = [(frm, owner) for owner in owners for frm in impl_by_to.get(owner, ())]
                traces = [[frm, to] for frm, to in implementations if frm in screens]
                traces += [[screen_id, frm, to] for frm, to in implementations for screen_id in state_screens_by_to.get(frm, ())]
                inferred_screens = sorted({trace[0] for trace in traces})
                sorted_traces = sorted(traces)
            component = cls.split('--', 1)[0] if '--' in cls else None
            for css_path, css_line, name, prop, refs, simple in matches:
                uses.append({'source': path, 'line': line, 'class': cls, 'property': prop, 'css_source': css_path, 'css_line': css_line, 'tokens': refs, 'component': component, 'code_ids': list(owners), 'screen_ids': [screen] if screen else [], 'candidate_screen_ids': [] if screen else list(inferred_screens), 'candidate_screen_traces': [] if screen else [list(t) for t in sorted_traces], 'co_classes': all_classes, 'evidence': 'literal class' if simple else 'class only; selector match unproven'})
    candidates = []
    if relevant_by_class:
        for screen in new['screens']:
            for el in screen['elements']:
                if el['kind'] == 'component' and (el['component'] + '--' + el['variant']) in relevant_by_class:
                    candidates.append({'screen_id': screen['id'], 'component': el['component'], 'variant': el['variant'], 'element_id': el.get('id')})
    used_classes = {x['class'] for x in uses}
    for _, _, cls, _, _, _ in relevant:
        if cls not in used_classes:
            gaps.append(f'{cls}: affected CSS selector has no observed literal class usage')
    overrides = []
    if uses:
        uses_by_prop = {}
        for use in uses:
            uses_by_prop.setdefault(use['property'], []).append((use, set(use['co_classes'])))
        for path, line, selector_stripped, names, prop, value_stripped in override_candidates:
            prop_uses = uses_by_prop.get(prop)
            if not prop_uses:
                continue
            for use, co_classes in prop_uses:
                if any(n in co_classes for n in names):
                    overrides.append({'source': path, 'line': line, 'selector': selector_stripped, 'property': prop, 'value': value_stripped, 'consumer_source': use['source'], 'consumer_line': use['line'], 'status': 'candidate; cascade and selector match unverified'})
    plan = []
    old_tokens_css = render(old, True)[1]
    old_components_css = components_css(old)
    if same_design:
        new_tokens_css, new_components_css = old_tokens_css, old_components_css
    else:
        new_tokens_css, new_components_css = render(new, True)[1], components_css(new)
    generated = [('app/tokens.css', old_tokens_css, new_tokens_css), ('app/components.css', old_components_css, new_components_css)]
    for path, expected, target in generated:
        if path not in codepaths:
            if expected != target:
                raise ValueError(f'{path}: changed generated asset is not bound to a code node')
            gaps.append(f'{path}: generated asset is not bound to a code node')
            continue
        current = project_path(path).read_bytes()
        if current == target.encode():
            continue
        if expected == target:
            gaps.append(f'{path}: generated CSS differs from design; left unchanged')
            continue
        if current != expected.encode():
            raise ValueError(f'{path}: generated CSS differs from before design; refusing overwrite')
        plan.append({'path': path, 'preimage_sha256': digest(current), 'content': target})
    result = {'version': 1, 'changed_tokens': sorted(changed), 'observed_consumers': uses, 'structural_candidates': candidates, 'possible_overrides': overrides, 'runtime_inventory': inventory, 'unknowns': unknowns, 'gaps': sorted(set(gaps)), 'plan': plan, 'limitations': ['Static literal evidence only; dynamic classes, cascade, selector matching and runtime visibility are not established.']}
    if apply:
        apply_plan(root, result['plan'])
    return result


def apply_changes(project, changes):
    """Commit only allowlisted, preimage-pinned files; restore our writes on error."""
    root = Path(project).resolve(strict=True)
    allowed = {'design.json', 'app/tokens.css', 'app/components.css'}
    seen, prepared, committed = set(), [], []

    def checked(path, expected):
        target = within(root, path)
        info = target.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f'{path}: target must be an unlinked regular file')
        content = target.read_bytes()
        if digest(content) != expected:
            raise ValueError(f'{path}: stale preimage')
        return target, info, content

    def stage(target, content, mode):
        fd, name = tempfile.mkstemp(prefix='.token-scope-', dir=target.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(name, stat.S_IMODE(mode))
            return Path(name)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise

    try:
        for item in changes:
            path = item['path']
            if path not in allowed or path in seen or not isinstance(item.get('content'), str) or not SHA256_RE.fullmatch(item.get('preimage_sha256', '')):
                raise ValueError(f'invalid or duplicate change: {path}')
            seen.add(path)
            target, info, original = checked(path, item['preimage_sha256'])
            prepared.append({'item': item, 'target': target, 'info': info, 'original': original})
        for entry in prepared:
            entry['staged'] = stage(entry['target'], entry['item']['content'].encode('utf-8'), entry['info'].st_mode)
            entry['backup'] = stage(entry['target'], entry['original'], entry['info'].st_mode)
        for entry in prepared:
            checked(entry['item']['path'], entry['item']['preimage_sha256'])
        for entry in prepared:
            checked(entry['item']['path'], entry['item']['preimage_sha256'])
            os.replace(entry['staged'], entry['target'])
            committed.append(entry)
    except BaseException as exc:
        failures = []
        for entry in reversed(committed):
            try:
                checked(entry['item']['path'], digest(entry['item']['content'].encode('utf-8')))
                os.replace(entry['backup'], entry['target'])
            except (OSError, ValueError) as rollback_exc:
                failures.append(f"{entry['item']['path']}: {rollback_exc}")
        if failures:
            raise RuntimeError(f'{exc}; rollback skipped or failed: {"; ".join(failures)}') from exc
        raise
    finally:
        for entry in prepared:
            for key in ('staged', 'backup'):
                if key in entry:
                    entry[key].unlink(missing_ok=True)


def apply_plan(project, plan):
    apply_changes(project, plan)


_CSS_VAR_REF_RE = re.compile(r'^var\(\s*(--[A-Za-z0-9_-]{1,80})\s*(?:,[^)]*)?\)$')


def css_custom_property_name(token_path, code_syntax=None):
    """Resolve a canonical CSS custom property name from codeSyntax.WEB or dotted token path."""
    if isinstance(code_syntax, str):
        candidate = code_syntax.strip()
        match = _CSS_VAR_REF_RE.fullmatch(candidate)
        if match:
            return match.group(1)
        if re.fullmatch(r'--[A-Za-z0-9_-]{1,80}', candidate):
            return candidate
    slug = re.sub(r'[^A-Za-z0-9_-]+', '-', str(token_path)).strip('-').lower()
    return f'--{slug}'


def _format_css_token_value(value):
    if isinstance(value, dict) and {'r', 'g', 'b'} <= value.keys():
        r = max(0, min(255, round(float(value['r']) * 255)))
        g = max(0, min(255, round(float(value['g']) * 255)))
        b = max(0, min(255, round(float(value['b']) * 255)))
        a = float(value.get('a', 1.0))
        if a >= 0.999:
            return f'#{r:02x}{g:02x}{b:02x}'
        return f'rgba({r}, {g}, {b}, {round(a, 3)})'
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'{round(float(value), 4):g}px'
    return str(value)


def build_css_diff_proposals(updates, token_specs=None, code_syntax_map=None):
    """Build non-destructive CSS custom property diff proposals for updated design tokens."""
    if not isinstance(updates, dict) or not updates:
        return []
    specs = token_specs if isinstance(token_specs, dict) else {}
    syntax_map = code_syntax_map if isinstance(code_syntax_map, dict) else {}
    proposals = []
    for token_path in sorted(updates):
        value = updates[token_path]
        spec = specs.get(token_path) if isinstance(specs.get(token_path), dict) else {}
        web_syntax = syntax_map.get(token_path) or spec.get('codeSyntax') or (spec.get('$extensions') or {}).get('web')
        css_var = css_custom_property_name(token_path, web_syntax)
        # A number token has no unit. A Figma FLOAT does not say its unit, so it is px.
        css_val = css_value(value) if spec.get('type') in ('number', 'fontFamily') else _format_css_token_value(value)
        proposals.append({
            'token': token_path,
            'css_var': css_var,
            'code_syntax': f'var({css_var})',
            'proposed_value': css_val,
            'declaration': f'{css_var}: {css_val};',
            'applied': False,
        })
    return proposals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--before', required=True)
    parser.add_argument('--after', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--css-proposals', action='store_true', help='Include non-destructive CSS custom property diff proposals for changed tokens.')
    args = parser.parse_args()
    try:
        res = analyze(args.project, args.before, args.after, args.apply)
        if args.css_proposals:
            before, after = (compile_design(read_json(path)) for path in (args.before, args.after))
            written = css_token_values(before)
            specs = {path: {'codeSyntax': token['css_name']} for path, token in after['tokens'].items()}
            res['css_diff_proposals'] = [
                {**row, **({'mode': mode} if mode is not None else {})}
                for mode, values in css_token_values(after).items()
                for row in build_css_diff_proposals(dict(values.items() - written.get(mode, {}).items()), token_specs=specs)]
        print(json.dumps(res, ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
