from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenuBar,
    QStyle,
    QToolButton,
    QWidget,
)


class WindowTitleBar(QFrame):
    def __init__(self, app_name: str, target_window: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WindowTitleBar")
        self.setFixedHeight(36)
        self._target_window = target_window
        self._drag_start: QPoint | None = None

        self.menu_bar = QMenuBar(self)
        self.menu_bar.setObjectName("TopMenu")
        self.menu_bar.setNativeMenuBar(False)

        icon_label = QLabel(self)
        icon_label.setObjectName("WindowBrandIcon")
        icon_label.setFixedSize(22, 22)
        icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        window_icon = target_window.windowIcon()
        if window_icon.isNull():
            window_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        icon_label.setPixmap(window_icon.pixmap(QSize(16, 16)))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        del app_name

        self._minimize_button = self._window_button(
            QStyle.StandardPixmap.SP_TitleBarMinButton,
            "Згорнути",
        )
        self._maximize_button = self._window_button(
            QStyle.StandardPixmap.SP_TitleBarMaxButton,
            "Розгорнути",
        )
        self._close_button = self._window_button(
            QStyle.StandardPixmap.SP_TitleBarCloseButton,
            "Закрити",
        )
        self._close_button.setObjectName("WindowCloseButton")

        self._minimize_button.clicked.connect(target_window.showMinimized)
        self._maximize_button.clicked.connect(self._toggle_maximized)
        self._close_button.clicked.connect(target_window.close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(6)
        layout.addWidget(icon_label)
        layout.addSpacing(12)
        layout.addWidget(self.menu_bar, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        layout.addWidget(self._minimize_button)
        layout.addWidget(self._maximize_button)
        layout.addWidget(self._close_button)

    def sync_window_state(self) -> None:
        if self._target_window.isMaximized():
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarNormalButton)
            self._maximize_button.setToolTip("Відновити")
        else:
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMaxButton)
            self._maximize_button.setToolTip("Розгорнути")
        self._maximize_button.setIcon(icon)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.globalPosition().toPoint() - self._target_window.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if self._drag_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if self._target_window.isMaximized():
                self._target_window.showNormal()
                self.sync_window_state()
                self._drag_start = QPoint(self._target_window.width() // 2, 18)
            self._target_window.move(event.globalPosition().toPoint() - self._drag_start)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override.
        self._drag_start = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt override.
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _toggle_maximized(self) -> None:
        if self._target_window.isMaximized():
            self._target_window.showNormal()
        else:
            self._target_window.showMaximized()
        self.sync_window_state()

    def _window_button(self, icon_id: QStyle.StandardPixmap, tooltip: str) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("WindowControlButton")
        button.setAutoRaise(True)
        button.setFixedSize(36, 30)
        button.setIcon(self.style().standardIcon(icon_id))
        button.setIconSize(QSize(14, 14))
        button.setToolTip(tooltip)
        return button
