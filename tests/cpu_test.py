"""Tests for the Polars CPU-support preflight in dronefly.miner.cpu."""

import pytest

from dronefly.miner import cpu


@pytest.fixture
def skip_env_unset(monkeypatch):
    monkeypatch.delenv(cpu.SKIP_ENV, raising=False)


def _polars_warning(features: str | None = "avx, avx2") -> str:
    """The RuntimeWarning message Polars emits when the CPU lacks features."""
    listed = (
        f"The following required CPU features were not detected:\n    {features}\n"
        if features
        else ""
    )
    return (
        f"{cpu.UNSUPPORTED_MARKER}.\n\n{listed}"
        "Continuing to use this version of Polars on this processor will likely "
        "result in a crash."
    )


def test_supported_cpu_is_no_problem(monkeypatch, skip_env_unset):
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: [])
    monkeypatch.setattr(cpu, "_required_features", lambda: ["avx", "avx2"])
    monkeypatch.setattr(cpu, "_supported_features", lambda: {"avx": True, "avx2": True})

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_missing_features_are_named(monkeypatch, skip_env_unset):
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: [_polars_warning()])
    monkeypatch.setattr(cpu, "_required_features", lambda: ["avx", "avx2", "fma"])
    monkeypatch.setattr(
        cpu, "_supported_features", lambda: {"avx": False, "avx2": False, "fma": True}
    )

    assert cpu.missing_cpu_features() == ["avx", "avx2"]
    with pytest.raises(cpu.UnsupportedCPUError) as excinfo:
        cpu.check_cpu_support()
    message = str(excinfo.value)
    assert "avx, avx2" in message
    assert "polars[rtcompat]" in message
    assert cpu.SKIP_ENV in message


def test_unknown_platform_is_not_a_failure(monkeypatch, skip_env_unset):
    """An unrecognizable Polars build must not fail a build that may be fine."""
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: [])
    monkeypatch.setattr(cpu, "_required_features", lambda: None)
    monkeypatch.setattr(cpu, "_supported_features", lambda: None)

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_skip_env_bypasses_the_check(monkeypatch):
    monkeypatch.setenv(cpu.SKIP_ENV, "1")
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: [_polars_warning()])
    monkeypatch.setattr(cpu, "_required_features", lambda: ["avx2"])
    monkeypatch.setattr(cpu, "_supported_features", lambda: {"avx2": False})

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_warning_alone_is_enough(monkeypatch, skip_env_unset):
    """If Polars' own warning fires, that is the signal even without internals."""
    monkeypatch.setattr(
        cpu, "_import_polars_warnings", lambda: [_polars_warning("avx2, fma")]
    )
    monkeypatch.setattr(cpu, "_required_features", lambda: None)
    monkeypatch.setattr(cpu, "_supported_features", lambda: None)

    assert cpu.missing_cpu_features() == ["avx2", "fma"]


def test_warning_without_named_features_still_fails(monkeypatch, skip_env_unset):
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: [_polars_warning(None)])
    monkeypatch.setattr(cpu, "_required_features", lambda: None)
    monkeypatch.setattr(cpu, "_supported_features", lambda: None)

    assert cpu.missing_cpu_features() == []
    with pytest.raises(cpu.UnsupportedCPUError) as excinfo:
        cpu.check_cpu_support()
    assert "not reported by Polars" in str(excinfo.value)


def test_missing_polars_is_not_a_failure(monkeypatch, skip_env_unset):
    monkeypatch.setattr(cpu, "_import_polars_warnings", lambda: None)

    assert cpu.missing_cpu_features() is None
    cpu.check_cpu_support()


def test_installed_polars_runtime_is_understood(skip_env_unset):
    """The real Polars internals this check reads still exist in the pinned set."""
    assert cpu._import_polars_warnings() is not None  # polars is a dependency
    if not cpu._supported_features():
        pytest.skip("CPU flags are not readable on this platform")
    required = cpu._required_features()
    assert isinstance(required, list)
    assert required, "the loaded Polars runtime should declare its CPU features"
