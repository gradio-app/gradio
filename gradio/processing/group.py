"""Apps that share a machine's memory: `launch(autoscale_group="gpu0")`.

Each app keeps its own gateway, port and autoscaler. An app that has scaled to
zero and gets a request checks, before it starts a process, that the memory
its process needed last time is free. If it is not, it asks the idle apps of
its group, the longest idle first, to scale to zero until it is.

The apps find each other through a directory, named after the group, where
each one's gateway listens on a Unix socket. A lock file there lets one app at
a time make room and load, so that two apps do not count the same free memory.
There is no process for the group itself: it exists while its apps do.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

# A request to scale to zero is answered once the app's processes have exited
EVICT_TIMEOUT = 30
STATUS_TIMEOUT = 2


def directory(name: str) -> str:
    """Where the apps of the group `name` that this user runs meet. The
    name is hashed: a Unix socket's path is limited to about 100 characters."""
    digest = hashlib.sha256(name.encode()).hexdigest()[:12]
    path = os.path.join(tempfile.gettempdir(), f"gradio-groups-{os.getuid()}", digest)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


class Group:
    def __init__(
        self,
        name: str,
        label: str,
        status: Callable[[], dict[str, Any]],
        evict: Callable[[str], bool],
    ):
        self.name = name
        self.label = label
        self.status = status
        self.evict = evict
        self.directory = directory(name)
        self.path = os.path.join(self.directory, f"{os.getpid()}.sock")
        self.server: socket.socket | None = None

    def start(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(self.path)
        server.listen()
        self.server = server
        threading.Thread(target=self.accept, daemon=True, name="gradio-group").start()

    def close(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
            with contextlib.suppress(OSError):
                os.unlink(self.path)

    def accept(self) -> None:
        server = self.server
        while server is not None:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            threading.Thread(
                target=self.answer, args=(connection,), daemon=True
            ).start()

    def answer(self, connection: socket.socket) -> None:
        with connection, connection.makefile("rw") as stream:
            try:
                request = json.loads(stream.readline())
                if request["op"] == "evict":
                    reply = {"evicted": self.evict(str(request.get("app", "")))}
                else:
                    reply = self.status()
                stream.write(json.dumps(reply) + "\n")
                stream.flush()
            except (OSError, ValueError, KeyError, TypeError):
                pass

    def ask(self, path: str, request: dict, timeout: float) -> dict | None:
        """The answer of the app that listens at `path`, or None if it gave
        none. The socket of an app that has exited is removed."""
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(timeout)
                connection.connect(path)
                with connection.makefile("rw") as stream:
                    stream.write(json.dumps(request) + "\n")
                    stream.flush()
                    reply = json.loads(stream.readline())
                    return reply if isinstance(reply, dict) else None
        except (ConnectionRefusedError, FileNotFoundError):
            with contextlib.suppress(OSError):
                os.unlink(path)
        except (OSError, ValueError):
            pass
        return None

    def peers(self) -> list[tuple[str, dict]]:
        """The other apps of the group that answer, with their status."""
        try:
            names = os.listdir(self.directory)
        except OSError:
            return []
        result = []
        for name in names:
            path = os.path.join(self.directory, name)
            if not name.endswith(".sock") or path == self.path:
                continue
            status = self.ask(path, {"op": "status"}, STATUS_TIMEOUT)
            if status is not None:
                result.append((path, status))
        return result

    def lock(self, deadline: float) -> Any:
        """The group's lock, held until the returned file is closed, or None
        if another app still holds it at `deadline` (it may be stuck loading)."""
        import fcntl

        file = open(os.path.join(self.directory, "lock"), "w")
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return file
            except BlockingIOError:
                if time.monotonic() > deadline:
                    file.close()
                    return None
                time.sleep(0.1)
            except OSError:
                file.close()
                return None

    def make_room(
        self,
        fits: Callable[[], bool],
        wait_seconds: float,
        record: Callable[..., None],
    ) -> Any:
        """Called before this app starts a process from zero. Returns once
        `fits()`, after asking idle apps of the group to scale to zero if
        needed. While other apps hold memory but are busy, it waits for them,
        up to `wait_seconds`; after that, or when no other app is loaded, the
        process is started anyway. Returns the group's lock, to be closed when
        the process has loaded (or None if the lock could not be had)."""
        deadline = time.monotonic() + wait_seconds
        waited = False
        while True:
            lock = self.lock(deadline)
            try:
                if fits():
                    return lock
                peers = self.peers()
                idle = sorted(
                    (peer for peer in peers if peer[1].get("evictable")),
                    key=lambda peer: -peer[1].get("idle_seconds", 0),
                )
                for path, status in idle:
                    reply = self.ask(
                        path, {"op": "evict", "app": self.label}, EVICT_TIMEOUT
                    )
                    if reply and reply.get("evicted"):
                        record(
                            "Asked an idle app of the group to scale to zero",
                            app=status.get("app"),
                        )
                        print(
                            f"* Not enough free memory: {status.get('app')} was idle "
                            f'and scaled to zero (autoscale_group="{self.name}").'
                        )
                        if fits():
                            return lock
                loaded = [
                    status.get("app")
                    for _, status in self.peers()
                    if status.get("processes")
                ]
                if not loaded or time.monotonic() > deadline:
                    record(
                        "Starting without enough free memory: no app of the group "
                        "could make room",
                        loaded=loaded,
                    )
                    return lock
                if not waited:
                    waited = True
                    record(
                        "Waiting for an app of the group to become idle", loaded=loaded
                    )
                    print(
                        "* Not enough free memory, and the other apps of the group "
                        f"are in use ({', '.join(map(str, loaded))}): waiting for "
                        "one to become idle."
                    )
            except BaseException:
                if lock is not None:
                    lock.close()
                raise
            # Let the other apps run, and wake, while this one waits
            if lock is not None:
                lock.close()
            time.sleep(0.5)
