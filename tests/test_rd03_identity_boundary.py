"""Task identity stays independent of a control operation id.

Synthetic workspace setup is not a live Figma panel observation.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import figma_control as control
import figma_workspace as workspace


EXPECTED = {
    'task_key': 'discovery',
    'revision_length': 64,
    'operation_id_length': 32,
    'identities_differ': True,
    'operation_uses_task_key': True,
    'catalogue_contains_operation_id': False,
    'catalogue_revision_unchanged': True,
    'journal_operation_id_matches': True,
    'dependency_inferred': False,
    'request_count': 1,
}


def task_operation_boundary(root, revision):
    """Show that a prepared task revision is not a control operation id."""
    before = workspace.current(root)
    task = next((row for row in before['tasks'] if row.get('key') == 'discovery'), None)
    if not task or task.get('revision') != revision:
        raise ValueError('Prepared task revision mismatch')
    request = control.enqueue(root, 'discovery', 'read', 'fixturefile', '12:1', revision, 30)
    journal = control.journal_history(control.status(root))
    after = workspace.current(root)
    current = next(row for row in after['tasks'] if row.get('key') == 'discovery')
    return {
            'task_key': task['key'],
        'revision_length': len(task['revision']),
        'operation_id_length': len(request['operation_id']),
        'identities_differ': request['operation_id'] not in {task['revision'], task['key']},
        'operation_uses_task_key': request['key'] == task['key'],
        'catalogue_contains_operation_id': any(row.get('key') == request['operation_id'] for row in after['tasks']),
        'catalogue_revision_unchanged': current.get('revision') == task['revision'],
        'journal_operation_id_matches': journal.get('operation_id') == request['operation_id'],
        'dependency_inferred': 'depends_on' in task or 'depends_on' in current,
        'request_count': len(list((Path(root) / '.control' / 'requests').glob('*.json'))),
    }


@unittest.skipUnless(os.name == 'posix', 'Private workspace requires POSIX')
class IdentityBoundaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.root = self.directory / 'workspace'
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from metrics_hub_cleanup import register_metrics_hub_cleanup
        register_metrics_hub_cleanup(self, self.root)
        assigned = self.directory / 'assigned.json'
        assigned.write_text('{"id":"12345"}')
        workspace.init(self.root, assigned)
        self.prepared = workspace.prepare(self.root, 'discovery', 'Read values', 'discover', ['--file-key', 'fixturefile', '--page-id', '12:1'])
        control.enable(self.root, 49231)

    def test_task_identity_is_not_a_control_operation(self):
        self.assertEqual(task_operation_boundary(self.root, self.prepared['revision']), EXPECTED)
