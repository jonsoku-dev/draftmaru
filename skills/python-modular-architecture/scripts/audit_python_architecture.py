#!/usr/bin/env python3
"""Audit Python module line budgets, wildcard imports, top-level cycles, and graphDecoding defs."""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys

DEFAULT_MAX_LINES = 1200
DEFAULT_WARN_LINES = 900
IGNORED_PARTS = frozenset({'__pycache__', 'node_modules', '.git'})


def _count_lines(path: Path) -> int:
    data = path.read_bytes()
    if not data:
        return 0
    return data.count(b'\n') + (0 if data.endswith(b'\n') else 1)


def _discover_python_files(root: Path) -> list[Path]:
    found: list[Path] = []
    tools_dir = root / 'tools'
    if tools_dir.is_dir():
        for path in sorted(tools_dir.rglob('*.py')):
            if not (IGNORED_PARTS & set(path.parts)):
                found.append(path)
    skills_dir = root / 'skills'
    if skills_dir.is_dir():
        for path in sorted(skills_dir.glob('*/scripts/*.py')):
            if not (IGNORED_PARTS & set(path.parts)):
                found.append(path)
    return found


def _is_type_checking_if(node: ast.AST) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING':
        return True
    if isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING':
        return True
    return False


def _top_level_imports(tree: ast.Module, module_name: str, known_modules: set[str]) -> tuple[list[tuple[int, str]], set[str]]:
    wildcards: list[tuple[int, str]] = []
    edges: set[str] = set()

    def walk_body(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if isinstance(stmt, ast.ClassDef):
                walk_body(stmt.body)
                continue
            if _is_type_checking_if(stmt):
                continue
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    top = alias.name.split('.', 1)[0]
                    if top in known_modules and top != module_name:
                        edges.add(top)
            elif isinstance(stmt, ast.ImportFrom):
                if any(alias.name == '*' for alias in stmt.names):
                    wildcards.append((stmt.lineno, stmt.module or ''))
                if stmt.level == 0 and stmt.module:
                    top = stmt.module.split('.', 1)[0]
                    if top in known_modules and top != module_name:
                        edges.add(top)
                elif stmt.level == 1 and stmt.module:
                    top = stmt.module.split('.', 1)[0]
                    if top in known_modules and top != module_name:
                        edges.add(top)
                elif stmt.level == 1 and stmt.module is None:
                    for alias in stmt.names:
                        top = alias.name.split('.', 1)[0]
                        if top in known_modules and top != module_name:
                            edges.add(top)
            elif isinstance(stmt, ast.If):
                walk_body(stmt.body)
                walk_body(stmt.orelse)
            elif isinstance(stmt, ast.Try):
                walk_body(stmt.body)
                for handler in stmt.handlers:
                    walk_body(handler.body)
                walk_body(stmt.orelse)
                walk_body(stmt.finalbody)
            elif hasattr(ast, 'TryStar') and isinstance(stmt, ast.TryStar):
                walk_body(stmt.body)
                for handler in stmt.handlers:
                    walk_body(handler.body)
                walk_body(stmt.orelse)
                walk_body(stmt.finalbody)

    walk_body(tree.body)
    return wildcards, edges


def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    cycles: list[list[str]] = []
    seen_canonical: set[tuple[str, ...]] = set()
    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            status = state.get(nxt, 0)
            if status == 0:
                dfs(nxt)
            elif status == 1:
                idx = stack.index(nxt)
                cycle = stack[idx:]
                min_pos = min(range(len(cycle)), key=cycle.__getitem__)
                rotated = tuple(cycle[min_pos:] + cycle[:min_pos])
                if rotated not in seen_canonical:
                    seen_canonical.add(rotated)
                    cycles.append([*rotated, rotated[0]])
        stack.pop()
        state[node] = 2

    for mod in sorted(graph):
        if state.get(mod, 0) == 0:
            dfs(mod)
    return cycles


def _check_graph_decoding(root: Path, parsed_trees: dict[str, ast.Module]) -> list[dict]:
    contract_path = root / 'tools' / 'maintenance-contract.json'
    if not contract_path.is_file():
        return []
    try:
        contract = json.loads(contract_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        return [{'code': 'invalid-maintenance-contract', 'path': 'tools/maintenance-contract.json', 'message': str(exc)}]
    mapping = contract.get('graphDecoding')
    if not isinstance(mapping, dict):
        return []
    issues: list[dict] = []
    for rel_path, names in sorted(mapping.items()):
        tree = parsed_trees.get(rel_path)
        if tree is None:
            file_path = root / rel_path
            if not file_path.is_file():
                issues.append({
                    'code': 'missing-graph-decoding-file',
                    'path': rel_path,
                    'message': f'Declared graphDecoding file does not exist: {rel_path}',
                })
                continue
            try:
                tree = ast.parse(file_path.read_text(encoding='utf-8'), filename=rel_path)
            except SyntaxError as exc:
                issues.append({
                    'code': 'syntax-error',
                    'path': rel_path,
                    'message': str(exc),
                })
                continue
        top_defs = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for func_name in names:
            if func_name not in top_defs:
                issues.append({
                    'code': 'missing-graph-decoding-def',
                    'path': rel_path,
                    'symbol': func_name,
                    'message': f'Required top-level def {func_name!r} missing from {rel_path}',
                })
    return issues


def audit_repository(
    root: Path,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    warn_lines: int = DEFAULT_WARN_LINES,
) -> dict:
    root = Path(root).resolve()
    files = _discover_python_files(root)
    flat_tools: dict[str, str] = {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        if path.parent == root / 'tools':
            flat_tools[path.stem] = rel

    known_modules = set(flat_tools.keys())
    parsed_trees: dict[str, ast.Module] = {}
    errors: list[dict] = []
    warnings: list[dict] = []
    import_graph: dict[str, set[str]] = {}
    file_sizes: list[dict] = []

    for path in files:
        rel = path.relative_to(root).as_posix()
        lines = _count_lines(path)
        file_sizes.append({'path': rel, 'lines': lines})
        if lines > max_lines:
            errors.append({
                'code': 'line-limit-exceeded',
                'path': rel,
                'lines': lines,
                'limit': max_lines,
                'message': f'{rel} has {lines} lines (max {max_lines})',
            })
        elif lines > warn_lines:
            warnings.append({
                'code': 'line-limit-warning',
                'path': rel,
                'lines': lines,
                'limit': warn_lines,
                'message': f'{rel} has {lines} lines (warn threshold {warn_lines})',
            })

        try:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source, filename=rel)
        except (OSError, SyntaxError) as exc:
            errors.append({
                'code': 'parse-error',
                'path': rel,
                'message': str(exc),
            })
            continue
        parsed_trees[rel] = tree

        mod_name = path.stem if path.parent == root / 'tools' else ''
        wildcards, edges = _top_level_imports(tree, mod_name, known_modules)
        for lineno, target in wildcards:
            errors.append({
                'code': 'wildcard-import',
                'path': rel,
                'line': lineno,
                'message': f'Wildcard import from {target or "."} in {rel}:{lineno}',
            })
        if mod_name:
            import_graph[mod_name] = edges

    cycles = _find_cycles(import_graph)
    for cycle in cycles:
        errors.append({
            'code': 'top-level-import-cycle',
            'cycle': cycle,
            'message': 'Top-level import cycle: ' + ' -> '.join(cycle),
        })

    errors.extend(_check_graph_decoding(root, parsed_trees))
    file_sizes.sort(key=lambda row: (-row['lines'], row['path']))

    return {
        'ok': not errors,
        'root': str(root),
        'max_lines': max_lines,
        'warn_lines': warn_lines,
        'scanned_files': len(files),
        'largest_files': file_sizes[:15],
        'cycles': cycles,
        'errors': errors,
        'warnings': warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument('--max-lines', type=int, default=DEFAULT_MAX_LINES)
    parser.add_argument('--warn-lines', type=int, default=DEFAULT_WARN_LINES)
    parser.add_argument('--check', action='store_true', help='Exit non-zero if any architecture error is found')
    parser.add_argument('--json', action='store_true', help='Print full JSON report')
    args = parser.parse_args(argv)

    report = audit_repository(args.root, max_lines=args.max_lines, warn_lines=args.warn_lines)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"python-architecture: scanned={report['scanned_files']} "
            f"errors={len(report['errors'])} warnings={len(report['warnings'])} "
            f"max_lines={report['max_lines']}"
        )
        for item in report['errors']:
            print(f"ERROR [{item['code']}] {item['message']}", file=sys.stderr)
        for item in report['warnings']:
            print(f"WARN  [{item['code']}] {item['message']}")
    if args.check and not report['ok']:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
