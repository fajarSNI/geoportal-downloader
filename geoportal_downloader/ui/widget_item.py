"""Satu baris hasil katalog: judul, rincian, dan tombol aksi."""

import html

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

_RINCIAN = (
    ("tipe", "tipe"),
    ("crs", "CRS"),
    ("tahun", "tahun"),
    ("skala", "skala"),
    ("lisensi", "lisensi"),
)


class BarisKatalog(QFrame):
    """Baris item katalog. Tombol Unduh hanya hidup kalau sumber jujur bisa unduh."""

    muat = pyqtSignal(dict)
    unduh = pyqtSignal(dict)

    def __init__(self, item, bisa_muat=True, bisa_unduh=False, parent=None):
        super().__init__(parent)
        self.item = dict(item or {})
        self.setFrameShape(QFrame.StyledPanel)
        self.setFrameShadow(QFrame.Raised)
        self.setMinimumWidth(0)

        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        teks_judul = str(self.item.get("judul") or "(tanpa judul)")
        judul = QLabel("<b>%s</b>" % html.escape(teks_judul))
        judul.setWordWrap(True)
        judul.setMinimumWidth(0)
        judul.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        judul.setToolTip(
            str(self.item.get("layer_name") or self.item.get("id") or teks_judul)
        )
        tata.addWidget(judul)

        rincian = [
            "%s: %s" % (label, html.escape(str(self.item.get(kunci))))
            for kunci, label in _RINCIAN
            if self.item.get(kunci)
        ]
        if rincian:
            baris_rincian = QLabel(" · ".join(rincian))
            baris_rincian.setWordWrap(True)
            baris_rincian.setMinimumWidth(0)
            baris_rincian.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            baris_rincian.setStyleSheet("color: palette(mid);")
            tata.addWidget(baris_rincian)

        abstrak = str(self.item.get("abstrak") or "").strip()
        if abstrak:
            teks = QLabel(html.escape(abstrak[:280] + ("…" if len(abstrak) > 280 else "")))
            teks.setWordWrap(True)
            teks.setMinimumWidth(0)
            teks.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            tata.addWidget(teks)

        aksi = QHBoxLayout()
        aksi.setContentsMargins(0, 0, 0, 0)
        aksi.setSpacing(4)
        self.btn_muat = QPushButton("Muat")
        self.btn_muat.setEnabled(bool(bisa_muat))
        self.btn_muat.setMinimumWidth(0)
        self.btn_muat.setToolTip("Muat layer ini ke kanvas QGIS untuk dilihat")
        self.btn_unduh = QPushButton("Unduh")
        self.btn_unduh.setEnabled(bool(bisa_unduh))
        self.btn_unduh.setMinimumWidth(0)
        if bisa_unduh:
            self.btn_unduh.setToolTip("Tambahkan dataset ini ke antrean unduhan")
        else:
            self.btn_unduh.setToolTip(
                "Sumber ini tidak menyatakan dukungan unduhan, atau adapter belum menyediakannya."
            )
        self.btn_muat.clicked.connect(self._minta_muat)
        self.btn_unduh.clicked.connect(self._minta_unduh)
        aksi.addWidget(self.btn_muat)
        aksi.addWidget(self.btn_unduh)
        aksi.addStretch(1)
        tata.addLayout(aksi)

    def _minta_muat(self):
        self.muat.emit(dict(self.item))

    def _minta_unduh(self):
        self.unduh.emit(dict(self.item))
