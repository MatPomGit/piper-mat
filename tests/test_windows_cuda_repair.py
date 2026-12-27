"""Regression tests for the Windows CUDA repair."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import windows_doctor

INDEX = "Available versions: 2.14.1+cu126, 2.9.1+cu126, 2.6.0+cu126"


class TestCudaRepair(unittest.TestCase):
    """Verify version selection without downloading Torch."""

    def test_select_latest_compatible(self):
        """Use a compatible CUDA wheel when the CPU version is newer."""
        self.assertEqual(
            windows_doctor._select_cuda_version(INDEX, "2.16.0+cpu"),
            "2.14.1+cu126",
        )

    def test_prefer_same_version(self):
        """Do not upgrade unexpectedly when the same version exists."""
        self.assertEqual(
            windows_doctor._select_cuda_version(INDEX, "2.9.1+cpu"),
            "2.9.1+cu126",
        )

    def test_ignore_wrong_cuda_and_newer_versions(self):
        """Reject CPU wheels, other CUDA variants, and newer versions."""
        index = "Available versions: 2.14.1+cu126, 2.6.0+cpu, 2.6.0+cu128"
        self.assertIsNone(windows_doctor._select_cuda_version(index, "2.6.0+cpu"))

    def test_repair_installs_selected_wheel(self):
        """Resolve the reported 2.16 CPU case before installing."""
        with tempfile.TemporaryDirectory() as temp_dir:
            python = Path(temp_dir) / "python.exe"
            python.touch()
            with (
                patch.object(windows_doctor, "VENV_PYTHON", python),
                patch.object(windows_doctor, "nvidia_gpu_details", return_value="GPU"),
                patch.object(
                    windows_doctor,
                    "run",
                    side_effect=[
                        (0, "2.16.0+cpu\nNone\nFalse"),
                        (0, INDEX),
                        (0, "installed"),
                        (0, "2.14.1+cu126\n12.6\nTrue\nGPU"),
                    ],
                ) as run,
            ):
                log = []
                windows_doctor._repair_cuda_pytorch(log)

            self.assertIn("torch==2.14.1+cu126", run.call_args_list[2].args[0])
            self.assertTrue(any("CUDA PyTorch działa" in line for line in log))

    def test_no_candidate_does_not_install(self):
        """Preserve the current environment if no matching wheel exists."""
        with tempfile.TemporaryDirectory() as temp_dir:
            python = Path(temp_dir) / "python.exe"
            python.touch()
            with (
                patch.object(windows_doctor, "VENV_PYTHON", python),
                patch.object(windows_doctor, "nvidia_gpu_details", return_value="GPU"),
                patch.object(
                    windows_doctor,
                    "run",
                    side_effect=[(0, "2.5.0+cpu\nNone\nFalse"), (0, INDEX)],
                ) as run,
            ):
                log = []
                windows_doctor._repair_cuda_pytorch(log)

            self.assertEqual(run.call_count, 2)
            self.assertTrue(any("Nie zmieniono" in line for line in log))

    def test_existing_cuda_install_is_not_replaced(self):
        """A CUDA build with unavailable GPU needs driver diagnostics."""
        with tempfile.TemporaryDirectory() as temp_dir:
            python = Path(temp_dir) / "python.exe"
            python.touch()
            with (
                patch.object(windows_doctor, "VENV_PYTHON", python),
                patch.object(windows_doctor, "nvidia_gpu_details", return_value="GPU"),
                patch.object(
                    windows_doctor,
                    "run",
                    return_value=(0, "2.14.1+cu126\n12.6\nFalse"),
                ) as run,
            ):
                log = []
                windows_doctor._repair_cuda_pytorch(log)

            self.assertEqual(run.call_count, 1)
            self.assertTrue(any("sterownik NVIDIA" in line for line in log))
