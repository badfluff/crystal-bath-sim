"""The list of problems. A click on a compiler error opens the editor at that line."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QStackedLayout, QWidget

from bathsim.gui.messages import Message, messages_of
from bathsim.gui.runs_panel import make_table, text_item
from bathsim.gui.theme import ThemeSwitch
from bathsim.gui.workbench import Workbench


class MessagesPanel(QWidget):
    #: A file and a line were clicked.
    asked_for = Signal(object, int)
    #: How many messages there are now.
    counted = Signal(int)

    def __init__(self, bench: Workbench, themes: ThemeSwitch) -> None:
        super().__init__()
        self.bench = bench
        self.themes = themes
        self.messages: list[Message] = []
        self.table = make_table()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["Where", "Problem"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(True)
        self.table.cellClicked.connect(self._clicked)
        nothing = QWidget()
        row = QHBoxLayout(nothing)
        row.setContentsMargins(12, 10, 10, 10)
        label = QLabel("No problems.")
        label.setProperty("dim", True)
        row.addWidget(label, alignment=Qt.AlignmentFlag.AlignTop)
        self._stack = QStackedLayout(self)
        self._stack.addWidget(nothing)
        self._stack.addWidget(self.table)
        for signal in (bench.scenario_changed, bench.status_changed, themes.changed):
            signal.connect(self.refresh)

    def refresh(self) -> None:
        session = self.bench.session
        self.messages = messages_of(
            self.bench.issues, session.scenario.controller_path(), session.error
        )
        t = self.table
        t.setRowCount(len(self.messages))
        link = QColor(self.themes.theme.accent)
        for i, message in enumerate(self.messages):
            where = text_item(message.where)
            if message.file is not None:
                where.setForeground(link)
                where.setToolTip("Open in the editor")
            t.setItem(i, 0, where)
            t.setItem(i, 1, text_item(message.text))
        t.resizeRowsToContents()
        self._stack.setCurrentIndex(1 if self.messages else 0)
        self.counted.emit(len(self.messages))

    def _clicked(self, row: int, _column: int) -> None:
        message = self.messages[row]
        if message.file is not None:
            self.asked_for.emit(message.file, message.line)
