"""File isolation for the gateway process, enforced by the operating system.

The gateway faces the network and serves files, so a bug in one of its path
checks could hand out any file its user can read. `apply` confines the
process (and the helper processes it starts afterwards) to a fixed set of
paths: once it returns, opening anything else fails in the kernel, whatever
the Python code asked for.

Backends:
- Linux: Landlock (kernel 5.13+), called with `ctypes`. Its rules can only be
  tightened once applied, so the set of paths is fixed at launch.
- macOS: Seatbelt (`sandbox_init` with a generated profile).
- Elsewhere (Windows, or a Linux kernel without Landlock): a guard inside
  Python, not the operating system. An audit hook (`sys.addaudithook`) refuses
  the file opens Python code makes outside the same set of paths. It does not
  see what native code opens, does not reach the helper processes, and does
  not hold against code running in the gateway. It is reported as a
  Python-level guard, never as a sandbox that is on.

What neither backend restricts: looking a path up (`stat`, `access`,
`readlink`), so whether a file exists is still visible; and files opened
before `apply`.

Only the standard library is imported here: the app's process uses
`gateway_environment` too, and the gateway applies the sandbox early.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass, field
from typing import Any

SETTING = "GRADIO_GATEWAY_SANDBOX"


def mode() -> str:
    """How the gateway is isolated, from GRADIO_GATEWAY_SANDBOX: "auto" (the
    default: by the system where it can, else by the Python-level guard),
    "off", "strict" (the gateway refuses to start where the system cannot
    isolate it), "system" (by the system where it can, else not at all: the
    guard has a cost on every request), or "python" (the Python-level guard
    even where the system could do it)."""
    value = os.environ.get(SETTING, "auto").strip().lower()
    if value in ("off", "false", "0", "no"):
        return "off"
    if value in ("strict", "required"):
        return "strict"
    if value in ("system", "os"):
        return "system"
    if value == "python":
        return "python"
    return "auto"


@dataclass
class Policy:
    """The paths a sandboxed process may use; everything else is denied.
    Each is a file or a directory (with everything under it)."""

    # Read files and list directories
    read: list[str] = field(default_factory=list)
    # The same, and run programs or load libraries from them
    execute: list[str] = field(default_factory=list)
    # Read, and create, change and delete
    write: list[str] = field(default_factory=list)
    # Denied even inside the above. Only Seatbelt can express this.
    deny: list[str] = field(default_factory=list)
    # Directories whose own listing can be read, but not their files. Only
    # Seatbelt needs this: macOS reads the working directory to name it.
    listing: list[str] = field(default_factory=list)


@dataclass
class Status:
    enabled: bool
    backend: str | None = None
    # The backend's version when enabled; otherwise why the sandbox is off
    detail: str = ""
    # Paths of the policy that no rule could be made for: they did not exist
    missing: list[str] = field(default_factory=list)
    # Something the sandbox does not cover in this process
    warning: str | None = None
    # The folder the process keeps its temporary files in, if it was given one
    scratch: str | None = None

    @property
    def os_enforced(self) -> bool:
        return self.enabled and self.backend != "python"

    def describe(self) -> str:
        if not self.enabled:
            return f"off ({self.detail})" if self.detail else "off"
        if self.backend == "python":
            why = f": {self.detail}" if self.detail else ""
            return f"not enforced by the system (Python-level guard only{why})"
        name = {"landlock": "Landlock", "seatbelt": "Seatbelt"}.get(
            self.backend or "", self.backend or ""
        )
        return f"on ({name}{', ' + self.detail if self.detail else ''})"

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "os_enforced": self.os_enforced,
            "backend": self.backend,
            "detail": self.detail,
            "missing": list(self.missing),
            "warning": self.warning,
        }


def _unique(paths: list[str]) -> list[str]:
    """Absolute, symlink-free and without repeats: both backends match the
    real location of a file, not the name it was opened by."""
    seen: dict[str, None] = {}
    for path in paths:
        if path:
            seen.setdefault(os.path.realpath(path))
    return list(seen)


# ---------------------------------------------------------------------------
# Linux: Landlock
# ---------------------------------------------------------------------------

_SYS_CREATE_RULESET, _SYS_ADD_RULE, _SYS_RESTRICT_SELF = 444, 445, 446
_CREATE_RULESET_VERSION = 1
_RULE_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS = 38

FS_EXECUTE = 1 << 0
FS_WRITE_FILE = 1 << 1
FS_READ_FILE = 1 << 2
FS_READ_DIR = 1 << 3
FS_REMOVE_DIR = 1 << 4
FS_REMOVE_FILE = 1 << 5
FS_MAKE_CHAR = 1 << 6
FS_MAKE_DIR = 1 << 7
FS_MAKE_REG = 1 << 8
FS_MAKE_SOCK = 1 << 9
FS_MAKE_FIFO = 1 << 10
FS_MAKE_BLOCK = 1 << 11
FS_MAKE_SYM = 1 << 12
FS_REFER = 1 << 13  # ABI 2: rename or link into another directory
FS_TRUNCATE = 1 << 14  # ABI 3
FS_IOCTL_DEV = 1 << 15  # ABI 5

_ABI_1 = (1 << 13) - 1
_FILE_RIGHTS = FS_EXECUTE | FS_WRITE_FILE | FS_READ_FILE | FS_TRUNCATE | FS_IOCTL_DEV
_READ = FS_READ_FILE | FS_READ_DIR
_WRITE = (
    _READ
    | FS_WRITE_FILE
    | FS_REMOVE_DIR
    | FS_REMOVE_FILE
    | FS_MAKE_DIR
    | FS_MAKE_REG
    | FS_MAKE_SYM
    | FS_REFER
    | FS_TRUNCATE
    | FS_IOCTL_DEV
)


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def _libc() -> Any:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def handled_access(abi: int) -> int:
    """Every file access right that Landlock ABI `abi` can restrict. All of
    them are denied unless a rule allows them."""
    handled = _ABI_1
    if abi >= 2:
        handled |= FS_REFER
    if abi >= 3:
        handled |= FS_TRUNCATE
    if abi >= 5:
        handled |= FS_IOCTL_DEV
    return handled


def landlock_abi() -> tuple[int, str]:
    """The kernel's Landlock ABI version, or 0 and why it cannot be used."""
    if not sys.platform.startswith("linux"):
        return 0, "Landlock is Linux only"
    try:
        libc = _libc()
        abi = libc.syscall(
            _SYS_CREATE_RULESET, None, ctypes.c_size_t(0), _CREATE_RULESET_VERSION
        )
    except (OSError, AttributeError) as err:
        return 0, f"Landlock could not be called: {err}"
    if abi > 0:
        return int(abi), ""
    import errno

    code = ctypes.get_errno()
    if code == errno.ENOSYS:
        return 0, "this kernel has no Landlock (needs Linux 5.13 or later)"
    if code == errno.EOPNOTSUPP:
        return 0, "Landlock is turned off in this kernel"
    return 0, f"Landlock is not usable here ({os.strerror(code)})"


