"""Tab antrean unduhan berbasis ``AntreanUnduh`` (Fase 6)."""

import html

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


_LABEL_STATUS = {
    "antre": "Menunggu",
    "berjalan": "Mengunduh",
    "membatalkan": "Membatalkan",
    "selesai": "Selesai",
    "gagal": "Gagal",
    "batal": "Dibatalkan",
}


class _BarisTugas(QFrame):
    """Satu baris tugas unduhan di tab Antrean."""

    def __init__(self, data, batal_cb, ulangi_cb, parent=None):
        super().__init__(parent)
        self.tugas_id = data["id"]
        self._batal_cb = batal_cb
        self._ulangi_cb = ulangi_cb
        self.setFrameShape(QFrame.StyledPanel)

        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        atas = QHBoxLayout()
        atas.setContentsMargins(0, 0, 0, 0)
        atas.setSpacing(4)
        self.lbl_judul = QLabel()
        self.lbl_judul.setWordWrap(True)
        self.lbl_judul.setMinimumWidth(0)
        self.lbl_status = QLabel()
        atas.addWidget(self.lbl_judul, 1)
        atas.addWidget(self.lbl_status)
        tata.addLayout(atas)

        self.progres = QProgressBar()
        self.progres.setRange(0, 100)
        tata.addWidget(self.progres)

        bawah = QHBoxLayout()
        bawah.setContentsMargins(0, 0, 0, 0)
        bawah.setSpacing(4)
        self.lbl_pesan = QLabel()
        self.lbl_pesan.setWordWrap(True)
        self.lbl_pesan.setMinimumWidth(0)
        self.lbl_pesan.setStyleSheet("color: palette(mid);")
        self.btn_aksi = QPushButton()
        self.btn_aksi.clicked.connect(self._klik_aksi)
        bawah.addWidget(self.lbl_pesan, 1)
        bawah.addWidget(self.btn_aksi)
        tata.addLayout(bawah)

        self._status_terakhir = ""
        self.perbarui(data)

    def perbarui(self, data):
        judul = html.escape(str(data.get("judul") or "Dataset"))
        portal = html.escape(str(data.get("portal_nama") or "-"))
        status = str(data.get("status") or "antre")
        self._status_terakhir = status

        self.lbl_judul.setText("<b>%s</b> <span style='color:gray'>(%s)</span>" % (judul, portal))
        self.lbl_status.setText(_LABEL_STATUS.get(status, status))
        nilai = int(round(max(0.0, min(1.0, float(data.get("progres") or 0.0))) * 100))
        self.progres.setValue(100 if status == "selesai" else nilai)
        self.lbl_pesan.setText(str(data.get("pesan") or ""))

        if status in ("antre", "berjalan"):
            self.btn_aksi.setText("Batal")
            self.btn_aksi.setToolTip("Batalkan tugas unduhan ini")
            self.btn_aksi.setEnabled(True)
            self.btn_aksi.setVisible(True)
        elif status in ("gagal", "batal"):
            self.btn_aksi.setText("Ulangi")
            self.btn_aksi.setToolTip("Masukkan kembali tugas ini ke antrean unduhan")
            self.btn_aksi.setEnabled(True)
            self.btn_aksi.setVisible(True)
        else:
            self.btn_aksi.setVisible(False)

    def _klik_aksi(self):
        if self._status_terakhir in ("antre", "berjalan"):
            self._batal_cb(self.tugas_id)
        elif self._status_terakhir in ("gagal", "batal"):
            self._ulangi_cb(self.tugas_id)


