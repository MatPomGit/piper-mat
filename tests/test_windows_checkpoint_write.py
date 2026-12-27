"""Regresja trwałego zapisu checkpointu i raportowania błędów treningu."""

import builtins
import errno
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import piper_train_compat, session_lock


class WindowsCheckpointWriteTests(unittest.TestCase):
    """Sprawdź publikowanie plików oraz propagację błędów wejścia i wyjścia."""

    def test_training_io_error_is_not_reported_as_lock_error(self):
        """Wyjątek trenera zachowuje traceback, a blokady są zwalniane."""
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state"
            config = Path(directory) / "config.json"
            config.write_text(
                json.dumps({"training": {"sessions": {"state_dir": str(state)}}}),
                encoding="utf-8",
            )
            for delegated in (False, True):
                with self.subTest(delegated=delegated):
                    stderr = io.StringIO()
                    with patch.object(
                        sys, "argv",
                        ["piper_train_compat.py", "fit", "--piper-mat-config", str(config)],
                    ), patch.object(
                        piper_train_compat, "delegated_lock_directory",
                        return_value=state if delegated else None,
                    ), patch.object(
                        piper_train_compat, "_run_compatible_training",
                        side_effect=OSError(errno.EBADF, "checkpoint test"),
                    ), redirect_stderr(stderr):
                        with self.assertRaisesRegex(OSError, "checkpoint test"):
                            piper_train_compat.main()
                    self.assertNotIn("blokady treningu", stderr.getvalue())
                    with session_lock.training_session_lock(state):
                        pass

    def test_atomic_checkpoint_uses_writable_handle(self):
        """Synchronizuj właściwy plik, nie skracaj go i zachowaj poprzedni stan."""
        try:
            from piper.train import __main__ as training
        except ModuleNotFoundError as exc:
            self.skipTest(f"Brak zależności treningowych: {exc}")

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "last.ckpt"
            previous = b"PREVIOUS CHECKPOINT"
            payload = b"COMPLETE CHECKPOINT"
            target.write_bytes(previous)
            strategy = SimpleNamespace(
                broadcast=lambda path: path,
                barrier=lambda name: None,
            )
            trainer = SimpleNamespace(
                is_global_zero=True,
                strategy=strategy,
                save_checkpoint=lambda path, _: Path(path).write_bytes(payload),
                global_step=1,
                loggers=[],
            )
            callback = training.AtomicModelCheckpoint(save_last=True)
            real_fsync = os.fsync
            synchronized = []

            def checked_open(path, mode):
                """Symuluj wymaganie prawa zapisu dla Windows FlushFileBuffers."""
                stream = builtins.open(path, mode)
                if not stream.writable():
                    stream.close()
                    raise OSError(errno.EBADF, "read-only handle")
                self.assertEqual(target.read_bytes(), previous)
                synchronized.append(Path(path))
                return stream

            with patch.object(training, "open", checked_open, create=True):
                with patch.object(training.os, "fsync", wraps=real_fsync) as sync:
                    callback._save_checkpoint(trainer, str(target))
                    sync.assert_called_once()
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(len(synchronized), 1)
            self.assertFalse(synchronized[0].exists())

            with patch.object(
                training.os, "fsync", side_effect=OSError(errno.EIO, "sync failed"),
            ):
                with self.assertRaisesRegex(OSError, "sync failed"):
                    callback._save_checkpoint(trainer, str(target))
            self.assertEqual(target.read_bytes(), payload)
            self.assertFalse(list(target.parent.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