def _thread_count() -> int:
    try:
        return len(os.listdir("/proc/self/task"))
    except OSError:
        return 1


def _apply_landlock(policy: Policy) -> Status:
    abi, reason = landlock_abi()
    if not abi:
        return Status(False, None, reason)
    libc = _libc()
    handled = handled_access(abi)
    attr = ctypes.c_uint64(handled)
    ruleset = libc.syscall(
        _SYS_CREATE_RULESET, ctypes.byref(attr), ctypes.c_size_t(8), 0
    )
    if ruleset < 0:
        return Status(
            False,
            None,
            f"Landlock ruleset failed ({os.strerror(ctypes.get_errno())})",
        )
    missing: list[str] = []
    # Nothing is confined until the last call below succeeds, so a failure
    # before it leaves the process as it was
    failure = None
    try:
        for paths, access in (
            (policy.read, _READ),
            (policy.execute, _READ | FS_EXECUTE),
            (policy.write, _WRITE),
        ):
            for path in _unique(paths):
                try:
                    fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
                except OSError:
                    missing.append(path)
                    continue
                try:
                    allowed = access & handled
                    if not os.path.isdir(path):
                        allowed &= _FILE_RIGHTS
                    rule = _PathBeneath(allowed, fd)
                    if libc.syscall(
                        _SYS_ADD_RULE,
                        ruleset,
                        _RULE_PATH_BENEATH,
                        ctypes.byref(rule),
                        0,
                    ):
                        # A kind of file that rules cannot name
                        missing.append(path)
                finally:
                    os.close(fd)
        # Landlock confines the calling thread and the threads and processes
        # it starts from now on, not threads that are already running
        threads = _thread_count()
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0):
            failure = "no_new_privs failed"
        elif libc.syscall(_SYS_RESTRICT_SELF, ruleset, 0):
            failure = "Landlock could not be applied"
        if failure:
            failure += f" ({os.strerror(ctypes.get_errno())})"
    finally:
        os.close(ruleset)
    if failure:
        return Status(False, None, failure)
    return Status(
        True,
        "landlock",
        f"ABI {abi}",
        missing,
        f"{threads - 1} thread(s) that were already running are outside the sandbox"
        if threads > 1
        else None,
    )


