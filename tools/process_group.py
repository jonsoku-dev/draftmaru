"""End a program together with everything that it started."""
import os
import signal
import time


def end_group(process):
    """Kill the group of a process that was started with start_new_session=True, and wait for the process.

    On macOS a child that the process starts in the moment of the signal does not get it, so the signal goes out again until nobody is left.
    """
    if os.name != 'posix':
        if process.poll() is None:
            process.kill()
        process.wait()
        return
    for _ in range(100):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            break  # macOS reports EPERM when the group holds only unreaped zombies.
        process.wait()
        time.sleep(.01)
    process.wait()
