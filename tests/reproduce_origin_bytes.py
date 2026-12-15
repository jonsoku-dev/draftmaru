"""A local archive's presentation rules must not define the trusted source."""
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reproduce_canonical import check, startup


def exercise():
    command = startup.HostAdapter.command

    def object_source(self, argv, **options):
        assert not ('archive' in argv and options.get('cwd')), 'uses a checkout archive instead of committed blobs'
        return command(self, argv, **options)

    with patch.object(startup.HostAdapter, 'command', object_source):
        check()


if __name__ == '__main__':
    exercise()
