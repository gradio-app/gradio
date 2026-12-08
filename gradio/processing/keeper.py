"""What the launching process becomes when its app scales to zero.

With GRADIO_AUTOSCALE_MIN_REPLICAS=0 the process that ran `launch()` hands over
to the gateway once the app is idle (`Worker.hand_over`). It cannot exit: a
terminal, or a container as its PID 1, waits for it. So it replaces itself with
this script, which keeps its PID and holds none of the app's memory. It stops
the gateway when it is told to stop, and exits when the gateway does.

Run as a script, so that it imports nothing of Gradio.
"""

import os
import signal
import sys
import time


def main(gateway: int) -> None:
    def stop(*_):
        try:
            os.kill(gateway, signal.SIGTERM)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while True:
        # Children this process started before it handed over
        try:
            while True:
                pid, _ = os.waitpid(-1, os.WNOHANG)
                if pid == 0:
                    break
                if pid == gateway:
                    return
        except ChildProcessError:
            pass
        try:
            os.kill(gateway, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        time.sleep(0.5)


if __name__ == "__main__":
    main(int(sys.argv[1]))
