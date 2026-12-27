"""Tests for the compact, resizable Windows wizard layout."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tools import windows_setup_gui


class TestCompactLayout(unittest.TestCase):
    """Check compact window dimensions and dynamic text wrapping."""

    def setUp(self):
        """Create the wizard controller without a graphical display."""
        self.wizard = object.__new__(windows_setup_gui.WindowsSetupWizard)
        self.wizard._step_wrap_width = 520
        self.labels = [
            Mock(),
            Mock(),
            Mock(),
            Mock(),
        ]
        for name, label in zip(
            ("summary_label", "explanation_label", "project_path_label", "status_label"),
            self.labels,
        ):
            setattr(self.wizard, name, label)

    def test_default_window_is_compact(self):
        """Retain a resizable window smaller than the previous default."""
        width, height = windows_setup_gui.DEFAULT_WINDOW_SIZE
        min_width, min_height = windows_setup_gui.MIN_WINDOW_SIZE
        self.assertLess(width, 1180)
        self.assertLess(height, 800)
        self.assertLessEqual(min_width, width)
        self.assertLessEqual(min_height, height)

    def test_labels_wrap_when_panel_narrows_and_widens(self):
        """Recalculate all wrapping widths after resizing."""
        for panel_width in (450, 800):
            self.wizard._resize_step_text(SimpleNamespace(width=panel_width))
            for label in self.labels:
                label.config.assert_called_with(wraplength=panel_width - 36)

    def test_no_reconfigure_when_width_is_unchanged(self):
        """Avoid repeated layout recalculations on height-only events."""
        self.wizard._resize_step_text(SimpleNamespace(width=556))
        for label in self.labels:
            label.config.assert_not_called()

    def test_very_narrow_panel_has_positive_wrap_width(self):
        """Avoid invalid wrap sizes during transient geometry changes."""
        self.wizard._resize_step_text(SimpleNamespace(width=1))
        for label in self.labels:
            label.config.assert_called_once_with(wraplength=160)