# ---------------------------------------------------------------------------
# macOS: Seatbelt
# ---------------------------------------------------------------------------


def _quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _filters(paths: list[str]) -> str:
    """Seatbelt filters for `paths`: a directory with all it holds, or one
    file. A path that does not exist yet is taken to be a directory."""
    return " ".join(
        f"({'literal' if os.path.isfile(path) else 'subpath'} {_quote(path)})"
        for path in _unique(paths)
    )


def seatbelt_profile(policy: Policy) -> str:
    """Everything stays allowed except reading file contents, writing and
    running programs, which are denied outside the policy's paths. Later
    rules win, so the denied paths come last."""
    readable = policy.read + policy.execute + policy.write
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-read-data)",
        "(deny file-write*)",
        "(deny process-exec*)",
        # The root's listing, which path lookups and dyld read
        '(allow file-read-data (literal "/"))',
    ]
    if readable:
        lines.append(f"(allow file-read-data {_filters(readable)})")
    if policy.listing:
        listed = " ".join(f"(literal {_quote(p)})" for p in _unique(policy.listing))
        lines.append(f"(allow file-read-data {listed})")
    if policy.execute:
        lines.append(f"(allow process-exec* {_filters(policy.execute)})")
        lines.append(f"(allow file-map-executable {_filters(policy.execute)})")
    if policy.write:
        lines.append(f"(allow file-write* {_filters(policy.write)})")
    if policy.deny:
        lines.append(
            f"(deny file-read-data file-write* process-exec* {_filters(policy.deny)})"
        )
    return "\n".join(lines)


def _apply_seatbelt(policy: Policy) -> Status:
    try:
        lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        sandbox_init = lib.sandbox_init
        sandbox_free_error = lib.sandbox_free_error
    except (OSError, AttributeError) as err:
        return Status(False, None, f"Seatbelt could not be loaded: {err}")
    sandbox_init.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint64,
        ctypes.POINTER(ctypes.c_char_p),
    ]
    sandbox_init.restype = ctypes.c_int
    error = ctypes.c_char_p()
    profile = seatbelt_profile(policy).encode()
    if sandbox_init(profile, 0, ctypes.byref(error)) != 0:
        message = (error.value or b"unknown error").decode(errors="replace")
        sandbox_free_error.argtypes = [ctypes.c_char_p]
        sandbox_free_error(error)
        # A process that is sandboxed already cannot be sandboxed again
        return Status(False, None, f"Seatbelt refused the profile ({message.strip()})")
    # A profile names paths, so one that does not exist yet is covered too
    return Status(True, "seatbelt")


# ---------------------------------------------------------------------------
# Anywhere: a guard inside Python
# ---------------------------------------------------------------------------

_WRITE_FLAGS = (
    os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_EXCL
)
# Audit events that change the path they name, and those that list it
_CHANGE_EVENTS = frozenset(
    {
        "os.remove",
        "os.rmdir",
        "os.mkdir",
        "os.rename",
        "os.link",
        "os.symlink",
        "os.truncate",
        "os.chmod",
        "os.chown",
        "os.utime",
        "shutil.rmtree",
    }
)
_LIST_EVENTS = frozenset({"os.listdir", "os.scandir"})