class HalamanUnduh(QWidget):
    """Menampilkan daftar tugas antrean ``AntreanUnduh`` dan progresnya."""

    def __init__(self, antrean=None, parent=None):
        super().__init__(parent)
        self._antrean = antrean
        self._baris = {}
        self._bangun()
        if self._antrean is not None:
            self._antrean.antrean_berubah.connect(self._segarkan_daftar)
            self._antrean.tugas_diperbarui.connect(self._perbarui_baris)
            self._segarkan_daftar()

    def _bangun(self):
        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(6)

        atas = QHBoxLayout()
        atas.setContentsMargins(0, 0, 0, 0)
        atas.setSpacing(4)
        self.lbl_antrean = QLabel("Belum ada unduhan.")
        self.lbl_antrean.setWordWrap(True)
        self.lbl_antrean.setMinimumWidth(0)
        self.btn_bersihkan = QPushButton("Bersihkan selesai")
        self.btn_bersihkan.setToolTip("Hapus daftar tugas yang sudah selesai, gagal, atau dibatalkan")
        self.btn_bersihkan.clicked.connect(self._bersihkan)
        self.btn_bersihkan.setEnabled(False)
        atas.addWidget(self.lbl_antrean, 1)
        atas.addWidget(self.btn_bersihkan)
        tata.addLayout(atas)

        self.progres = QProgressBar()
        self.progres.setRange(0, 100)
        self.progres.setValue(0)
        tata.addWidget(self.progres)

        gulung = QScrollArea()
        gulung.setWidgetResizable(True)
        gulung.setFrameShape(QFrame.NoFrame)
        gulung.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        gulung.setMinimumHeight(140)
        isi = QWidget()
        self._tata_daftar = QVBoxLayout(isi)
        self._tata_daftar.setContentsMargins(0, 0, 0, 0)
        self._tata_daftar.setSpacing(4)
        self._tata_daftar.addStretch(1)
        gulung.setWidget(isi)
        tata.addWidget(gulung, 1)

        catatan = QLabel(
            "Maksimal 2 unduhan paralel (jeda 300 ms). Penulisan ke GeoPackage yang "
            "sama disusun bergiliran beserta tabel <code>_meta_unduhan</code> dan "
            "<code>atribusi.txt</code>. Data publik untuk analisis, bukan alat bukti hukum."
        )
        catatan.setWordWrap(True)
        catatan.setMinimumWidth(0)
        catatan.setStyleSheet("color: palette(mid);")
        tata.addWidget(catatan)

    def _batal(self, tugas_id):
        if self._antrean is not None:
            self._antrean.batal(tugas_id)

    def _ulangi(self, tugas_id):
        if self._antrean is not None:
            self._antrean.ulangi(tugas_id)

    def _bersihkan(self):
        if self._antrean is not None:
            self._antrean.bersihkan_selesai()

    def _perbarui_baris(self, data):
        tid = data.get("id")
        if not tid:
            return
        baris = self._baris.get(tid)
        if baris is None:
            self._segarkan_daftar()
            return
        baris.perbarui(data)
        self._perbarui_ringkasan()

    def _segarkan_daftar(self):
        if self._antrean is None:
            return
        daftar = self._antrean.daftar()
        id_aktif = {d["id"] for d in daftar}

        for tid in list(self._baris):
            if tid not in id_aktif:
                widget = self._baris.pop(tid)
                self._tata_daftar.removeWidget(widget)
                widget.deleteLater()

        for data in daftar:
            tid = data["id"]
            if tid in self._baris:
                self._baris[tid].perbarui(data)
            else:
                baris = _BarisTugas(data, self._batal, self._ulangi)
                self._baris[tid] = baris
                self._tata_daftar.insertWidget(self._tata_daftar.count() - 1, baris)

        self._perbarui_ringkasan(daftar)

    def _perbarui_ringkasan(self, daftar=None):
        if daftar is None:
            daftar = self._antrean.daftar() if self._antrean is not None else []
        if not daftar:
            self.lbl_antrean.setText("Belum ada unduhan.")
            self.progres.setValue(0)
            self.btn_bersihkan.setEnabled(False)
            return

        aktif = sum(1 for d in daftar if d["status"] in ("antre", "berjalan"))
        selesai = sum(1 for d in daftar if d["status"] == "selesai")
        gagal = sum(1 for d in daftar if d["status"] == "gagal")
        batal = sum(1 for d in daftar if d["status"] == "batal")
        rata = sum(
            1.0 if d["status"] == "selesai" else float(d.get("progres") or 0.0)
            for d in daftar
        ) / float(len(daftar))
        self.progres.setValue(int(round(rata * 100)))
        self.lbl_antrean.setText(
            "%d tugas (%d aktif, %d selesai%s)."
            % (
                len(daftar),
                aktif,
                selesai,
                (", %d gagal" % gagal) if gagal else "",
            )
        )
        self.btn_bersihkan.setEnabled((selesai + gagal + batal) > 0)
