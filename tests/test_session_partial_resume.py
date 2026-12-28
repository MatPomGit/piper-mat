"""Weryfikacja bezpiecznego odzyskiwania pośrednich punktów kontrolnych."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import train_sessions


class PartialResumeTests(unittest.TestCase):
    """Nie powtarzaj epok ani nie zatwierdzaj nieukończonej sesji."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / "base.ckpt"
        self.base.touch()
        self.run = self.root / "runs" / "session_01"
        self.run.mkdir(parents=True)
        self.journal = self.run / "session.json"
        self.started = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        self.metadata = {
            "session": 1,
            "resume_checkpoint": str(self.base),
            "target_max_epochs": 2415,
            "started_at": self.started,
            "return_code": 3221225477,
        }
        self.write_journal()
        self.epochs = {}
        validator = patch.object(
            train_sessions, "validate_resume_checkpoint", side_effect=self.validate
        )
        validator.start()
        self.addCleanup(validator.stop)

    def write_journal(self):
        self.journal.write_text(json.dumps(self.metadata), encoding="utf-8")

    def checkpoint(self, folder, epoch, *, old=False):
        path = self.run / folder / "last.ckpt"
        path.parent.mkdir(parents=True)
        path.touch()
        self.epochs[path] = epoch
        if old:
            timestamp = datetime.fromisoformat(self.started).timestamp() - 10
            os.utime(path, (timestamp, timestamp))
        return path

    def validate(self, path, min_epoch):
        epoch = self.epochs[path]
        if epoch is None or epoch < min_epoch:
            raise RuntimeError("invalid checkpoint")
        return epoch

    def select(self):
        return train_sessions.find_partial_session_checkpoint(
            self.run, self.journal, session=1, previous_checkpoint=self.base,
            previous_epoch=2164, target_max_epochs=2415,
        )

    def test_selects_highest_valid_epoch_not_newest_mtime(self):
        best = self.checkpoint("version_2", 2202)
        self.checkpoint("version_3", 2165)
        self.checkpoint("version_4", None)
        self.checkpoint("old", 2300, old=True)
        self.checkpoint("foreign", 2500)
        self.assertEqual(self.select(), (best, 2202, self.started))

    def test_rejects_mismatched_metadata(self):
        self.checkpoint("version_2", 2202)
        self.metadata["target_max_epochs"] = 2416
        self.write_journal()
        self.assertIsNone(self.select())

    def test_retains_prior_progress_across_failed_restarts(self):
        best = self.checkpoint("version_2", 2202)
        self.metadata["session_started_at"] = self.started
        self.metadata["started_at"] = (
            datetime.now(timezone.utc) + timedelta(seconds=1)
        ).isoformat()
        self.write_journal()
        self.assertEqual(self.select(), (best, 2202, self.started))

    def test_restart_passes_partial_path_and_keeps_committed_state(self):
        best = self.checkpoint("version_2", 2202)
        state = {
            "initial_checkpoint": str(self.base),
            "initial_epoch": 2164,
            "latest_checkpoint": str(self.base),
            "completed_sessions": [],
        }
        config = {
            "training": {
                "sessions": {
                    "epochs_per_session": [250],
                    "runs_dir": str(self.root / "runs"),
                    "archive_dir": str(self.root / "archive"),
                    "reports_dir": str(self.root / "reports"),
                    "state_dir": str(self.root / "state"),
                }
            }
        }
        with patch.object(train_sessions, "load_state", return_value=state), \
             patch.object(train_sessions, "build_command", return_value=["train"]) as build, \
             patch.object(train_sessions, "run_training_command", return_value=3221225477), \
             patch.object(train_sessions, "save_state") as save:
            code = train_sessions._run_next_with_config(
                self.root / "config.json", False, config
            )
        self.assertEqual(code, 3221225477)
        self.assertEqual(build.call_args.kwargs["checkpoint"], best)
        self.assertEqual(build.call_args.kwargs["max_epochs"], 2415)
        self.assertEqual(state["latest_checkpoint"], str(self.base))
        save.assert_not_called()
        journal = json.loads(self.journal.read_text(encoding="utf-8"))
        self.assertEqual(journal["resume_checkpoint"], str(self.base))
        self.assertEqual(journal["attempt_resume_checkpoint"], str(best))
        self.assertEqual(journal["session_started_at"], self.started)

    def test_native_retry_requires_new_verified_epoch(self):
        self.checkpoint("version_2", 2202)
        self.metadata["attempt_resume_epoch"] = 2202
        self.write_journal()
        state = {
            "initial_epoch": 2164,
            "latest_checkpoint": str(self.base),
            "completed_sessions": [],
        }
        config = {
            "training": {
                "sessions": {
                    "epochs_per_session": [250],
                    "runs_dir": str(self.root / "runs"),
                    "reports_dir": str(self.root / "reports"),
                    "state_dir": str(self.root / "state"),
                }
            }
        }
        with patch.object(train_sessions, "load_state", return_value=state):
            self.assertFalse(train_sessions.native_retry_has_progress(config))
            self.checkpoint("version_3", 2241)
            self.assertTrue(train_sessions.native_retry_has_progress(config))

    def test_native_retry_budget_and_other_errors(self):
        config = {"training": {"sessions": {"state_dir": str(self.root / "state")}}}
        crash = 3221225477
        scenarios = [
            ([crash, 0], True, 3, 0, 2),
            ([-1073741819, 0], True, 3, 0, 2),
            ([crash] * 4, True, 3, crash, 4),
            ([crash], False, 3, crash, 1),
            ([crash], True, 0, crash, 1),
            ([2], True, 3, 2, 1),
        ]
        for results, progress, budget, expected, calls in scenarios:
            with self.subTest(results=results, progress=progress, budget=budget):
                with patch.object(train_sessions, "load_config", return_value=config), \
                     patch.object(
                         train_sessions, "_run_next_with_config", side_effect=results
                     ) as run, \
                     patch.object(
                         train_sessions, "native_retry_has_progress", return_value=progress
                     ) as check:
                    self.assertEqual(
                        train_sessions.run_next(
                            self.root / "config.json", False, budget
                        ),
                        expected,
                    )
                self.assertEqual(run.call_count, calls)
                if results[0] == 2 or budget == 0:
                    check.assert_not_called()

    def test_previous_logs_are_not_overwritten(self):
        log = self.run / "training.log"
        for index in range(1, 4):
            log.write_text(f"attempt {index}", encoding="utf-8")
            train_sessions.preserve_previous_training_log(log)
            self.assertFalse(log.exists())
        for index in range(1, 4):
            archived = self.run / f"training.attempt_{index:03d}.log"
            self.assertEqual(archived.read_text(encoding="utf-8"), f"attempt {index}")


if __name__ == "__main__":
    unittest.main()
