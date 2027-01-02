"""Check that this host's CPU can run the Polars runtime the miner loads.

Polars ships several builds of its Rust runtime, and the default one
(``polars-runtime-32``) needs AVX2 and friends. On a CPU without those
features Polars only *warns* when it is imported, and then dies on an illegal
instruction part way through a build - which for ``dronefly-miner build`` is
after ~31 GB of DWC-A archives have been downloaded (an `atutuwej` standby
failed exactly that way on 2027-01-02). So the check runs before any download
and fails with what is missing and how to fix it.
"""

from __future__ import annotations

import os
import re
import sys
import warnings
from typing import Dict, List, Optional

#: Environment variable Polars uses to bypass its own CPU check.
SKIP_ENV = "POLARS_SKIP_CPU_CHECK"

#: Installed package that provides the runtime actually loaded, e.g.
#: ``_polars_runtime_32`` (or ``_polars_runtime_compat`` with ``polars[rtcompat]``).
RUNTIME_PREFIX = "_polars_runtime_"

#: Polars' wording when the loaded runtime wants CPU features this host lacks.
UNSUPPORTED_MARKER = "Missing required CPU features"

#: Where that warning lists the missing features, when it names them.
MISSING_LINE = r"required CPU features were not detected:\s*\n\s*(.+)"


class UnsupportedCPUError(RuntimeError):
    """The installed Polars runtime needs CPU features this host lacks."""


def _import_polars_warnings() -> Optional[List[str]]:
    """Import Polars, returning the warnings it emitted (None if Polars is absent)."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            import polars  # noqa: F401
        except ImportError:
            return None
    return [str(warning.message) for warning in caught]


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


def _warned_features(messages: List[str]) -> Optional[List[str]]:
    """Missing features named in a Polars import warning, if it warned."""
    for message in messages:
        if UNSUPPORTED_MARKER not in message:
            continue
        match = re.search(MISSING_LINE, message)
        if not match:
            return []  # Polars says unsupported, but named no features
        return [f.strip() for f in match.group(1).split(",") if f.strip()]
    return None


def missing_cpu_features() -> Optional[List[str]]:
    """CPU features the loaded Polars runtime needs and this host lacks.

    Returns None when there is nothing to report: the CPU is supported, or it
    cannot be determined (so an unknown Polars release never fails a build).
    An empty list means Polars reported a problem without naming the features.
    """
    if os.environ.get(SKIP_ENV):
        return None
    caught = _import_polars_warnings()
    if caught is None:
        return None
    required = _required_features()
    supported = _supported_features()
    if required and supported:
        missing = [feature for feature in required if not supported.get(feature)]
        return missing or None
    return _warned_features(caught)


def check_cpu_support() -> None:
    """Fail before downloading anything if Polars cannot run on this CPU."""
    missing = missing_cpu_features()
    if missing is None:
        return
    import polars

    runtime = _active_runtime() or "polars runtime"
    features = ", ".join(missing) if missing else "not reported by Polars"
    raise UnsupportedCPUError(
        f"this CPU cannot run the installed Polars runtime "
        f"({runtime}, polars {polars.__version__}).\n"
        f"Missing CPU features: {features}\n"
        f"Polars would fail only after the build downloaded its archives, so the "
        f"build stops here.\n"
        f"Install the compatibility runtime instead (`polars[rtcompat]`), or build "
        f"the database on another host.\n"
        f"Set {SKIP_ENV}=1 to bypass this check."
    )
