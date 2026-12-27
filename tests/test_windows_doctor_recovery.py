"""Regression tests for isolated Windows repair failures."""

from pathlib import Path
from unittest.mock import patch

from tools import windows_doctor

FATAL_PIP = "Fatal Python error: _PyEval_EvalFrameDefault: Executing a cache."


def test_working_bootstrap_is_not_upgraded(tmp_path):
    """Preserve the installed pip, setuptools, and wheel when usable."""
    python = tmp_path / "python.exe"
    python.touch()
    with (
        patch.object(windows_doctor, "VENV_PYTHON", python),
        patch.object(
            windows_doctor, "run", side_effect=[(0, ""), (0, "installed")]
        ) as run,
    ):
        assert windows_doctor._install_dependencies([])
    assert run.call_count == 2
    assert run.call_args.args[0][-3:] == ["install", "-e", ".[train]"]
    assert not any("--upgrade" in call.args[0] for call in run.call_args_list)


def test_pip_fatal_error_retries_without_existing_bytecode(tmp_path):
    """Retry the reported CPython crash once with a fresh cache prefix."""
    python = tmp_path / "python.exe"
    with (
        patch.object(windows_doctor, "VENV_PYTHON", python),
        patch.object(
            windows_doctor, "run", side_effect=[(3, FATAL_PIP), (0, "installed")]
        ) as run,
    ):
        log = []
        assert windows_doctor._run_pip(["install", "wheel"], log, 120) == (
            0,
            "installed",
        )
    retry = run.call_args_list[1].args[0]
    assert retry[:3] == [str(python), "-B", "-X"]
    assert retry[3].startswith("pycache_prefix=")
    assert not Path(retry[3].partition("=")[2]).exists()
    assert retry[4:] == ["-m", "pip", "install", "wheel"]
    assert any(FATAL_PIP in line for line in log)


def test_failed_retry_is_bounded():
    """Do not repeatedly retry a persistent interpreter crash."""
    with patch.object(windows_doctor, "run", return_value=(3, FATAL_PIP)) as run:
        result = windows_doctor._run_pip(["index", "versions", "torch"], [], 120)
    assert result == (3, FATAL_PIP)
    assert run.call_count == 2


def test_normal_pip_error_is_not_retried():
    """Do not retry deterministic package-resolution failures."""
    with patch.object(windows_doctor, "run", return_value=(1, "No wheel")) as run:
        assert windows_doctor._run_pip(["install", "torch"], [], 120) == (1, "No wheel")
    assert run.call_count == 1


def test_dependency_failure_does_not_block_independent_repairs(tmp_path):
    """Attempt CUDA and native repair even if pip dependency setup fails."""
    python = tmp_path / "python.exe"
    python.touch()
    with (
        patch.object(windows_doctor, "VENV_PYTHON", python),
        patch.object(windows_doctor, "_repair_git_lfs"),
        patch.object(windows_doctor, "_repair_cpp_build_tools"),
        patch.object(windows_doctor, "_backup_broken_venv"),
        patch.object(windows_doctor, "_ensure_venv"),
        patch.object(windows_doctor, "_install_dependencies", return_value=False),
        patch.object(windows_doctor, "_repair_cuda_pytorch") as cuda,
        patch.object(windows_doctor, "_build_espeakbridge") as espeak,
        patch.object(windows_doctor, "_build_monotonic_align") as align,
        patch.object(windows_doctor, "run", side_effect=[(1, ""), (0, "")]),
    ):
        log = windows_doctor.repair()
    cuda.assert_called_once()
    espeak.assert_called_once()
    align.assert_not_called()
    assert any("Kontynuuję niezależne naprawy" in line for line in log)


def test_doctor_preserves_running_venv(tmp_path):
    """Do not try to move a venv from which the doctor is executing."""
    venv = tmp_path / ".venv"
    python = venv / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    with (
        patch.object(windows_doctor, "VENV", venv),
        patch.object(windows_doctor, "ROOT", tmp_path),
        patch.object(windows_doctor.sys, "executable", str(python)),
        patch.object(windows_doctor, "_venv_is_broken", return_value=True),
    ):
        log = []
        windows_doctor._backup_broken_venv(log)
    assert python.exists()
    assert any("systemowego Pythona" in line for line in log)
