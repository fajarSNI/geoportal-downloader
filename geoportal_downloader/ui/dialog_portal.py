"""Dialog tambah/ubah portal manual dengan tombol Deteksi."""

from qgis.PyQt.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core.adapter import daftar_tipe
from ..core.detect import deteksi
from ..core.errors import pesan_manusiawi
from ..core.registry import normalisasi_kode
from .pekerja import jalankan

LABEL_TINGKAT = (
    ("kabupaten", "Kabupaten"),
    ("kota", "Kota"),
    ("provinsi", "Provinsi"),
    ("nasional", "Nasional"),
)


class DialogPortal(QDialog):
    """Isi data portal; tombol Deteksi mengisi tipe dari hasil probe."""

    def __init__(self, registry, http, pengaturan=None, portal=None, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.http = http
        self.pengaturan = dict(pengaturan or {})
        self._portal = dict(portal) if portal else None
        self._pekerja = []
        self.portal_tersimpan = None

        self.setWindowTitle("Ubah portal" if portal else "Tambah portal")
        self.setMinimumWidth(480)
        self._bangun()
        if portal:
            self._isi(portal)

    # -- bangun -----------------------------------------------------------
    def _bangun(self):
        tata = QVBoxLayout(self)
        form = QFormLayout()

        self.entri_nama = QLineEdit()
        self.entri_nama.setPlaceholderText("mis. Geoportal Kabupaten Barito Kuala")
        form.addRow("Nama portal", self.entri_nama)

        self.entri_url = QLineEdit()
        self.entri_url.setPlaceholderText("https://…")
        form.addRow("URL", self.entri_url)

        baris_deteksi = QHBoxLayout()
        self.btn_deteksi = QPushButton("Deteksi")
        self.btn_deteksi.clicked.connect(self._deteksi)
        self.lbl_deteksi = QLabel("Belum diperiksa.")
        self.lbl_deteksi.setWordWrap(True)
        baris_deteksi.addWidget(self.btn_deteksi)
        baris_deteksi.addWidget(self.lbl_deteksi, 1)
        form.addRow("Deteksi tipe", baris_deteksi)

        self.cbo_tipe = QComboBox()
        for tipe in daftar_tipe():
            self.cbo_tipe.addItem(tipe)
        form.addRow("Tipe adapter", self.cbo_tipe)

        self.cbo_tingkat = QComboBox()
        for nilai, label in LABEL_TINGKAT:
            self.cbo_tingkat.addItem(label, nilai)
        form.addRow("Tingkat", self.cbo_tingkat)

        self.entri_provinsi = QLineEdit()
        self.entri_provinsi.setPlaceholderText("mis. Kalimantan Selatan")
        try:
            provinsi = self.registry.daftar_provinsi()
        except Exception:
            provinsi = []
        if provinsi:
            pelengkap = QCompleter(provinsi, self)
            pelengkap.setCaseSensitivity(0)
            self.entri_provinsi.setCompleter(pelengkap)
        form.addRow("Provinsi", self.entri_provinsi)

        self.entri_wilayah = QLineEdit()
        self.entri_wilayah.setPlaceholderText("mis. Kabupaten Barito Kuala")
        form.addRow("Nama wilayah", self.entri_wilayah)

        self.entri_kode = QLineEdit()
        self.entri_kode.setPlaceholderText("kode BPS, mis. 6304")
        form.addRow("Kode wilayah", self.entri_kode)

        self.entri_lisensi = QLineEdit()
        self.entri_lisensi.setPlaceholderText("kosongkan kalau portal tidak menyatakan")
        form.addRow("Lisensi", self.entri_lisensi)

        self.entri_catatan = QLineEdit()
        form.addRow("Catatan", self.entri_catatan)
        tata.addLayout(form)

        petunjuk = QLabel(
            "Tipe adalah dugaan awal; deteksi yang memutuskan. Portofolio yang butuh "
            "login tetap boleh didaftarkan, tetapi unduhan hanya aktif setelah sesi "
            "pengguna tersedia."
        )
        petunjuk.setWordWrap(True)
        petunjuk.setStyleSheet("color: palette(mid);")
        tata.addWidget(petunjuk)

        tombol = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        tombol.button(QDialogButtonBox.Ok).setText("Simpan")
        tombol.button(QDialogButtonBox.Cancel).setText("Batal")
        tombol.accepted.connect(self._simpan)
        tombol.rejected.connect(self.reject)
        tata.addWidget(tombol)

    def _isi(self, portal):
        self.entri_nama.setText(str(portal.get("nama") or ""))
        self.entri_url.setText(str(portal.get("url") or ""))
        tipe = str(portal.get("tipe_efektif") or portal.get("tipe") or "")
        indeks = self.cbo_tipe.findText(tipe)
        if indeks >= 0:
            self.cbo_tipe.setCurrentIndex(indeks)
        tingkat = str(portal.get("tingkat") or "kabupaten")
        indeks = self.cbo_tingkat.findData(tingkat)
        if indeks >= 0:
            self.cbo_tingkat.setCurrentIndex(indeks)
        self.entri_provinsi.setText(str(portal.get("provinsi") or ""))
        self.entri_wilayah.setText(str(portal.get("wilayah") or ""))
        self.entri_kode.setText(str(portal.get("kode_wilayah") or ""))
        self.entri_lisensi.setText(str(portal.get("lisensi") or ""))
        self.entri_catatan.setText(str(portal.get("catatan") or ""))

    # -- deteksi ----------------------------------------------------------
    def _deteksi(self):
        url = self.entri_url.text().strip()
        if not url:
            self.lbl_deteksi.setText("Isi URL dulu sebelum mendeteksi.")
            return
        self.btn_deteksi.setEnabled(False)
        self.lbl_deteksi.setText("Memeriksa empat tanda tangan layanan…")
        cache = getattr(self.registry, "cache", None)
        self._pekerja.append(
            jalankan(
                deteksi,
                self._selesai_deteksi,
                self._gagal_deteksi,
                url,
                self.http,
                cache,
                True,
            )
        )

    def _selesai_deteksi(self, hasil):
        self.btn_deteksi.setEnabled(True)
        if hasil.tipe:
            indeks = self.cbo_tipe.findText(hasil.tipe)
            if indeks >= 0:
                self.cbo_tipe.setCurrentIndex(indeks)
            self.lbl_deteksi.setText(
                "Terdeteksi: %s · status %s%s"
                % (
                    hasil.tipe,
                    hasil.status,
                    (" · versi " + hasil.versi) if hasil.versi else "",
                )
            )
        else:
            self.lbl_deteksi.setText(
                "Tidak dikenali (%s): %s" % (hasil.status, hasil.pesan)
            )

    def _gagal_deteksi(self, pesan):
        self.btn_deteksi.setEnabled(True)
        self.lbl_deteksi.setText("Deteksi gagal: %s" % pesan)

    # -- simpan -----------------------------------------------------------
    def _kumpulkan(self):
        tingkat = self.cbo_tingkat.currentData() or "kabupaten"
        data = {
            "nama": self.entri_nama.text().strip(),
            "url": self.entri_url.text().strip(),
            "tipe": self.cbo_tipe.currentText(),
            "tingkat": tingkat,
            "provinsi": self.entri_provinsi.text().strip(),
            "wilayah": self.entri_wilayah.text().strip(),
            "kode_wilayah": normalisasi_kode(self.entri_kode.text()),
            "lisensi": self.entri_lisensi.text().strip(),
            "catatan": self.entri_catatan.text().strip(),
        }
        if self._portal:
            data["id"] = self._portal["id"]
        return data

    def _simpan(self):
        try:
            data = self._kumpulkan()
            if self._portal:
                self.portal_tersimpan = self.registry.perbarui(self._portal["id"], data)
            else:
                self.portal_tersimpan = self.registry.tambah(data)
        except Exception as exc:
            QMessageBox.warning(self, "Portal tidak bisa disimpan", pesan_manusiawi(exc))
            return
        self.accept()
