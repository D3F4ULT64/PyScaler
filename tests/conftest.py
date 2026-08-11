"""Shared pytest configuration for PyScaler's test suite.

GUI tests construct a real ``QApplication``, which requires *some* Qt
platform backend even when no window is actually displayed. Setting
``QT_QPA_PLATFORM=offscreen`` here -- before any test module imports
PySide6 -- lets the full suite run headlessly (CI, SSH sessions, containers)
without needing a display server or virtual framebuffer like Xvfb.

This only sets the variable if it isn't already set, so a developer running
tests on a machine with a real display can override it (e.g. to visually
debug a failing GUI test) with ``QT_QPA_PLATFORM=xcb pytest``.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
