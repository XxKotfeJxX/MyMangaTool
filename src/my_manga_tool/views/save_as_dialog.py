from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config.paths import default_save_directory
from ..models.document import DocumentModel
from ..models.save_options import SaveOptions


class SaveAsDialog(QDialog):
    def __init__(self, document: DocumentModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SaveAsDialog")
        self.setWindowTitle("Зберегти як")
        self.setModal(True)
        self.setMinimumWidth(460)

        default_directory = default_save_directory()
        default_name = document.path.stem if document.path is not None else "bez-nazvy"

        self._format = QComboBox(self)
        self._format.addItems(["JPEG", "PNG", "PSD", "PSB"])
        source_format = document.format_name.upper()
        if source_format in {"JPG", "JPEG"}:
            source_format = "JPEG"
        if source_format not in {"JPEG", "PNG", "PSD", "PSB"}:
            source_format = "PSD" if document.has_multiple_layers() else "JPEG"
        self._format.setCurrentText(source_format)
        self._format.currentTextChanged.connect(self._update_quality_state)

        self._name = QLineEdit(default_name, self)

        self._directory = QLineEdit(str(default_directory), self)
        self._browse = QPushButton("Обрати...", self)
        self._browse.clicked.connect(self._browse_directory)

        directory_row = QWidget(self)
        directory_layout = QHBoxLayout(directory_row)
        directory_layout.setContentsMargins(0, 0, 0, 0)
        directory_layout.setSpacing(8)
        directory_layout.addWidget(self._directory, 1)
        directory_layout.addWidget(self._browse)

        self._quality = QSlider(Qt.Orientation.Horizontal, self)
        self._quality.setRange(1, 100)
        self._quality.setValue(100)

        self._quality_value = QSpinBox(self)
        self._quality_value.setRange(1, 100)
        self._quality_value.setValue(100)
        self._quality.valueChanged.connect(self._quality_value.setValue)
        self._quality_value.valueChanged.connect(self._quality.setValue)

        quality_row = QWidget(self)
        quality_row.setObjectName("QualityRow")
        quality_layout = QHBoxLayout(quality_row)
        quality_layout.setContentsMargins(0, 0, 0, 0)
        quality_layout.setSpacing(8)
        quality_layout.addWidget(self._quality, 1)
        quality_layout.addWidget(self._quality_value)

        self._quality_hint = QLabel("Доступно тільки для JPEG", self)
        self._quality_hint.setObjectName("DisabledHint")

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.addRow("Формат", self._format)
        form.addRow("Назва файлу", self._name)
        form.addRow("Розташування", directory_row)
        form.addRow("Якість JPEG", quality_row)
        form.addRow("", self._quality_hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Зберегти")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Скасувати")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(14)
        layout.addWidget(QLabel("Параметри експорту", self))
        layout.addLayout(form)
        layout.addWidget(buttons)

        self._update_quality_state(self._format.currentText())

    def options(self) -> SaveOptions:
        directory = Path(self._directory.text()).expanduser()
        name = self._name.text().strip() or "bez-nazvy"
        format_name = self._format.currentText()
        return SaveOptions(directory / name, format_name, self._quality.value())

    def _browse_directory(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self,
            "Обрати папку для збереження",
            self._directory.text(),
        )
        if directory:
            self._directory.setText(directory)

    def _update_quality_state(self, format_name: str) -> None:
        enabled = format_name.upper() in {"JPEG", "JPG"}
        self._quality.setEnabled(enabled)
        self._quality_value.setEnabled(enabled)
        self._quality_hint.setVisible(not enabled)
