"""Regresja blokady Windows i niezależny test rzeczywistej delegacji."""

import errno
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from scripts import session_lock


class WindowsSessionLockTests(unittest.TestCase):
    def test_windows_lock_does_not_read_or_write_locked_byte(self):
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
                        msvcrt.locking.assert_has_calls([call(42, 2, 1), call(42, 0, 1)])
                        msvcrt.locking.reset_mock()
                        msvcrt.locking.side_effect = PermissionError(
                            errno.EACCES, "locked byte"
                        )
                        with self.assertRaisesRegex(RuntimeError, "Nie można uzyskać blokady"):
                            with session_lock.training_worker_lock(Path(directory)):
                                self.fail("Drugi trener otrzymał blokadę")
                        msvcrt.locking.assert_called_once_with(42, 2, 1)
        handle.read.assert_not_called()
        handle.write.assert_not_called()

    def test_parent_delegation_and_competing_process(self):
        script = """
import sys
from pathlib import Path
from scripts.session_lock import delegated_lock_directory, training_worker_lock
state = Path(sys.argv[1]).resolve()
assert delegated_lock_directory() == state
with training_worker_lock(state):
    pass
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
                        with self.assertRaisesRegex(RuntimeError, "Nie można uzyskać blokady"):
                            with session_lock.training_session_lock(state):
                                self.fail("Druga sesja otrzymała blokadę")
                    with session_lock.training_session_lock(state):
                        pass


if __name__ == "__main__":
    unittest.main()
