from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget


class CropSelectionDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CropSelectionDialog")
        self.setWindowTitle("Обрізання за виділенням")
        self.setModal(True)
        self.setMinimumWidth(420)

        message = QLabel(
            "Є активне виділення. Обрізати видимі шари за цим виділенням?",
            self,
        )
        message.setWordWrap(True)

        self._dont_show = QCheckBox("Не показувати більше в цій сесії", self)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Yes | QDialogButtonBox.StandardButton.No,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Yes).setText("Так")
        buttons.button(QDialogButtonBox.StandardButton.No).setText("Ні")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        layout.addWidget(message)
        layout.addWidget(self._dont_show)
        layout.addWidget(buttons)

    @property
    def dont_show_again(self) -> bool:
        return self._dont_show.isChecked()