class PythonGuard:
    """The policy as a Python audit hook. It refuses, with PermissionError,
    the file operations of Python code outside the policy's paths: `open`
    (and so `pathlib`, `shutil` copies and the file responses of the web
    framework), listing a directory, and creating, renaming and deleting.

    A path is judged by where it really is, so a symlink out of an allowed
    directory is refused. What it cannot see: files that native code or
    `ctypes` opens, and anything a child process does. An audit hook cannot be
    removed, but code running in the process can work around it."""

    def __init__(self, policy: Policy):
        fold = os.path.normcase
        self.read = tuple(
            fold(p) for p in _unique(policy.read + policy.execute + policy.write)
        )
        self.write = tuple(fold(p) for p in _unique(policy.write))
        self.deny = tuple(fold(p) for p in _unique(policy.deny))
        self.listing = frozenset(fold(p) for p in _unique(policy.listing))
        self.devnull = fold(os.path.realpath(os.devnull))

    @staticmethod
    def _within(path: str, roots: tuple[str, ...]) -> bool:
        return any(
            path == root or path.startswith(root.rstrip(os.sep) + os.sep)
            for root in roots
        )

    def allows(self, path: Any, write: bool, listing: bool = False) -> bool:
        if isinstance(path, int):
            # A file descriptor: what it names was checked when it was opened
            return True
        try:
            real = os.path.normcase(os.path.realpath(os.fsdecode(path)))
        except (TypeError, ValueError, OSError):
            return False
        if real == self.devnull:
            return True
        if self._within(real, self.deny):
            return False
        if listing and real in self.listing:
            return True
        return self._within(real, self.write if write else self.read)

    def __call__(self, event: str, args: tuple) -> None:
        if event == "open":
            path, mode, flags = args[0], args[1], args[2]
            if mode is not None:
                write = any(c in str(mode) for c in "wax+")
            else:
                write = bool((flags or 0) & _WRITE_FLAGS)
            if not self.allows(path, write):
                self._refuse(path)
        elif event in _LIST_EVENTS:
            if args and args[0] is not None and not self.allows(args[0], False, True):
                self._refuse(args[0])
        elif event in _CHANGE_EVENTS:
            # The first argument, and for a rename or link the second too
            targets = args[:2] if event in ("os.rename", "os.link") else args[:1]
            if event == "os.symlink":
                targets = args[1:2]
            for target in targets:
                if target is not None and not self.allows(target, True):
                    self._refuse(target)
        elif event == "subprocess.Popen":
            # Nothing that was uploaded or written by the process is run
            executable = args[0]
            if executable is None and len(args) > 1 and args[1]:
                # Windows names the program in the command line only
                command = args[1]
                if isinstance(command, (str, bytes)):
                    import shlex

                    try:
                        command = shlex.split(os.fsdecode(command), posix=False)
                    except ValueError:
                        command = []
                executable = str(command[0]).strip('"') if command else None
            if executable and os.path.isabs(os.fsdecode(executable)):
                real = os.path.normcase(os.path.realpath(os.fsdecode(executable)))
                if self._within(real, self.write):
                    self._refuse(executable)

    @staticmethod
    def _refuse(path: Any) -> None:
        import errno

        raise PermissionError(
            errno.EACCES, "Outside the gateway's file sandbox", str(path)
        )


def _apply_python(policy: Policy, reason: str) -> Status:
    guard = PythonGuard(policy)
    watched = _CHANGE_EVENTS | _LIST_EVENTS | {"open", "subprocess.Popen"}

    # Python calls the hook for every audit event, which a request raises by
    # the thousand (`id()` is one), so all it does for the others is one
    # set lookup
    def hook(event: str, args: tuple, watched=watched, guard=guard) -> None:
        if event in watched:
            guard(event, args)

    sys.addaudithook(hook)
    return Status(True, "python", reason)


def os_backend() -> tuple[str | None, str]:
    """The backend with which the system itself can confine this process, or
    None and why there is none."""
    if sys.platform.startswith("linux"):
        abi, reason = landlock_abi()
        return ("landlock", f"ABI {abi}") if abi else (None, reason)
    if sys.platform == "darwin":
        return "seatbelt", ""
    return None, f"no system sandbox on {sys.platform}"


def backend(python_only: bool = False) -> tuple[str, str]:
    """The backend `apply` would use here: the system's, or else the guard
    inside Python, with why the system's is not used."""
    name, detail = os_backend()
    if python_only:
        return "python", f"{SETTING}=python"
    return (name, detail) if name else ("python", detail)


