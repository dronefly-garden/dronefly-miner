"""Tests for the Polars CPU-support preflight in dronefly.miner.cpu."""

import sys

import pytest

from dronefly.miner import cpu


@pytest.fixture
def skip_env_unset(monkeypatch):
    monkeypatch.delenv(cpu.SKIP_ENV, raising=False)


@pytest.fixture
def probe_path(monkeypatch):
    """Force the child-process path: Polars is installed but not loaded here."""
    monkeypatch.setattr(cpu, "_polars_loaded", lambda: False)
    monkeypatch.setattr(cpu, "_polars_installed", lambda: True)


POLARS_WARNING = (
    "RuntimeWarning: Missing required CPU features.\n\n"
    "The following required CPU features were not detected:\n"
    "    avx, avx2, fma, bmi1, bmi2, lzcnt, pclmulqdq, movbe\n"
    "Continuing to use this version of Polars on this processor will likely "
    "result in a crash.\n"
)


def test_features_are_parsed_from_polars_warning():
    assert cpu._features_from_text(POLARS_WARNING) == [
        "avx",
        "avx2",
        "fma",
        "bmi1",
        "bmi2",
        "lzcnt",
        "pclmulqdq",
        "movbe",
    ]
    assert cpu._features_from_text("Missing required CPU features.\n") == []
    assert cpu._features_from_text("all good here") is None


def test_supported_cpu_is_no_problem(monkeypatch, skip_env_unset, probe_path):
    monkeypatch.setattr(cpu, "_probe_polars", lambda code=cpu.PROBE_CODE: (True, None))

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_failed_probe_names_the_missing_features(
    monkeypatch, skip_env_unset, probe_path
):
    monkeypatch.setattr(
        cpu, "_probe_polars", lambda code=cpu.PROBE_CODE: (False, ["avx", "avx2"])
    )

    assert cpu.missing_cpu_features() == ["avx", "avx2"]
    with pytest.raises(cpu.UnsupportedCPUError) as excinfo:
        cpu.check_cpu_support()
    message = str(excinfo.value)
    assert "avx, avx2" in message
    assert "polars[rtcompat]" in message
    assert cpu.SKIP_ENV in message
    assert "polars " in message  # the version, from metadata - not an import


def test_failed_probe_without_named_features_still_fails(
    monkeypatch, skip_env_unset, probe_path
):
    monkeypatch.setattr(cpu, "_probe_polars", lambda code=cpu.PROBE_CODE: (False, None))

    assert cpu.missing_cpu_features() == []
    with pytest.raises(cpu.UnsupportedCPUError) as excinfo:
        cpu.check_cpu_support()
    assert "not reported by Polars" in str(excinfo.value)


def test_unusable_probe_is_not_a_failure(monkeypatch, skip_env_unset, probe_path):
    """If the probe cannot be run at all, do not fail a host that may be fine."""
    monkeypatch.setattr(cpu, "_probe_polars", lambda code=cpu.PROBE_CODE: (None, None))

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_missing_polars_is_not_a_failure(monkeypatch, skip_env_unset):
    monkeypatch.setattr(cpu, "_polars_loaded", lambda: False)
    monkeypatch.setattr(cpu, "_polars_installed", lambda: False)

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_skip_env_bypasses_the_check(monkeypatch, probe_path):
    monkeypatch.setenv(cpu.SKIP_ENV, "1")
    monkeypatch.setattr(
        cpu, "_probe_polars", lambda code=cpu.PROBE_CODE: (False, ["avx2"])
    )

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_loaded_polars_is_checked_in_process(monkeypatch, skip_env_unset):
    """When Polars is already running here, its own flags are read instead."""
    monkeypatch.setattr(cpu, "_polars_loaded", lambda: True)
    monkeypatch.setattr(cpu, "_required_features", lambda: ["avx", "avx2"])
    monkeypatch.setattr(cpu, "_supported_features", lambda: {"avx": True, "avx2": True})
    assert cpu.missing_cpu_features() is None

    monkeypatch.setattr(
        cpu, "_supported_features", lambda: {"avx": False, "avx2": True}
    )
    assert cpu.missing_cpu_features() == ["avx"]


def test_loaded_polars_without_readable_flags_is_not_a_failure(
    monkeypatch, skip_env_unset
):
    monkeypatch.setattr(cpu, "_polars_loaded", lambda: True)
    monkeypatch.setattr(cpu, "_required_features", lambda: None)
    monkeypatch.setattr(cpu, "_supported_features", lambda: None)

    assert cpu.missing_cpu_features() is None


def test_probe_runs_polars_in_a_child_and_never_here(skip_env_unset):
    """Polars must not be imported into this process: its import can crash a host."""
    if "polars" in sys.modules:
        pytest.skip("Polars is already loaded in this test process")
    if cpu.importlib.util.find_spec("polars") is None:
        pytest.skip("Polars is not installed here")

    ok, named = cpu._probe_polars()
    assert ok is True  # this development host can run the runtime
    assert named is None
    cpu.check_cpu_support()
    assert "polars" not in sys.modules


def test_probe_reads_the_warning_from_a_failing_child():
    code = (
        "import sys\n"
        "sys.stderr.write('RuntimeWarning: Missing required CPU features.\\n\\n'\n"
        "'The following required CPU features were not detected:\\n'\n"
        "'    avx, avx2\\n')\n"
        "sys.exit(1)\n"
    )
    ok, named = cpu._probe_polars(code)
    assert ok is False
    assert named == ["avx", "avx2"]


def test_probe_of_a_child_without_the_warning_gives_no_names():
    ok, named = cpu._probe_polars(
        "import sys; sys.stderr.write('boom\\n'); sys.exit(3)"
    )
    assert ok is False
    assert named is None
