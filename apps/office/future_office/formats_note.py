# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Says plainly what a file from another program lost when it was opened."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
from .i18n import tr


def show(parent, app: str, name: str, lost: list[str]) -> None:
    if lost:
        QTimer.singleShot(0, lambda: _box(parent, app, name, list(lost)))


def _box(parent, app: str, name: str, lost: list[str]) -> None:
    box = QMessageBox(QMessageBox.Information, app, tr("{name} is open, but some things could not be brought in:", name=name), QMessageBox.Ok, parent)
    box.setInformativeText("\n".join("\u2022 " + x[0].upper() + x[1:] for x in lost) + tr("\n\nYour original file hasn't been changed."))
    box.open()
