"""Check that this host's CPU can run the Polars runtime the miner loads.

Polars ships several builds of its Rust runtime, and the default one
(``polars-runtime-32``) needs AVX2 and friends. On a CPU without those features the
runtime dies on an illegal instruction - possibly *while it is being imported*, which is
how ``dronefly-miner build`` died on the ``atutuwej`` standby on 2027-01-02, after it had
downloaded ~31 GB of DWC-A archives. So the check runs before any download, and it
**never imports Polars in this process**: unless Polars is already loaded, a child
interpreter does the import and this process reads its exit status and the warning
Polars prints before it goes down.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import re
import subprocess  # nosec B404 - fixed argv: sys.executable and a constant snippet
import sys
from typing import Dict, List, Optional, Tuple

#: Environment variable Polars uses to bypass its own CPU check.
SKIP_ENV = "POLARS_SKIP_CPU_CHECK"

#: Installed packages that provide Polars' runtime, in the order Polars tries them.
RUNTIME_PACKAGES = (
    "_polars_runtime_compat",
    "_polars_runtime_64",
    "_polars_runtime_32",
)

#: Name prefix of a Polars runtime package once it is loaded in this process.
RUNTIME_PREFIX = "_polars_runtime_"

#: What the probe runs in the child: importing the runtime is the failing operation.
PROBE_CODE = "import polars"

#: Polars' wording when the loaded runtime wants CPU features this host lacks.
UNSUPPORTED_MARKER = "Missing required CPU features"

#: Where that warning lists the missing features, when it names them.
MISSING_LINE = r"required CPU features were not detected:\s*\n\s*(.+)"

PROBE_TIMEOUT = 120


class UnsupportedCPUError(RuntimeError):
    """The installed Polars runtime needs CPU features this host lacks."""


def _no_core_dumps() -> None:
    """Keep a crashing probe from leaving a core file (POSIX only)."""
    try:
        import resource
    except ImportError:  # pragma: no cover - non-POSIX
        return
    with contextlib.suppress(OSError, ValueError):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _features_from_text(text: str) -> Optional[List[str]]:
    """Missing CPU features named in Polars' warning, if the text carries it."""
    if UNSUPPORTED_MARKER not in text:
        return None
    match = re.search(MISSING_LINE, text)
    if not match:
        return []  # Polars says unsupported, but named no features
    return [feature.strip() for feature in match.group(1).split(",") if feature.strip()]


def _polars_loaded() -> bool:
    """Is Polars already imported here (so its runtime already runs in this process)?"""
    return "polars" in sys.modules


def _polars_installed() -> bool:
    """Is a Polars distribution installed in this interpreter's environment?"""
    try:
        return importlib.util.find_spec("polars") is not None
    except (ImportError, ValueError):  # pragma: no cover - odd sys.path states
        return False


def _probe_polars(code: str = PROBE_CODE) -> Tuple[Optional[bool], Optional[List[str]]]:
    """Import Polars in a child interpreter: (ok, features its warning named).

    (None, None) when the probe could not be run at all.
    """
    preexec = _no_core_dumps if os.name == "posix" else None
    try:
        done = subprocess.run(  # nosec B603 - argv is ours, never user input
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT,
            preexec_fn=preexec,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    if done.returncode == 0:
        return True, None
    return False, _features_from_text(done.stderr or "")


def _active_runtime() -> Optional[str]:
    """Name of the Polars runtime package loaded in this process, if any."""
    for name in list(sys.modules):
        if name.startswith(RUNTIME_PREFIX) and "." not in name:
            return name
    return None


def _required_features() -> Optional[List[str]]:
    """CPU features the loaded Polars runtime was built for (None if unknown)."""
    runtime = _active_runtime()
    if runtime is None:
        return None
    flags = getattr(sys.modules[runtime], "BUILD_FEATURE_FLAGS", None)
    if flags is None:
        return None
    required = []
    for flag in str(flags).split(","):
        if flag.startswith("-"):
            continue
        feature = flag.lstrip("+")
        if feature and feature != "ctr-static":  # not a CPU feature
            required.append(feature)
    return required


def _supported_features() -> Optional[Dict[str, bool]]:
    """CPU features this host has, as Polars reads them (None if unknown)."""
    try:
        from polars import _cpu_check
    except ImportError:
        return None
    reader = getattr(_cpu_check, "_read_cpu_flags", None)
    if reader is None:
        return None
    try:
        supported = reader()
    except Exception:  # e.g. no CPUID on this platform
        return None
    return supported or None


def _runtime_name() -> Optional[str]:
    """Which Polars runtime this environment would load, without importing it."""
    loaded = _active_runtime()
    if loaded is not None:
        return loaded
    for name in RUNTIME_PACKAGES:
        try:
            if importlib.util.find_spec(name) is not None:
                return name
        except (ImportError, ValueError):
            continue
    return None


def _polars_version() -> str:
    """The installed Polars version, from its package metadata (no import)."""
    try:
        from importlib.metadata import PackageNotFoundError
        from importlib.metadata import version
    except ImportError:  # pragma: no cover
        return "unknown"
    try:
        return version("polars")
    except PackageNotFoundError:
        return "unknown"


def missing_cpu_features() -> Optional[List[str]]:
    """CPU features the installed Polars runtime needs and this host lacks.

    Returns None when there is nothing to report: the CPU is supported, Polars is not
    installed, or it cannot be determined (an unknown Polars build must not fail a
    host that would work). An empty list means Polars reported a problem without
    naming the features.
    """
    if os.environ.get(SKIP_ENV):
        return None
    if _polars_loaded():
        # Its runtime is already running here, so it can be asked directly.
        required = _required_features()
        supported = _supported_features()
        if not required or not supported:
            return None
        return [feature for feature in required if not supported.get(feature)] or None
    if not _polars_installed():
        return None
    ok, named = _probe_polars()
    if ok is None or ok:
        return None
    return [] if named is None else named


def check_cpu_support() -> None:
    """Fail before downloading anything if Polars cannot run on this CPU."""
    missing = missing_cpu_features()
    if missing is None:
        return
    runtime = _runtime_name() or "polars runtime"
    features = ", ".join(missing) if missing else "not reported by Polars"
    raise UnsupportedCPUError(
        f"this CPU cannot run the installed Polars runtime "
        f"({runtime}, polars {_polars_version()}).\n"
        f"Missing CPU features: {features}\n"
        f"Polars would fail only after the build downloaded its archives, so the "
        f"build stops here.\n"
        f"Install the compatibility runtime instead (`polars[rtcompat]`), or build "
        f"the database on another host.\n"
        f"Set {SKIP_ENV}=1 to bypass this check."
    )
