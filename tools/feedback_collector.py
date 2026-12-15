"""Run the Figma Flow report collector on a private loopback listener."""
import argparse
import os
from pathlib import Path
import sqlite3

import local_endpoint

from metrics.collector import MAX_REPORT_BYTES, create_server, decode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True, help='SQLite path inside a private directory')
    parser.add_argument('--grants', type=Path, required=True, help='Owner-only JSON file of report credentials')
    parser.add_argument('--port', type=int, default=0, help='Loopback port (default: OS assigned)')
    parser.add_argument('--retention-days', type=int, default=30)
    args = parser.parse_args()
    try:
        path = args.grants
        info = path.stat()
        if (path.is_symlink() or not path.is_file() or info.st_size > MAX_REPORT_BYTES
                or info.st_mode & 0o077 or info.st_uid != os.getuid()):
            raise ValueError('Invalid grants file')
        with create_server(args.database, decode(path.read_bytes()), port=args.port,
                           retention_days=args.retention_days) as server:
            print(f'Report collector listening on {local_endpoint.bind_origin(server.server_port)}', flush=True)
            server.serve_forever()
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(1, 'Collector could not start. Check the port, private database and grants configuration.\n')
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
