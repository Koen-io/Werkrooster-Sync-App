"""Venster "Wat is er nieuw": de wijzigingen van de nieuwste vijf versies.

De nieuwste staat open, de vier daarvoor zijn in te klappen. Alles komt uit
de ingebakken CHANGELOG.md; er gaat niets over internet.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..core.updater import current_version
from ..core.wijzigingen import ingebakken_wijzigingen
from ..resources import asset_path
from . import theme
from .widgets import knop


class _Pijl(QWidget):
    """Klein getekend pijltje: wijst naar rechts (dicht) of omlaag (open)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.open = False
        self.setFixedSize(16, 16)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(theme.TEXT_DIM), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.translate(8, 8)
        if self.open:
            p.rotate(90)
        pad = QPainterPath(QPointF(-2, -4.5))
        pad.lineTo(QPointF(2.5, 0))
        pad.lineTo(QPointF(-2, 4.5))
        p.drawPath(pad)


class _Versie(QFrame):
    """Eén versie: een kopknop die de lijst met punten open- en dichtklapt."""

    def __init__(self, versie: str, punten: list[str], open_: bool,
                 nieuwste: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("versieKaart")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.kop = QPushButton()
        self.kop.setObjectName("versieKop")
        self.kop.setCheckable(True)
        self.kop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.kop.setAccessibleName(f"Versie {versie}")
        kop_lay = QHBoxLayout(self.kop)
        kop_lay.setContentsMargins(18, 14, 18, 14)
        kop_lay.setSpacing(10)
        self.pijl = _Pijl()
        kop_lay.addWidget(self.pijl)
        titel = QLabel(f"Versie {versie}")
        titel.setStyleSheet("font-size: 16px; font-weight: 700;")
        kop_lay.addWidget(titel)
        if nieuwste:
            pil = QLabel("Nieuwste")
            pil.setObjectName("versiePil")
            kop_lay.addWidget(pil)
        kop_lay.addStretch()
        aantal = QLabel(f"{len(punten)} {'wijziging' if len(punten) == 1 else 'wijzigingen'}")
        aantal.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 13px;")
        kop_lay.addWidget(aantal)
        self.kop.setMinimumHeight(kop_lay.sizeHint().height())
        lay.addWidget(self.kop)

        self.inhoud = QWidget()
        in_lay = QVBoxLayout(self.inhoud)
        in_lay.setContentsMargins(20, 2, 22, 18)
        in_lay.setSpacing(10)
        for punt in punten:
            rij = QHBoxLayout()
            rij.setSpacing(10)
            stip = QLabel("•")
            stip.setStyleSheet(f"color: {theme.ACCENT}; font-size: 15px;")
            stip.setAlignment(Qt.AlignmentFlag.AlignTop)
            tekst = QLabel(punt)
            tekst.setTextFormat(Qt.TextFormat.PlainText)
            tekst.setWordWrap(True)
            tekst.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            tekst.setStyleSheet("font-size: 14px;")
            rij.addWidget(stip)
            rij.addWidget(tekst, stretch=1)
            in_lay.addLayout(rij)
        lay.addWidget(self.inhoud)

        self.kop.toggled.connect(self._zet_open)
        self.kop.setChecked(open_)
        self._zet_open(open_)

    def _zet_open(self, open_: bool) -> None:
        self.inhoud.setVisible(open_)
        self.pijl.open = open_
        self.pijl.update()


class WijzigingenDialog(QDialog):
    def __init__(self, parent=None, aantal: int = 5):
        super().__init__(parent)
        self.setWindowTitle("Wat is er nieuw")
        self.setModal(True)
        self.setFixedWidth(640)
        self.setStyleSheet(
            theme.QSS
            + f"""
            QDialog {{ background: {theme.WINDOW_BG}; }}
            QFrame#versieKaart {{
                background-color: {theme.CARD};
                border: 1px solid {theme.BORDER};
                border-radius: 14px;
            }}
            QPushButton#versieKop {{
                background: transparent; border: 1px solid transparent; border-radius: 14px;
                padding: 0; text-align: left;
            }}
            QPushButton#versieKop:hover {{ background-color: {theme.CARD_HOVER}; }}
            QPushButton#versieKop:focus {{ border: 1px solid {theme.ACCENT}; }}
            QLabel#versiePil {{
                background-color: {theme.SELECTED}; color: {theme.ACCENT};
                border-radius: 9px; padding: 2px 9px;
                font-size: 12px; font-weight: 700;
            }}
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 26, 28, 22)
        outer.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(14)
        logo = QLabel()
        logo_file = asset_path("logo.png")
        if logo_file.exists():
            logo.setPixmap(QPixmap(str(logo_file)).scaled(
                48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Wat is er nieuw")
        title.setStyleSheet(f"font-size: 19px; font-weight: 700; color: {theme.TEXT};")
        sub = QLabel(f"Je gebruikt versie {current_version()}.")
        sub.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_DIM};")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        header.addWidget(logo)
        header.addLayout(title_box)
        header.addStretch()
        outer.addLayout(header)

        self.versies: list[_Versie] = []
        lijst = QWidget()
        lijst_lay = QVBoxLayout(lijst)
        lijst_lay.setContentsMargins(0, 0, 6, 0)
        lijst_lay.setSpacing(10)
        wijzigingen = ingebakken_wijzigingen(aantal)
        for i, (versie, punten) in enumerate(wijzigingen):
            v = _Versie(versie, punten, open_=(i == 0), nieuwste=(i == 0))
            self.versies.append(v)
            lijst_lay.addWidget(v)
        if not wijzigingen:
            leeg = QLabel("De lijst met wijzigingen is niet gevonden in deze versie van de app.")
            leeg.setWordWrap(True)
            leeg.setObjectName("statusDim")
            lijst_lay.addWidget(leeg)
        else:
            later = QLabel("Klik op een eerdere versie om te zien wat er toen veranderde.")
            later.setWordWrap(True)
            later.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 13px;")
            lijst_lay.addWidget(later)
        lijst_lay.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(lijst)
        scroll.setMinimumHeight(440)
        outer.addWidget(scroll, stretch=1)

        knoppen = QHBoxLayout()
        knoppen.addStretch()
        sluit = knop("Sluiten", "primary", self.accept)
        sluit.setDefault(True)
        knoppen.addWidget(sluit)
        outer.addLayout(knoppen)
