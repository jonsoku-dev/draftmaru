#!/usr/bin/env python3
"""Check repository maintenance contracts and retain locally executed evidence."""
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()

import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import tokenize

if __package__:
    from .test_env import private_test_config
else:
    from test_env import private_test_config

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = Path('tools/maintenance-contract.json')


def policy(root):
    data = json.loads((root / CONTRACT).read_bytes())
    if data['schema'] != 'draftmaru-maintenance-v1':
        raise ValueError('Unknown maintenance contract')
    return data


_SCOPE_SKIP_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_BLOCK_ATTRS = ('body', 'orelse', 'finalbody', 'handlers', 'cases')


def _collect_json_imports(node, modules, decoders):
    cls = type(node)
    if cls is ast.Import:
        for alias in node.names:
            if alias.name == 'json':
                modules.add(alias.asname or alias.name)
    elif cls is ast.ImportFrom and node.module == 'json':
        for alias in node.names:
            if alias.name in ('load', 'loads'):
                decoders.add(alias.asname or alias.name)


def _walk_function_ast(root_node):
    nodes = []
    stack = [root_node]
    pop = stack.pop
    append = stack.append
    append_node = nodes.append
    AST = ast.AST
    while stack:
        node = pop()
        append_node(node)
        for field in node._fields:
            value = getattr(node, field, None)
            if value is None:
                continue
            if type(value) is list:
                for item in value:
                    if isinstance(item, AST):
                        append(item)
            elif isinstance(value, AST):
                append(value)
    return nodes


def graph_decode_findings(root, *, parsed=None):
    findings = []
    for name, functions in policy(root)['graphDecoding'].items():
        tree = parsed.get(name) if parsed is not None else None
        if tree is None:
            tree = ast.parse((root / name).read_bytes(), filename=name)
        modules, decoders = set(), set()
        declared = {}
        stack = []
        for stmt in tree.body:
            if type(stmt) is ast.FunctionDef:
                declared[stmt.name] = stmt
            else:
                stack.append(stmt)
        while stack:
            node = stack.pop()
            if type(node) in (ast.Import, ast.ImportFrom):
                _collect_json_imports(node, modules, decoders)
            elif not isinstance(node, _SCOPE_SKIP_TYPES):
                for attr in _BLOCK_ATTRS:
                    sub = getattr(node, attr, None)
                    if sub:
                        stack.extend(sub)
        for function in functions:
            if function not in declared:
                findings.append({'path':name, 'line':1, 'message':f'Register the replacement for graph boundary {function}.'})
                continue
            fn_nodes = _walk_function_ast(declared[function])
            fn_modules = modules
            fn_decoders = decoders
            for n in fn_nodes:
                cls = type(n)
                if cls is ast.Import or cls is ast.ImportFrom:
                    if fn_modules is modules:
                        fn_modules = set(modules)
                    if fn_decoders is decoders:
                        fn_decoders = set(decoders)
                    _collect_json_imports(n, fn_modules, fn_decoders)
            if not fn_modules and not fn_decoders:
                continue
            for n in fn_nodes:
                if (isinstance(n, ast.Attribute) and n.attr in ('load','loads')
                        and isinstance(n.value, ast.Name) and n.value.id in fn_modules
                        or isinstance(n, ast.Name) and n.id in fn_decoders):
                    findings.append({'path':name, 'line':n.lineno,
                        'message':'Raw JSON decoding can silently select a duplicate graph field. Use graph_document.read_json/decode_json or the portable graph decoder.'})
    return findings


