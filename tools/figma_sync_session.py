"""Durable, local scalar-token apply sessions. State belongs outside the app."""
import fcntl
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

import apply_figma_change as change
import private_io
import sync_figma_tokens as tokens
from design_system import compile_design, components_css, render


class SyncSession:
    def __init__(self, project, resolved, page_id, state_dir, prior_sync=None):
        self.project = Path(project).resolve(strict=True)
        self.resolved = Path(resolved).resolve(strict=True)
        self.page_id = page_id
        self.directory = Path(state_dir).absolute()
        if self.directory.is_symlink() or self.directory.resolve().is_relative_to(self.project):
            raise ValueError('Session state must be private and outside the project.')
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = self.directory.resolve(strict=True)
        if self.directory.stat().st_mode & 0o077:
            raise ValueError('Session state directory must have mode 0700.')
        self.prior = str(Path(prior_sync).resolve(strict=True)) if prior_sync else None

    def _read(self, path):
        return tokens.read_json(path)[0]

    def _write(self, path, value, *, text=None):
        payload = (change.encode(value) if text is None else text).encode('utf-8')
        private_io.atomic_write(path, payload, fsync_dir=True)

    def _identity_loaded(self):
        resolved_loaded = tokens.read_json(self.resolved)
        graph_loaded = tokens.read_json(change.code.within(self.project, 'graph.json'))
        bindings_sha = tokens.read_json(change.code.within(self.project, 'bindings.json'))[1]
        identity = {'project': str(self.project), 'resolved': str(self.resolved),
                    'resolved_sha256': resolved_loaded[1], 'page_id': self.page_id,
                    'graph_sha256': graph_loaded[1],
                    'bindings_sha256': bindings_sha}
        return identity, {'resolved': resolved_loaded, 'graph': graph_loaded}

    def _identity(self):
        return self._identity_loaded()[0]

    def _hashes(self):
        return {name: hashlib.sha256(change.code.within(self.project, name).read_bytes()).hexdigest()
                for name in ('design.json', 'app/tokens.css', 'app/components.css')}

    def _css_guard(self, model=None):
        if model is None:
            model = compile_design(self._read(change.code.within(self.project, 'design.json')))
        for name, expected in [('app/tokens.css', render(model, True)[1]),
                               ('app/components.css', components_css(model))]:
            if change.code.within(self.project, name).read_bytes() != expected.encode():
                raise ValueError(f'{name}: generated CSS differs from current design; refusing sync')

    def _validate(self, state, *, identity=None, loaded_identity=None):
        if identity is None:
            identity, loaded_identity = self._identity_loaded()
        if state['identity'] != identity:
            raise ValueError('Session project, page, resolved, graph or bindings changed.')
        compiled = None
        snapshot_data = None
        if state.get('prior'):
            wrapper = Path(state['prior'])
            result = self._read(wrapper / 'result.json')
            report, sha = tokens.read_json(wrapper / 'token-plan/impact.json')
            if result.get('status') != 'applied' or result.get('page_id') != self.page_id or result.get('token_report_sha256') != sha:
                raise ValueError('Session applied wrapper is corrupt or belongs to another page.')
            for key, path in [('design', self.project / 'design.json'), ('graph', self.project / 'graph.json'),
                              ('resolved', self.resolved)]:
                if report.get('pins', {}).get(key, {}).get('path') != str(path):
                    raise ValueError('Applied wrapper belongs to another project or resolved path.')
            if loaded_identity is None:
                resolved_loaded = tokens.read_json(self.resolved)
                graph_loaded = tokens.read_json(self.project / 'graph.json')
            else:
                resolved_loaded = loaded_identity['resolved']
                graph_loaded = loaded_identity['graph']
            sources = {'design': tokens.read_json(self.project / 'design.json'),
                       'resolved': resolved_loaded, 'graph': graph_loaded,
                       'before': tokens.read_json(state['snapshot'])}
            compiled = compile_design(sources['design'][0])
            tokens.check_prior(wrapper / 'token-plan', sources, compiled, self.page_id)
            snapshot_data = sources['before'][0]
        self._css_guard(compiled)
        return snapshot_data

    def _result(self, wrapper, status, *, impact=None):
        if wrapper is None:
            return dict(status=status, changed_tokens=[], screens=[], code_ids=[], files=[], report=None)
        receipt = self._read(wrapper / 'result.json')
        if impact is None:
            impact = self._read(wrapper / 'token-plan/impact.json')
        return dict(status=status, changed_tokens=impact['changed_roots'],
                    screens=receipt['declared_screens'], code_ids=receipt['observed_code_ids'],
                    files=receipt['planned_files'], report=str(wrapper))

    def _timestamp(self, readback):
        value = readback.get('exported_at')
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError('exported_at must be an ISO UTC timestamp.')
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError as error:
            raise ValueError('exported_at must be an ISO UTC timestamp.') from error
        if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
            raise ValueError('exported_at must be an ISO UTC timestamp.')
        return parsed.isoformat()

    def _finish(self, state, pending):
        wrapper = Path(pending['slot']) / 'applied'
        os.chmod(wrapper, 0o700)
        impact = self._read(wrapper / 'token-plan/impact.json')
        state['latest_exported_at'] = self._timestamp(self._read(Path(pending['slot']) / 'snapshot.json'))
        if not impact['changes'] and state.get('prior'):
            self._write(self.directory / 'state.json', state)
            (self.directory / 'pending.json').unlink()
            shutil.rmtree(pending['slot'])
            return self._result(None, 'unchanged')
        for path in sorted(wrapper.rglob('*'), reverse=True) + [wrapper, Path(pending['slot'])]:
            descriptor = os.open(path, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        for directory in (self.project, self.project / 'app'):
            descriptor = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        state.update(prior=str(wrapper), snapshot=str(Path(pending['slot']) / 'snapshot.json'))
        self._write(self.directory / 'state.json', state)
        (self.directory / 'pending.json').unlink()
        return self._result(wrapper, 'baseline' if pending['baseline'] else 'applied', impact=impact)

    def _recover(self, state):
        journal = self.directory / 'pending.json'
        if not journal.exists():
            return None
        pending = self._read(journal)
        if pending['identity'] != self._identity():
            raise ValueError('Interrupted sync identity no longer matches.')
        value = pending.get('slot')
        if not isinstance(value, str):
            raise ValueError('Interrupted sync slot must be an owned run directory.')
        slot = Path(value)
        if not slot.exists() and slot.parent == self.directory and slot.name.startswith('run-') and not slot.is_symlink():
            if not (state.get('prior') == str(slot / 'applied')) and self._hashes() == pending['before']:
                journal.unlink(missing_ok=True)
                return None
        if (slot.parent != self.directory or not slot.name.startswith('run-') or slot.is_symlink()
                or not slot.is_dir() or slot.stat().st_uid != os.getuid() or slot.stat().st_mode & 0o077):
            raise ValueError('Interrupted sync slot must be an owned private run directory.')
        if any(path.is_symlink() for path in slot.rglob('*')):
            raise ValueError('Interrupted sync run directory must not contain symlinks.')
        wrapper = slot / 'applied'
        # A committed pointer wins over its leftover journal after a crash.
        if state.get('prior') == str(wrapper):
            self._validate(state)
            journal.unlink()
            return self._result(wrapper, 'baseline' if pending['baseline'] else 'applied')
        current = self._hashes()
        if (wrapper / 'token-plan/impact.json').is_file() and (wrapper / 'code-scope.json').is_file():
            impact, report_sha = tokens.read_json(wrapper / 'token-plan/impact.json')
            scope = self._read(wrapper / 'code-scope.json')
            design_plan = wrapper / 'token-plan/design.json'
            if not impact['changes'] or design_plan.is_file():
                changes = list(scope['plan'])
                if impact['changes']:
                    changes.append({'path': 'design.json', 'content': design_plan.read_text(encoding='utf-8')})
                expected = dict(pending['before'])
                expected.update({item['path']: hashlib.sha256(item['content'].encode()).hexdigest() for item in changes})
                partial = (current != expected and current != pending['before']
                           and all(current[name] in (pending['before'][name], expected[name]) for name in current))
                if current == expected or partial:
                    receipt = {'status': 'applied', 'applied': True, 'page_id': self.page_id,
                               'planned_files': [item['path'] for item in changes],
                               'declared_screens': [item['screen_id'] for item in impact['screens']],
                               'observed_code_ids': sorted({node for use in scope['observed_consumers'] for node in use['code_ids']}),
                               'token_report_sha256': report_sha, 'expected_after': {item['path']: expected[item['path']] for item in changes}}
                    receipt_path = wrapper / 'result.json'
                    prior_snapshot_sha = tokens.read_json(state['snapshot'] if state.get('prior') else slot / 'snapshot.json')[1]
                    after_snapshot_sha = tokens.read_json(slot / 'snapshot.json')[1]
                    if receipt_path.exists():
                        existing = self._read(receipt_path)
                        expected_inputs = {
                            'design': pending['before']['design.json'],
                            'graph': pending['identity']['graph_sha256'],
                            'bindings': pending['identity']['bindings_sha256'],
                            'resolved': pending['identity']['resolved_sha256'],
                            'before': prior_snapshot_sha,
                            'after': after_snapshot_sha}
                        if ('inputs' in existing and existing['inputs'] != expected_inputs) or any(
                                key in existing and existing[key] != receipt[key]
                                for key in ('token_report_sha256', 'expected_after', 'page_id')):
                            raise ValueError('Interrupted sync receipt pins differ from the journal or artifacts.')
                        receipt = dict(existing, **receipt)
                    if partial:
                        if not design_plan.is_file():
                            raise ValueError('Interrupted sync is missing planned design artifacts.')
                        pins = impact.get('pins', {})
                        for key, path, sha in (('design', self.project / 'design.json', pending['before']['design.json']),
                                               ('graph', self.project / 'graph.json', pending['identity']['graph_sha256']),
                                               ('resolved', self.resolved, pending['identity']['resolved_sha256'])):
                            if pins.get(key, {}).get('path') != str(path) or pins.get(key, {}).get('sha256') != sha:
                                raise ValueError('Interrupted sync impact pins differ from the project or journal.')
                        if pins.get('before', {}).get('sha256') != prior_snapshot_sha:
                            raise ValueError('Interrupted sync before snapshot pin differs from session state.')
                        planned_design = tokens.read_json(design_plan)
                        compiled = compile_design(planned_design[0])
                        tokens.check_prior(
                            wrapper / 'token-plan',
                            {'design': planned_design,
                             'resolved': tokens.read_json(self.resolved),
                             'graph': tokens.read_json(change.code.within(self.project, 'graph.json')),
                             'before': tokens.read_json(slot / 'snapshot.json')},
                            compiled,
                            self.page_id,
                        )
                        planned_by_path = {item['path']: item['content'] for item in changes}
                        for css_path, expected_css in (('app/tokens.css', render(compiled, True)[1]),
                                                       ('app/components.css', components_css(compiled))):
                            css_bytes = (planned_by_path[css_path].encode()
                                         if css_path in planned_by_path
                                         else change.code.within(self.project, css_path).read_bytes())
                            if css_bytes != expected_css.encode():
                                raise ValueError(f'{css_path}: planned CSS differs from planned design; refusing sync')
                        remaining = []
                        for item in changes:
                            item_path = item.get('path')
                            if current.get(item_path) != expected.get(item_path):
                                if item.get('preimage_sha256') not in (None, pending['before'][item_path]):
                                    raise ValueError('Interrupted sync plan preimage differs from pending baseline.')
                                remaining.append({'path': item_path, 'content': item['content'], 'preimage_sha256': pending['before'][item_path]})
                        change.code.apply_changes(self.project, remaining)
                        if self._hashes() != expected:
                            raise ValueError('Interrupted sync recovery did not reach expected project state.')
                    self._write(receipt_path, receipt)
                    candidate = dict(state, prior=str(wrapper), snapshot=str(Path(pending['slot']) / 'snapshot.json'))
                    self._validate(candidate)
                    return self._finish(state, pending)
        if current != pending['before']:
            raise ValueError('Interrupted sync has partial writes or local edits; inspect pending.json before continuing.')
        journal.unlink(missing_ok=True)
        if os.name == 'posix':
            dir_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        if Path(pending['slot']).exists():
            shutil.rmtree(pending['slot'])
        return None

    def last_comparison(self):
        """Return the last committed paired snapshot and result after a restart."""
        descriptor = os.open(self.directory / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state_path = self.directory / 'state.json'
            if not state_path.exists() and not (self.directory / 'pending.json').exists():
                return None
            current_identity, loaded_identity = self._identity_loaded()
            state = self._read(state_path) if state_path.exists() else {
                'identity': current_identity, 'prior': None, 'snapshot': None}
            if state['identity'] != current_identity:
                raise ValueError('Session project, page, resolved, graph or bindings changed.')
            if self.prior and state.get('prior') and state.get('bootstrap_source') != self.prior:
                raise ValueError('Bootstrap prior does not match the existing session chain.')
            recovered = self._recover(state)
            if state_path.exists():
                state = self._read(state_path)
            if recovered:
                current_identity, loaded_identity = self._identity_loaded()
            snapshot_data = self._validate(state, identity=current_identity, loaded_identity=loaded_identity)
            if not state.get('prior'):
                return None
            snapshot = Path(state['snapshot'])
            slot = snapshot.parent
            if slot.parent != self.directory or not slot.name.startswith('run-'):
                return None
            if (slot.is_symlink() or snapshot.is_symlink() or snapshot.name != 'snapshot.json'
                    or state['prior'] != str(slot / 'applied')):
                raise ValueError('Committed comparison must belong to its session run directory.')
            wrapper = slot / 'applied'
            impact = self._read(wrapper / 'token-plan/impact.json')
            status = 'applied' if impact['changes'] else 'baseline'
            return snapshot_data, self._result(wrapper, status, impact=impact)

    def sync(self, readback):
        if not isinstance(readback, dict):
            raise ValueError('Native readback must be an object.')
        encoded = change.encode(readback)
        if len(encoded.encode()) > tokens.MAX_BYTES:
            raise ValueError('Native readback exceeds 2 MB.')
        descriptor = os.open(self.directory / 'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state_path = self.directory / 'state.json'
            current_identity, loaded_identity = self._identity_loaded()
            state = self._read(state_path) if state_path.exists() else {'identity': current_identity, 'prior': None, 'snapshot': None}
            if state['identity'] != current_identity:
                raise ValueError('Session project, page, resolved, graph or bindings changed.')
            if self.prior and state.get('prior') and state.get('bootstrap_source') != self.prior:
                raise ValueError('Bootstrap prior does not match the existing session chain.')
            recovered = self._recover(state)
            if recovered:
                state = self._read(state_path)
                if self._read(state['snapshot']) == readback:
                    return recovered
                current_identity, loaded_identity = self._identity_loaded()
            if self.prior and state.get('prior') is None:
                wrapper = Path(self.prior)
                receipt = self._read(wrapper / 'result.json')
                report, sha = tokens.read_json(wrapper / 'token-plan/impact.json')
                if receipt.get('status') != 'applied' or receipt.get('page_id') != self.page_id or receipt.get('token_report_sha256') != sha:
                    raise ValueError('Bootstrap requires an intact applied wrapper for this page.')
                exported = Path(report['pins']['after']['path'])
                if tokens.read_json(exported)[1] != report['pins']['after']['sha256']:
                    raise ValueError('Bootstrap prior after export digest differs.')
                snapshot = self.directory / 'bootstrap.json'
                # Preserve the exact byte pin used by check_prior, including whitespace.
                private_io.atomic_write(snapshot, exported.read_bytes(), fsync_dir=True)
                state.update(prior=str(wrapper), snapshot=str(snapshot), bootstrap_source=self.prior)
                snapshot_data = self._validate(state, identity=current_identity, loaded_identity=loaded_identity)
                self._write(state_path, state)
            else:
                snapshot_data = self._validate(state, identity=current_identity, loaded_identity=loaded_identity)
            incoming_time = self._timestamp(readback)
            latest = state.get('latest_exported_at') or (
                self._timestamp(snapshot_data) if snapshot_data is not None else (
                    self._timestamp(self._read(state['snapshot'])) if state.get('snapshot') else None
                )
            )
            if latest and (incoming_time is None or datetime.fromisoformat(incoming_time) < datetime.fromisoformat(latest)):
                raise ValueError('Readback is older than the last accepted native snapshot.')
            if state.get('prior') and snapshot_data == readback:
                return self._result(None, 'unchanged')
            slot = Path(tempfile.mkdtemp(prefix='run-', dir=self.directory))
            snapshot = slot / 'snapshot.json'
            self._write(snapshot, readback, text=encoded)
            baseline = state.get('prior') is None
            pending = {'identity': state['identity'], 'slot': str(slot), 'before': self._hashes(), 'baseline': baseline}
            self._write(self.directory / 'pending.json', pending)
            try:
                change.run(self.project, self.resolved, snapshot if baseline else state['snapshot'], snapshot,
                           self.page_id, slot / 'applied', apply=True, prior_sync=state.get('prior'))
            except BaseException:
                if self._hashes() == pending['before']:
                    (self.directory / 'pending.json').unlink(missing_ok=True)
                    if os.name == 'posix':
                        dir_fd = os.open(self.directory, os.O_RDONLY)
                        try:
                            os.fsync(dir_fd)
                        finally:
                            os.close(dir_fd)
                    if slot.exists():
                        shutil.rmtree(slot)
                raise
            return self._finish(state, pending)
