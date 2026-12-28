"""Ending an app that a test started as its own process, with the processes
that app started (its gateway and app processes)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

import psutil
import pytest

WINDOWS = sys.platform == "win32"

# Windows has no SIGKILL; there, `os.kill` ends a process with TerminateProcess
# for any signal other than the two console events.
SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def own_group() -> dict:
    """`subprocess.Popen` arguments that start a process apart from the
    test's own, so that `signal_tree` reaches it and what it started."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def signal_tree(process: subprocess.Popen, signum: int = signal.SIGTERM) -> None:
    """Sends `signum` to a process started with `own_group()` and to the
    processes it started. Windows has no signals to send to a group: there
    every process of the tree is ended."""
    if not WINDOWS:
        os.killpg(process.pid, signum)
        return
    try:
        parent = psutil.Process(process.pid)
    except psutil.NoSuchProcess:
        return
    tree = [*parent.children(recursive=True), parent]
    for member in tree:
        try:
            member.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(tree, timeout=10)


def kill(pid: int) -> None:
    """Ends the process `pid` at once, without a chance to clean up. On
    Windows it also ends the processes it started: an interpreter in a
    virtual environment is a launcher that runs the real one as its child,
    so `pid` may be the launcher's."""
    if not WINDOWS:
        os.kill(pid, SIGKILL)
        return
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    for member in [*parent.children(recursive=True), parent]:
        try:
            member.kill()
        except psutil.NoSuchProcess:
            pass


def is_or_runs_under(pid: int, launcher_pid: int) -> bool:
    """Whether `pid` is the process started as `launcher_pid`. On Windows, a
    virtual environment's interpreter is a launcher, and the process that
    runs the code is its child."""
    if pid == launcher_pid:
        return True
    try:
        return WINDOWS and psutil.Process(pid).ppid() == launcher_pid
    except psutil.NoSuchProcess:
        return False


needs_replicas = pytest.mark.skipif(
    WINDOWS,
    reason="An app starts its replicas with pass_fds, which Windows does not have",
)