def audit(root):
    """Inventory tracked rules, decoder candidates and comments without copying their text."""
    raw = subprocess.check_output(['git','ls-files','-z'],cwd=root)
    tracked = sorted(Path(entry.decode()) for entry in raw.split(b'\0') if entry)
    graph_ingress = policy(root)['graphDecoding']
    rules, comments, decoders, unclassified = [], [], [], []
    for relative in tracked:
        parts = relative.parts
        if parts[0]=='vendor' or parts[:2]==('figma-bridge','assets'):
            continue
        file = root / relative
        if not file.is_file() or file.is_symlink():
            continue
        name = relative.as_posix()
        if relative.suffix == '.md' and (
                name in ('AGENTS.md','CONSTITUTION.md','CONTRIBUTING.md') or parts[0]=='skills'):
            lines = file.read_text(encoding='utf-8').splitlines()
            for number, line in enumerate(lines, 1):
                if re.match(r'^#{1,6} ',line):
                    rules.append({'path':name,'line':number,'heading':line.lstrip('# ')})
        elif relative.suffix == '.py' and parts[0] in {'tools','skills','apps','tests'}:
            try:
                with tokenize.open(file) as stream:
                    source = stream.read()
                for token in tokenize.generate_tokens(io.StringIO(source).readline):
                    if token.type != tokenize.COMMENT:
                        continue
                    hint = 'external-constraint' if re.search(r'license|copyright|SPDX|shebang|coding:',token.string,re.I) or token.string.startswith('#!') else 'review'
                    if re.search(r'workaround|임시|우회|땜질|FIXME|TODO',token.string,re.I):
                        hint = 'review-possible-workaround'
                    comments.append({'path':name,'line':token.start[0],'hint':hint})
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
                            and isinstance(node.func.value,ast.Name) and node.func.value.id=='json'
                            and node.func.attr in ('load','loads')):
                        decoders.append({'path':name,'line':node.lineno,
                                         'graphFunctions':graph_ingress.get(name,[])})
            except (OSError, SyntaxError, tokenize.TokenError, UnicodeError) as exc:
                unclassified.append({'path':name,'reason':type(exc).__name__})
    return {'schema':'draftmaru-maintenance-audit-v1','rules':rules,
            'pythonComments':comments,'rawDecoderCandidates':decoders,'unclassified':unclassified,
            'violations':graph_decode_findings(root)}


def fingerprint(root):
    try:
        files = subprocess.check_output(['git','ls-files','-co','--exclude-standard','-z'], cwd=root, stderr=subprocess.DEVNULL)
        paths = sorted({Path(name.decode()) for name in files.split(b'\0') if name})
    except (OSError, subprocess.SubprocessError):
        paths = sorted(path.relative_to(root) for path in root.rglob('*') if path.is_file()
                       and not {'node_modules', '.draftmaru', '.git', '__pycache__'} & set(path.relative_to(root).parts))
    sha = hashlib.sha256()
    for path in paths:
        item = root/path
        if item.is_file() and not item.is_symlink():
            sha.update(path.as_posix().encode() + b'\0')
            with item.open('rb') as stream:
                sha.update(hashlib.file_digest(stream,'sha256').digest())
    return sha.hexdigest()


def artifact_digest(path):
    with path.open('rb') as stream:
        return {'sha256': hashlib.file_digest(stream, 'sha256').hexdigest(),
                'bytes': os.fstat(stream.fileno()).st_size}


def run_step(step, root, scratch, capture_screen):
    name = step['id']
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', name):
        raise ValueError(f'Invalid verification step ID: {name!r}')
    argv = step['argv']
    if argv[0] == 'python3':
        argv = [sys.executable, *argv[1:]]
    env = {**os.environ, **dict.fromkeys(('TMPDIR','TMP','TEMP'), str(scratch)),
           'PYTHONDONTWRITEBYTECODE': '1'}
    screenshot = scratch / (name + '.png')
    if capture_screen:
        env['DRAFTMARU_PANEL_WORKSPACE_SCREENSHOT'] = str(screenshot)
    log = scratch / (name + '.log')
    status = 'unavailable'
    returncode = None
    with private_test_config() as xdg, log.open('xb') as stream:
        env['XDG_CONFIG_HOME'] = xdg
        try:
            process = subprocess.Popen(argv, cwd=root, env=env, stdout=stream,
                                       stderr=subprocess.STDOUT, start_new_session=(os.name == 'posix'))
        except FileNotFoundError:
            reason = 'executable-missing'
        else:
            try:
                returncode = process.wait(timeout=step.get('timeoutSeconds', 300))
                status = 'failed' if returncode else 'passed'
                reason = 'exit-nonzero' if returncode else None
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                try:
                    if os.name == 'posix':
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except (ProcessLookupError, PermissionError):
                    pass  # macOS reports EPERM when the group holds only unreaped zombies.
                process.wait()
                if isinstance(exc, KeyboardInterrupt):
                    raise
                reason = 'timeout'
    captured = capture_screen and screenshot.is_file() and not screenshot.is_symlink()
    if capture_screen and status == 'passed' and not captured:
        status, reason = 'unavailable', 'screenshot-missing'
    output = artifact_digest(log)
    with log.open('rb') as stream:
        # unittest/TAP summarize counts at the end. Never retain arbitrary child output.
        stream.seek(max(0, output['bytes'] - 16384))
        tail = stream.read().decode('utf-8', errors='replace')
    skipped = re.findall(r'(?:skipped=|# skipped |ℹ skipped )(\d+)', tail)
    row = {'id':name, 'argv':step['argv'], 'status':status, 'returncode':returncode,
           'skipped':sum(map(int, skipped)), 'output':output}
    if reason:
        row['reason'] = reason
    if captured:
        row['screenshot'] = artifact_digest(screenshot)
    return row


