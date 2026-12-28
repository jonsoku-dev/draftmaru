"""limited_file_size.py BYTES SCRIPT [ARG ...]: run a script that cannot write a larger file, as on a full disk."""
import atexit
import os
import resource
import runpy
import sys

_soft, hard = before = resource.getrlimit(resource.RLIMIT_FSIZE)
atexit.register(resource.setrlimit, resource.RLIMIT_FSIZE, before)  # Coverage writes its data after this.
size, *sys.argv = sys.argv[1:]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
resource.setrlimit(resource.RLIMIT_FSIZE, (int(size), hard))
runpy.run_path(sys.argv[0], run_name='__main__')
