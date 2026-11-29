from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

WHITE_PART = QColor("#f2f2f2")
BLACK_PART = QColor("#2b2b2b")
BAR_WIDTH = 36
LABEL_HEIGHT = 20
FILL_MS = 400


class EvalBar(QWidget):
    # Vertical bar: White's share is light, Black's is dark. White sits at the bottom, like the
    # board, and at the top when the board is flipped. It only draws what it is given. It keeps
    # its last value while a new one is being worked out, and slides to each new value.
    def __init__(self) -> None:
        super().__init__()
        self._shown = 0.5  # what is drawn right now (White's share, 0..1)
        self._label = ""
        self._flipped = False
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(FILL_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_value)
        self.setFixedWidth(BAR_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def set_value(self, fraction: float, label: str, animate: bool = True) -> None:
        target = max(0.0, min(1.0, fraction))
        self._label = label
        self.setToolTip(f"StockFih's evaluation: {label} (White's view)")
        self._anim.stop()
        if animate:
            self._anim.setStartValue(self._shown)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._shown = target
        self.update()

    def set_flipped(self, flipped: bool) -> None:
        self._flipped = flipped
        self.update()

    def _on_value(self, value) -> None:
        self._shown = float(value)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        w, h = self.width(), self.height()
        white_h = h * self._shown
        p.fillRect(0, 0, w, h, BLACK_PART)
        top = 0 if self._flipped else h - white_h
        p.fillRect(QRectF(0, top, w, white_h), WHITE_PART)
        if not self._label:
            return
        # The label sits on the larger side, in the color that contrasts with it.
        white_leads = self._shown >= 0.5
        at_bottom = white_leads != self._flipped
        font = QFont()
        font.setPointSize(8)
        font.setBold(True)
        p.setFont(font)
        p.setPen(BLACK_PART if white_leads else WHITE_PART)
        y = h - LABEL_HEIGHT if at_bottom else 0
        p.drawText(QRectF(0, y, w, LABEL_HEIGHT), Qt.AlignmentFlag.AlignCenter, self._label)


class AnalysisPanel(QLabel):
    # Plain text only: the numbers come from the engine, and plain text cannot be misread as markup.
    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setMinimumHeight(130)  # seven lines, so the layout does not jump when text arrives
