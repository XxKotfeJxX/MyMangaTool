from __future__ import annotations

from PySide6.QtWidgets import QLabel, QStatusBar, QWidget

from ..models.document import DocumentModel
from ..models.tool import ToolDefinition


class EditorStatusBar(QStatusBar):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EditorStatusBar")
        self.setSizeGripEnabled(False)
        self._tool_label = QLabel("Переміщення", self)
        self._document_label = QLabel("Документ не відкрито", self)
        self._zoom_label = QLabel("100%", self)

        self.addWidget(self._tool_label)
        self.addPermanentWidget(self._document_label, 1)
        self.addPermanentWidget(self._zoom_label)

    def set_message(self, message: str) -> None:
        self.showMessage(message, 3500)

    def set_tool(self, tool: ToolDefinition) -> None:
        self._tool_label.setText(tool.name)

    def set_document(self, document: DocumentModel | None) -> None:
        self._document_label.setText(document.title if document else "Документ не відкрито")

    def set_zoom(self, zoom: float) -> None:
        self._zoom_label.setText(f"{round(zoom * 100)}%")
