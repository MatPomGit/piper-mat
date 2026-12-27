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

    def test_optional_mos_skips_only_missing_metric(self):
        """Sprawdź wspólny punkt zapisu rankingu bez i z metryką MOS."""
        try:
            from piper.train import __main__ as training
        except ModuleNotFoundError as exc:
            self.skipTest(f"Brak zależności treningowych: {exc}")

        callback = training.OptionalMetricCheckpoint(monitor="val_mos", mode="max")
        trainer = object()
        with patch.object(
            training.AtomicModelCheckpoint, "_save_topk_checkpoint"
        ) as base_save:
            callback._save_topk_checkpoint(trainer, {"val_mel": 1.0})
            base_save.assert_not_called()
            available = {"val_mel": 1.0, "val_mos": 3.5}
            callback._save_topk_checkpoint(trainer, available)
            base_save.assert_called_once_with(trainer, available)

    def test_cpu_training_saves_checkpoints_with_optional_mos(self):
        """Wykonaj pełną epokę na CPU dla obu ścieżek zapisu Lightning."""
        try:
            import lightning
            import torch
            from torch.utils.data import DataLoader, TensorDataset
            from piper.train import __main__ as training
        except ModuleNotFoundError as exc:
            self.skipTest(f"Brak zależności treningowych: {exc}")

        class TinyModel(lightning.LightningModule):
            """Minimalny model z obowiązkową i opcjonalną metryką."""

            def __init__(self, with_mos):
                super().__init__()
                self.weight = torch.nn.Parameter(torch.ones(()))
                self.with_mos = with_mos

            def training_step(self, batch, batch_idx):
                return self.weight.square()

            def validation_step(self, batch, batch_idx):
                self.log("val_mel", self.weight.detach())
                if self.with_mos:
                    self.log("val_mos", self.weight.detach())

            def configure_optimizers(self):
                return torch.optim.SGD(self.parameters(), lr=0.1)

        for save_on_train_end in (True, False):
            for with_mos in (False, True):
                with self.subTest(
                    save_on_train_end=save_on_train_end, with_mos=with_mos
                ), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    mel = training.AtomicModelCheckpoint(
                        dirpath=root,
                        monitor="val_mel",
                        mode="min",
                        save_last=True,
                        save_top_k=1,
                        filename="best_mel",
                        save_on_train_epoch_end=save_on_train_end,
                    )
                    mos = training.OptionalMetricCheckpoint(
                        dirpath=root,
                        monitor="val_mos",
                        mode="max",
                        save_last=False,
                        save_top_k=1,
                        filename="best_mos",
                        save_on_train_epoch_end=save_on_train_end,
                    )
                    trainer = lightning.Trainer(
                        accelerator="cpu",
                        devices=1,
                        callbacks=[mel, mos],
                        default_root_dir=root,
                        max_epochs=1,
                        logger=False,
                        enable_progress_bar=False,
                        enable_model_summary=False,
                        num_sanity_val_steps=0,
                    )
                    loader = DataLoader(
                        TensorDataset(torch.ones(1, 1)), batch_size=1
                    )
                    trainer.fit(
                        TinyModel(with_mos),
                        train_dataloaders=loader,
                        val_dataloaders=loader,
                    )
                    self.assertTrue((root / "last.ckpt").is_file())
                    self.assertTrue((root / "best_mel.ckpt").is_file())
                    self.assertEqual((root / "best_mos.ckpt").is_file(), with_mos)
                    self.assertFalse(list(root.glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
