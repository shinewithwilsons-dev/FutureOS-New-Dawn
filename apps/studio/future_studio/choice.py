# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A drop-down that shows its words in the person's language while the program goes on working with the English ones,
which are also what is written in project files."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox

from future_lang import tr

ENGLISH = Qt.UserRole + 77


class Choice(QComboBox):
    currentTextChanged = Signal(str)            # the English word, like currentText()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.currentIndexChanged.connect(lambda _i: self.currentTextChanged.emit(self.currentText()))

    def addItem(self, text: str, data=None) -> None:
        shut = self.blockSignals(True) if self.count() == 0 else None      # the first one becomes the current one
        super().addItem(tr(text), data)
        self.setItemData(self.count() - 1, text, ENGLISH)
        if shut is not None:
            self.blockSignals(shut)
            self.currentIndexChanged.emit(0)

    def addItems(self, texts) -> None:
        for t in texts:
            self.addItem(t)

    def itemText(self, i: int) -> str:
        return self.itemData(i, ENGLISH) or ""

    def currentText(self) -> str:
        return self.itemText(self.currentIndex())

    def setCurrentText(self, text: str) -> None:
        i = self.findData(text, ENGLISH)
        if i >= 0:
            self.setCurrentIndex(i)
