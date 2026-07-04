from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class ToastNotification(QFrame):
    dismissed = Signal(object)

    def __init__(
        self,
        title: str,
        message: str,
        timeout_ms: int = 5000,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ToastNotification")
        self.setFixedWidth(320)
        self.setFixedHeight(82)

        title_label = QLabel(title, self)
        title_label.setObjectName("ToastTitle")

        close_button = QToolButton(self)
        close_button.setObjectName("ToastCloseButton")
        close_button.setText("×")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.setFixedSize(22, 22)
        close_button.clicked.connect(self.dismiss)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addWidget(title_label, 1)
        header.addWidget(close_button)

        self._message_label = QLabel(message, self)
        self._message_label.setObjectName("ToastMessage")
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._message_label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 10, 10)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addWidget(self._message_label)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start(timeout_ms)

    def dismiss(self) -> None:
        self._timer.stop()
        self.dismissed.emit(self)

    def set_display_size(self, width: int, height: int) -> None:
        self.setFixedSize(width, height)
        self._message_label.setFixedHeight(max(24, height - 48))


class ToastStack(QWidget):
    def __init__(self, parent: QWidget | None = None, max_visible: int = 3) -> None:
        super().__init__(parent)
        self.setObjectName("ToastStack")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedWidth(332)
        self.setFixedHeight(220)

        self._max_visible = max_visible
        self._notification_width = 320
        self._notification_height = 82
        self._notifications: list[ToastNotification] = []
        self._animations: dict[ToastNotification, QParallelAnimationGroup] = {}

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self._fade = QWidget(self)
        self._fade.setObjectName("ToastFade")
        self._fade.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._fade.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._fade.setAutoFillBackground(False)
        self._fade.hide()

    def resize_for_viewport(self, viewport_size: QSize) -> None:
        width = max(292, min(344, int(viewport_size.width() * 0.33)))
        height = max(156, min(280, int(viewport_size.height() * 0.38)))
        notification_height = max(74, min(92, int(viewport_size.height() * 0.12)))

        self._notification_width = width - 12
        self._notification_height = notification_height
        self.setFixedSize(width, height)
        self._apply_notification_sizes()
        self._position_fade()

    def push(self, title: str, message: str) -> None:
        while len(self._notifications) >= self._max_visible:
            self._remove_notification(self._notifications[0])

        notification = ToastNotification(title, message, parent=self)
        notification.set_display_size(self._notification_width, self._notification_height)
        notification.dismissed.connect(self._remove_notification)
        self._notifications.append(notification)
        self._layout.insertWidget(0, notification)
        self._refresh_fade_visibility()
        self.show()
        self.raise_()
        QTimer.singleShot(0, lambda current=notification: self._animate_entry(current))

    def _remove_notification(self, notification: ToastNotification) -> None:
        if notification not in self._notifications:
            return

        animation = self._animations.pop(notification, None)
        if animation is not None:
            animation.stop()
            animation.deleteLater()

        self._notifications.remove(notification)
        self._layout.removeWidget(notification)
        notification.deleteLater()

        if not self._notifications:
            self._fade.hide()
            self.hide()
            return

        self._refresh_fade_visibility()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override.
        super().resizeEvent(event)
        if hasattr(self, "_fade"):
            self._position_fade()

    def _apply_notification_sizes(self) -> None:
        for notification in self._notifications:
            notification.set_display_size(self._notification_width, self._notification_height)

    def _position_fade(self) -> None:
        fade_height = min(58, max(36, self.height() // 4))
        self._fade.setGeometry(0, self.height() - fade_height, self._notification_width, fade_height)
        if len(self._notifications) >= self._max_visible:
            self._fade.show()
            self._fade.raise_()
        else:
            self._fade.hide()

    def _refresh_fade_visibility(self) -> None:
        self._position_fade()

    def _animate_entry(self, notification: ToastNotification) -> None:
        if notification not in self._notifications or not notification.isVisible():
            return

        previous_animation = self._animations.pop(notification, None)
        if previous_animation is not None:
            previous_animation.stop()
            previous_animation.deleteLater()

        effect = QGraphicsOpacityEffect(notification)
        effect.setOpacity(0.0)
        notification.setGraphicsEffect(effect)

        end_pos = notification.pos()
        start_pos = end_pos - QPoint(0, 24)
        notification.move(start_pos)

        position_animation = QPropertyAnimation(notification, b"pos", self)
        position_animation.setDuration(280)
        position_animation.setStartValue(start_pos)
        position_animation.setEndValue(end_pos)
        position_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        opacity_animation = QPropertyAnimation(effect, b"opacity", self)
        opacity_animation.setDuration(220)
        opacity_animation.setStartValue(0.0)
        opacity_animation.setEndValue(1.0)
        opacity_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        animation = QParallelAnimationGroup(self)
        animation.addAnimation(position_animation)
        animation.addAnimation(opacity_animation)
        animation.finished.connect(lambda current=notification, group=animation: self._finish_entry_animation(current, group))
        self._animations[notification] = animation
        animation.start()

    def _finish_entry_animation(
        self,
        notification: ToastNotification,
        animation: QParallelAnimationGroup,
    ) -> None:
        if notification in self._notifications:
            notification.setGraphicsEffect(None)
        if self._animations.get(notification) is animation:
            del self._animations[notification]
        animation.deleteLater()
