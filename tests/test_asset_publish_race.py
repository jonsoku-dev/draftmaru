"""Check that publication preserves a save made after its final target stat."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import asset_exchange_io as asset_io
import figma_workspace as workspace


class AssetPublishRace(unittest.TestCase):
    def test_atomic_save_after_final_stat_is_recoverable(self):
        original, desired, external = b'baseline', b'exported', b'editor saved'
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            target = root / 'card.svg'
            target.write_bytes(original)
            edit = root / 'editor.tmp'
            edit.write_bytes(external)
            stat_at = os.stat
            with asset_io.root_directory(root, write=True) as parent:
                def save_after_stat(path, *args, **kwargs):
                    info = stat_at(path, *args, **kwargs)
                    if path == target.name and kwargs.get('dir_fd') == parent and edit.exists():
                        os.replace(edit, target)
                    return info

                with patch.object(os, 'stat', save_after_stat):
                    with self.assertRaises(ValueError) as conflict:
                        asset_io.publish(parent, target.name, desired, workspace.digest(original), write=True)

            self.assertFalse(edit.exists())
            self.assertEqual(target.read_bytes(), desired)
            recovery = root / conflict.exception.recovery_path
            self.assertEqual(recovery.read_bytes(), external)
            self.assertEqual(recovery.parent.stat().st_mode & 0o777, 0o700)
            self.assertIn(conflict.exception.recovery_path, str(conflict.exception))
