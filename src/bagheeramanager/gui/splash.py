"""
Splash screen shown while Bagheera Manager starts.

Starting takes several seconds: importing the modules, reading the names
of the store and showing them, and reading the Baloo index again when it
has changed. ``StartupSplash`` tells which step is running with a message and
a bar, and closes itself when the window says that it has its data.

Classes:
    StartupSplash: The splash screen with the progress of the start.
"""
from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen

from .i18n import i18nc

SPLASH_SIZE = QSize(460, 240)
ICON_SIZE = 96
_MARGIN = 24
_BAR_HEIGHT = 6
# Width of the moving part of the bar while a step has no known progress.
_BUSY_FRACTION = 0.25


class StartupSplash(QSplashScreen):
    """Splash screen with the name, the version and the progress of the start.

    The progress goes by steps (``set_step``); while the last step runs the
    window is shown and the event loop works, so the bar moves to show that
    the program is alive.
    """

    def __init__(self, name, version, icon, steps):
        """Prepare the splash screen.

        Args:
            name (str): The name of the program.
            version (str): Its version.
            icon (QIcon): Its icon.
            steps (int): How many steps the start has.
        """
        super().__init__()
        self.setPixmap(self._make_pixmap(name, version, icon))
        self._steps = max(1, steps)
        self._step = 0
        self._message = ""
        self._busy_offset = 0.0
        self._window = None
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(40)
        self._busy_timer.timeout.connect(self._advance_busy)

    def _make_pixmap(self, name, version, icon):
        """Return the background: the icon, the name and the version."""
        ratio = QGuiApplication.primaryScreen().devicePixelRatio() \
            if QGuiApplication.primaryScreen() else 1.0
        pixmap = QPixmap(SPLASH_SIZE * ratio)
        pixmap.setDevicePixelRatio(ratio)
        palette = self.palette()
        pixmap.fill(palette.window().color())
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(palette.mid().color())
        painter.drawRect(0, 0, SPLASH_SIZE.width() - 1, SPLASH_SIZE.height() - 1)
        icon.paint(painter, _MARGIN, _MARGIN, ICON_SIZE, ICON_SIZE)
        text_left = _MARGIN * 2 + ICON_SIZE
        text_width = SPLASH_SIZE.width() - text_left - _MARGIN
        font = QFont(self.font())
        font.setPointSizeF(font.pointSizeF() * 1.8)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(palette.windowText().color())
        painter.drawText(QRectF(text_left, _MARGIN, text_width, ICON_SIZE / 2),
                         Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, name)
        font = QFont(self.font())
        painter.setFont(font)
        painter.setPen(palette.placeholderText().color())
        painter.drawText(QRectF(text_left, _MARGIN + ICON_SIZE / 2 + 4,
                                text_width, ICON_SIZE / 2),
                         Qt.AlignLeft | Qt.AlignTop,
                         i18nc("@info", "Version %1", version))
        painter.end()
        return pixmap

    def set_step(self, step, message):
        """Show the step that starts now and repaint at once.

        Args:
            step (int): Number of the step, from 1.
            message (str): What is being done.
        """
        self._step = min(max(0, step), self._steps)
        self._busy_timer.stop()
        self.show_message(message)
        # Before the event loop: let the window system show the change.
        QGuiApplication.processEvents()

    def set_busy(self, message=None):
        """Move the bar along the last step until the splash closes.

        Unlike ``set_step``, it does not process the pending events: the
        window may already be shown and waiting for them.

        Args:
            message (str | None): What is being done; the current message
                when None.
        """
        if message is not None:
            self._message = message
        self._busy_timer.start()
        self.repaint()

    @Slot(str)
    def show_message(self, message):
        """Show what is being done, keeping the progress."""
        if message:
            self._message = message
        # The steps run in the GUI thread: paint now, not when idle.
        self.repaint()

    def wait_for(self, window):
        """Close when the window has its data, or when it is closed.

        Args:
            window (ManagerWindow): The main window, already shown.
        """
        self._window = window
        window.installEventFilter(self)
        window.status_changed.connect(self.show_message)
        window.loading_finished.connect(self._on_loading_finished)
        if not window.is_loading():
            self._on_loading_finished()

    @Slot()
    def _on_loading_finished(self):
        window = self._window
        self._busy_timer.stop()
        if window is None:
            self.close()
            return
        self._release_window()
        self.finish(window)

    def _release_window(self):
        """Stop following the window."""
        self._window.removeEventFilter(self)
        self._window.status_changed.disconnect(self.show_message)
        self._window = None

    def eventFilter(self, watched, event):
        """Close with the window, if it is closed before it has its data."""
        if watched is self._window and event.type() == QEvent.Close:
            # The window may refuse to close: look once it has decided.
            QTimer.singleShot(0, self._close_if_window_closed)
        return False

    @Slot()
    def _close_if_window_closed(self):
        if self._window is not None and not self._window.isVisible():
            self._busy_timer.stop()
            self._release_window()
            self.close()

    def _advance_busy(self):
        self._busy_offset = (self._busy_offset + 0.02) % (1 + _BUSY_FRACTION)
        self.repaint()

    def drawContents(self, painter):
        """Paint the message and the progress bar over the background."""
        palette = self.palette()
        width = SPLASH_SIZE.width() - 2 * _MARGIN
        bar_top = SPLASH_SIZE.height() - _MARGIN - _BAR_HEIGHT
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(palette.windowText().color())
        painter.drawText(QRectF(_MARGIN, bar_top - 8 - 2 * painter.fontMetrics().height(),
                                width, 2 * painter.fontMetrics().height()),
                         Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, self._message)
        track = QColor(palette.mid().color())
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(_MARGIN, bar_top, width, _BAR_HEIGHT), 3, 3)
        painter.setBrush(palette.highlight().color())
        done = width * self._step / self._steps
        if self._busy_timer.isActive():
            # The finished steps, then a part moving along the last one.
            rest = width - done
            start = done + rest * (self._busy_offset - _BUSY_FRACTION)
            end = start + rest * _BUSY_FRACTION
            painter.drawRoundedRect(QRectF(_MARGIN, bar_top, done, _BAR_HEIGHT), 3, 3)
            start, end = max(start, done), min(end, width)
            if end > start:
                painter.drawRoundedRect(QRectF(_MARGIN + start, bar_top, end - start,
                                               _BAR_HEIGHT), 3, 3)
        elif done:
            painter.drawRoundedRect(QRectF(_MARGIN, bar_top, done, _BAR_HEIGHT), 3, 3)
