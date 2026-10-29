"""Draw a QR code directly with QPainter (no image library needed)."""

from __future__ import annotations

import qrcode
from qrcode.constants import ERROR_CORRECT_M
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QSizePolicy, QWidget


class QrCodeWidget(QWidget):
    """Square QR code, dark modules on white with the quiet zone scanners need."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._matrix: list[list[bool]] = []
        self.setMinimumSize(180, 180)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def set_data(self, text: str) -> None:
        qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=4)
        qr.add_data(text)
        qr.make(fit=True)
        self._matrix = qr.get_matrix()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(220, 220)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return width

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        side = min(self.width(), self.height())
        area = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("white"))
        painter.drawRoundedRect(area, 8, 8)
        if not self._matrix:
            return

        count = len(self._matrix)
        module = int(side // count)  # whole pixels keep the edges crisp
        offset_x = area.left() + (side - module * count) / 2
        offset_y = area.top() + (side - module * count) / 2
        painter.setBrush(QColor("#071017"))
        for y, row in enumerate(self._matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.drawRect(QRectF(offset_x + x * module, offset_y + y * module, module, module))