def verify(profile, out, base=None):
    contract = policy(ROOT)
    steps = contract['profiles'][profile]
    capture_screen = profile == 'ui'
    if capture_screen and base is None:
        raise ValueError('UI evidence needs --base PATH for before/after verification')
    limit = contract.get('artifactRetention', {}).get('receiptBytes', 65536)
    out.mkdir(parents=True, exist_ok=False)
    try:
        sources = {'candidate': fingerprint(ROOT)}
        if base is not None:
            sources['base'] = fingerprint(base)
        with tempfile.TemporaryDirectory(prefix='draftmaru-verify-') as temporary:
            scratch = Path(temporary).resolve()
            rows = [
                run_step(step, base if step['id']=='panel-before' else ROOT, scratch, capture_screen)
                for step in steps
            ]
        status = 'passed' if all(r['status']=='passed' for r in rows) else 'incomplete'
        if fingerprint(ROOT)!=sources['candidate'] or (base and fingerprint(base)!=sources['base']):
            status = 'source-changed'
        evidence = json.dumps({'schema':'draftmaru-maintenance-evidence-v2', 'profile':profile,
                               'sources':sources, 'steps':rows, 'status':status},
                              indent=2, ensure_ascii=False).encode() + b'\n'
        if len(evidence) > limit:
            raise ValueError('Verification receipt exceeds the declared byte limit')
        with (out/'evidence.json').open('xb') as receipt:
            receipt.write(evidence)
    except BaseException:
        # The output directory is owned by this invocation. Keep a completed receipt only.
        if not any(out.iterdir()):
            out.rmdir()
        raise
    print(f'{profile}: {status} ({out / "evidence.json"})')
    return int(status != 'passed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('check', help='Reject known graph ownership bypasses')
    commands.add_parser('audit', help='List tracked rule and code candidates without editing source')
    evidence = commands.add_parser('verify', help='Execute a declared verification profile and write evidence')
    evidence.add_argument('--profile', required=True, choices=tuple(policy(ROOT)['profiles']))
    evidence.add_argument('--out', type=Path, required=True)
    evidence.add_argument('--base', type=Path, help='Baseline checkout for UI before/after screenshots')
    args = parser.parse_args()
    if args.command == 'audit':
        print(json.dumps(audit(ROOT),ensure_ascii=False,indent=2))
        return 0
    if args.command == 'check':
        import ssot_scan
        parsed = {}
        graph_paths = frozenset(policy(ROOT)['graphDecoding'])
        ssot_findings = ssot_scan.check(ROOT, parsed=parsed, parsed_paths=graph_paths)
        findings = graph_decode_findings(ROOT, parsed=parsed) + ssot_findings
        for item in findings:
            print(f"{item['path']}:{item['line']}: {item['message']}", file=sys.stderr)
        return int(bool(findings))
    try:
        return verify(args.profile,args.out.resolve(),args.base.resolve() if args.base else None)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'maintenance: {exc}\n')


if __name__ == '__main__':
    def cancel(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('Verification cancelled. Temporary output was reclaimed.', file=sys.stderr)
        raise SystemExit(130)