def apply(policy: Policy, python_only: bool = False, guard: bool = True) -> Status:
    """Confines this process to `policy`, for good, and returns what was
    done. Where the system cannot do it (or `python_only`), the guard inside
    Python is installed instead, and the status says that the system does not
    enforce it. Without `guard`, nothing is done there."""
    name, detail = backend(python_only)
    if not guard and not python_only:
        os_name, reason = os_backend()
        if os_name is None:
            return Status(False, None, reason)
    if name == "landlock":
        status = _apply_landlock(policy)
    elif name == "seatbelt":
        status = _apply_seatbelt(policy)
    else:
        return _apply_python(policy, detail)
    if not status.enabled and guard:
        # The system refused: better the guard than nothing
        return _apply_python(policy, status.detail)
    return status


# ---------------------------------------------------------------------------
# What a Python process needs to keep running
# ---------------------------------------------------------------------------


def _install_directory(path: str) -> bool:
    return os.path.basename(path.rstrip(os.sep)) in ("site-packages", "dist-packages")


def python_paths() -> list[str]:
    """Where this interpreter and the modules it has imported live, so that
    imports made later still work: the Python install, its package
    directories, and the directory of each imported package that lives
    elsewhere (an editable install). Not the other entries of `sys.path`: the
    app's own directory is one of them."""
    import sysconfig

    paths = [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix]
    paths += [p for p in sysconfig.get_paths().values() if p]
    paths += [p for p in sys.path if p and _install_directory(p)]
    paths.append(os.path.dirname(os.path.realpath(sys.executable)))
    roots = _unique(paths)
    for name, module in list(sys.modules.items()):
        if "." in name:
            continue
        file = getattr(module, "__file__", None)
        if not file:
            continue
        file = os.path.realpath(file)
        if any(file.startswith(root + os.sep) for root in roots):
            continue
        is_package = os.path.basename(file).startswith("__init__.")
        paths.append(os.path.dirname(file) if is_package else file)
    return _unique(paths)


def program_paths(*programs: str | None) -> list[str]:
    """The install directory of each program the process will run."""
    paths = []
    for program in programs:
        if not program:
            continue
        real = os.path.realpath(program)
        directory = os.path.dirname(real)
        if os.path.basename(directory) in ("bin", "sbin"):
            directory = os.path.dirname(directory)
        # A program right under the root or the home folder gets no directory
        if directory in (os.sep, os.path.expanduser("~")):
            paths.append(real)
        else:
            paths.append(directory)
    return paths


def system_paths() -> Policy:
    """What any program needs from the system: its libraries and programs,
    name resolution, certificates and time zones, and a few devices."""
    policy = Policy()
    if sys.platform == "win32":
        # Only the guard inside Python runs here, and native code (DLLs,
        # certificates, name resolution) is outside it anyway
        policy.read.append(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        return policy
    if sys.platform == "darwin":
        policy.execute += [
            "/usr",
            "/bin",
            "/sbin",
            "/System",
            "/Library",
            "/opt/homebrew",
            "/opt/local",
            "/private/var/db/dyld",
        ]
        policy.read += [
            "/private/etc/ssl",
            "/private/etc/hosts",
            "/private/etc/resolv.conf",
            "/private/etc/localtime",
            "/private/etc/services",
            "/private/etc/protocols",
            "/private/var/db/timezone",
            "/private/var/run/resolv.conf",
            "/dev",
        ]
        policy.write += ["/dev/null", "/dev/tty", "/dev/dtracehelper"]
        return policy
    policy.execute += [
        "/usr",
        "/lib",
        "/lib32",
        "/lib64",
        "/libx32",
        "/bin",
        "/sbin",
        "/nix/store",
        "/home/linuxbrew/.linuxbrew",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        "/etc/alternatives",
    ]
    policy.execute += [
        p for p in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep) if p
    ]
    policy.read += [
        "/etc/ssl",
        "/etc/pki",
        "/etc/ca-certificates",
        "/etc/ca-certificates.conf",
        "/etc/resolv.conf",
        "/etc/hosts",
        "/etc/host.conf",
        "/etc/nsswitch.conf",
        "/etc/gai.conf",
        "/etc/services",
        "/etc/protocols",
        "/etc/localtime",
        "/etc/timezone",
        "/etc/mime.types",
        "/etc/os-release",
        "/proc/self",
        "/proc/meminfo",
        "/proc/cpuinfo",
        "/proc/stat",
        "/proc/loadavg",
        "/proc/uptime",
        "/proc/version",
        "/proc/filesystems",
        "/proc/sys",
        "/sys/devices/system/cpu",
        "/sys/fs/cgroup",
        "/sys/kernel/mm/transparent_hugepage",
        "/dev/urandom",
        "/dev/random",
        "/dev/zero",
    ]
    policy.write += ["/dev/null", "/dev/tty", "/dev/full"]
    return policy


