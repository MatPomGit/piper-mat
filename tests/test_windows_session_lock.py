"""Regresja blokady Windows i niezależny test rzeczywistej delegacji."""

import errno
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from scripts import session_lock


class WindowsSessionLockTests(unittest.TestCase):
    """Sprawdź izolację sesji podczas uruchamiania trenera."""

    def test_windows_lock_does_not_read_or_write_locked_byte(self):
        """Nie odczytuj ani nie zapisuj zajętego zakresu bajtów."""
        handle = MagicMock()
        handle.fileno.return_value = 42
        handle.read.side_effect = PermissionError(errno.EACCES, "locked byte")
        handle.write.side_effect = PermissionError(errno.EACCES, "locked byte")
        msvcrt = MagicMock(LK_NBLCK=2, LK_UNLCK=0)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(session_lock, "os", SimpleNamespace(name="nt")):
                with patch.dict(sys.modules, {"msvcrt": msvcrt}):
                    with patch.object(Path, "open") as opened:
                        opened.return_value.__enter__.return_value = handle
                        with session_lock.training_worker_lock(Path(directory)):
                            pass
                        msvcrt.locking.assert_has_calls(
                            [call(42, 2, 1), call(42, 0, 1)]
                        )
                        msvcrt.locking.reset_mock()
                        msvcrt.locking.side_effect = PermissionError(
                            errno.EACCES, "locked byte"
                        )
                        with self.assertRaisesRegex(
                            RuntimeError, "Nie można uzyskać blokady"
                        ):
                            with session_lock.training_worker_lock(Path(directory)):
                                self.fail("Drugi trener otrzymał blokadę")
                        msvcrt.locking.assert_called_once_with(42, 2, 1)
        handle.read.assert_not_called()
        handle.write.assert_not_called()

    def test_windows_venv_accepts_only_one_python_launcher(self):
        """Rozpoznaj venv i odrzuć obcy proces lub nieaktywny identyfikator."""
        processes = {100: (80, "python.exe"), 80: (50, "python.exe")}
        platform = SimpleNamespace(name="nt", getppid=lambda: 100)
        with patch.object(session_lock, "os", platform):
            with patch.object(sys, "prefix", "venv"):
                with patch.object(sys, "base_prefix", "base"):
                    with patch.object(sys, "executable", "python.exe"):
                        with patch.object(
                            session_lock, "_windows_process_parents",
                            return_value=processes,
                        ):
                            self.assertTrue(session_lock._is_delegating_parent("100"))
                            self.assertTrue(session_lock._is_delegating_parent("80"))
                            self.assertFalse(session_lock._is_delegating_parent("50"))
                            self.assertFalse(session_lock._is_delegating_parent("-1"))
                            processes[100] = (80, "powershell.exe")
                            self.assertFalse(session_lock._is_delegating_parent("80"))
                            processes[100] = (80, "python.exe")
                            del processes[80]
                            self.assertFalse(session_lock._is_delegating_parent("80"))

    def test_marker_without_active_lock_does_not_delegate(self):
        """Identyfikator nie wystarcza bez zajętej blokady systemowej."""
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            (state / ".train_sessions.lock").touch()
            environment = {
                session_lock.LOCK_PARENT_PID_ENV: str(os.getppid()),
                session_lock.LOCK_PARENT_DIR_ENV: str(state),
            }
            with patch.dict(os.environ, environment):
                self.assertIsNone(session_lock.delegated_lock_directory())

    def test_parent_delegation_and_competing_process(self):
        """Uruchom rzeczywisty podproces i sprawdź zachowanie blokad."""
        script = """
import sys
from pathlib import Path
from scripts.session_lock import (
    delegated_lock_directory, training_worker_lock, training_session_lock,
)
state = Path(sys.argv[1]).resolve()
import os
from scripts.session_lock import LOCK_PARENT_PID_ENV
delegated = delegated_lock_directory()
assert delegated == state, (
    f"delegated={delegated!r}, expected={state!r}, "
    f"pid={os.getpid()}, ppid={os.getppid()}, "
    f"owner={os.environ.get(LOCK_PARENT_PID_ENV)}, "
    f"venv={sys.prefix != sys.base_prefix}"
)
with training_worker_lock(state):
    try:
        with training_worker_lock(state):
            raise AssertionError("Drugi trener otrzymał blokadę")
    except RuntimeError as exc:
        assert "Nie można uzyskać blokady" in str(exc)
    try:
        with training_session_lock(state):
            raise AssertionError("Druga sesja otrzymała blokadę")
    except RuntimeError as exc:
        assert "Nie można uzyskać blokady" in str(exc)
"""
        root = Path(__file__).resolve().parents[1]
        for existing in (False, True):
            with self.subTest(existing=existing):
                with tempfile.TemporaryDirectory() as directory:
                    state = Path(directory).resolve()
                    if existing:
                        (state / ".train_sessions.lock").write_bytes(b"\0")
                    with session_lock.training_session_lock(state):
                        result = subprocess.run(
                            [sys.executable, "-c", script, str(state)],
                            cwd=root,
                            env=session_lock.locked_subprocess_environment(state),
                            capture_output=True,
                            text=True,
                            timeout=15,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        with self.assertRaisesRegex(
                            RuntimeError, "Nie można uzyskać blokady"
                        ):
                            with session_lock.training_session_lock(state):
                                self.fail("Druga sesja otrzymała blokadę")
                    with session_lock.training_session_lock(state):
                        pass


if __name__ == "__main__":
    unittest.main()