# ---------------------------------------------------------------------------
# The gateway's environment
# ---------------------------------------------------------------------------

# Variables the gateway and the programs it starts read. Everything else in
# the app's environment (its tokens and keys) stays in the app's process.
ENVIRONMENT_NAMES = frozenset(
    {
        # The system
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LANGUAGE",
        "TZ",
        "TERM",
        "COLORTERM",
        "NO_COLOR",
        "FORCE_COLOR",
        "TMPDIR",
        "TEMP",
        "TMP",
        "LD_LIBRARY_PATH",
        "LD_PRELOAD",
        "DYLD_LIBRARY_PATH",
        "DYLD_FALLBACK_LIBRARY_PATH",
        "DYLD_FRAMEWORK_PATH",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_RUNTIME_DIR",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "BROWSER",
        "SSH_CONNECTION",
        "SSH_TTY",
        "CI",
        # Windows
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "USERPROFILE",
        "USERNAME",
        "USERDOMAIN",
        "COMPUTERNAME",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
        "COMMONPROGRAMW6432",
        "PUBLIC",
        "ALLUSERSPROFILE",
        "OS",
        "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE",
        "PROCESSOR_ARCHITEW6432",
        "PROCESSOR_IDENTIFIER",
        "PROCESSOR_LEVEL",
        "PROCESSOR_REVISION",
        # Python
        "VIRTUAL_ENV",
        "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV",
        # The network
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "NODE_EXTRA_CA_CERTS",
        "NODE_OPTIONS",
        "FORWARDED_ALLOW_IPS",
        # Where Gradio runs
        "SYSTEM",
        "KAGGLE_KERNEL_RUN_TYPE",
        "CUDA_VISIBLE_DEVICES",
        "NVIDIA_VISIBLE_DEVICES",
        # The Hugging Face Hub: where and how, never a token
        "HF_HOME",
        "HF_ENDPOINT",
        "HF_HUB_CACHE",
        "HF_HUB_OFFLINE",
        "HF_HUB_DISABLE_TELEMETRY",
        "HF_HUB_DISABLE_XET",
    }
)
# GRADIO_* are Gradio's settings; SPACE_* and SPACES_* describe the Space
ENVIRONMENT_PREFIXES = ("GRADIO_", "SPACE_", "SPACES_", "PYTHON", "LC_")
# What the gateway's OAuth routes read, passed only to an app that uses OAuth
OAUTH_NAMES = (
    "OAUTH_CLIENT_ID",
    "OAUTH_CLIENT_SECRET",
    "OAUTH_SCOPES",
    "OPENID_PROVIDER_URL",
)
# Off a Space, "Sign in with Hugging Face" logs in as the developer
LOCAL_OAUTH_NAMES = ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_TOKEN_PATH")
EXTRA_ENVIRONMENT = "GRADIO_GATEWAY_ENV"
# NumPy's math libraries start a pool of threads when they are imported. The
# gateway does no math, and Landlock does not confine a thread that is already
# running when it is applied, so the gateway is told not to start them.
SINGLE_THREAD_NAMES = (
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OMP_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def gateway_environment(
    env: dict[str, str] | None = None, oauth: bool = False
) -> dict[str, str]:
    """The part of the app's environment that the gateway process gets: the
    variables Gradio, Python and the system read, and those named in
    GRADIO_GATEWAY_ENV (comma separated), for a gateway router or middleware
    that reads its own. With the sandbox off, all of it, as before."""
    env = dict(os.environ if env is None else env)
    if mode() == "off":
        return env
    names = set(ENVIRONMENT_NAMES)
    names.update(
        name.strip().upper()
        for name in env.get(EXTRA_ENVIRONMENT, "").split(",")
        if name.strip()
    )
    if oauth:
        names.update(OAUTH_NAMES)
        if not env.get("SPACE_ID"):
            names.update(LOCAL_OAUTH_NAMES)
    kept = {
        name: value
        for name, value in env.items()
        if name.upper() in names or name.upper().startswith(ENVIRONMENT_PREFIXES)
    }
    for name in SINGLE_THREAD_NAMES:
        kept.setdefault(name, "1")
    return kept
