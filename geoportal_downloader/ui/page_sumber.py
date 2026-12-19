"""Tab katalog: filter teks, filter tema, dan daftar hasil pencarian."""

import logging
import os
import re

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..core.adapter import adapter_untuk
from ..core.errors import pesan_manusiawi
from .dialog_aoi import DialogAoi
from .pekerja import jalankan
from .widget_item import BarisKatalog

LOG = logging.getLogger(__name__)

MAKS_HASIL = 200


def _nama_berkas(judul, akhiran):
    teks = re.sub(r"[^A-Za-z0-9]+", "_", judul or "unduhan").strip("_").lower()
    return (teks or "unduhan") + akhiran


class HalamanSumber(QWidget):
    """Satu portal, satu adapter, satu daftar hasil."""

    def __init__(self, http, pengaturan, cache=None, antrean=None, iface=None, parent=None):
        super().__init__(parent)
        self.http = http
        self.pengaturan = dict(pengaturan or {})
        self._cache = cache
        self._antrean = antrean
        self._iface = iface
        self._portal = None
        self._adapter = None
        self._hasil = []
        self._folder_terakhir = ""
        self._pekerja = []
        self._permintaan = 0
        self._dimatikan = False
        self._bangun()

    def bersihkan(self):
        self._dimatikan = True

    # -- bangun -----------------------------------------------------------
    def _bangun(self):
        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        baris = QHBoxLayout()
        baris.setContentsMargins(0, 0, 0, 0)
        baris.setSpacing(4)
        self.entri_cari = QLineEdit()
        self.entri_cari.setMinimumWidth(0)
        self.entri_cari.setClearButtonEnabled(True)
        self.entri_cari.setPlaceholderText("Kata kunci judul atau abstrak…")
        self.entri_cari.setToolTip("Ketik kata kunci judul, abstrak, atau nama layer")
        self.entri_cari.returnPressed.connect(self.cari)
        self.cbo_tema = QComboBox()
        self.cbo_tema.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cbo_tema.setMinimumContentsLength(8)
        self.cbo_tema.setMinimumWidth(0)
        self.cbo_tema.setToolTip("Saring hasil katalog berdasarkan tema/kategori")
        self.cbo_tema.addItem("Semua tema")
        self.cbo_tema.currentIndexChanged.connect(self._saring_tema)
        self.btn_cari = QPushButton("Cari")
        self.btn_cari.setToolTip("Telusuri katalog dataset dari portal terpilih")
        self.btn_cari.clicked.connect(self.cari)
        baris.addWidget(self.entri_cari, 1)
        baris.addWidget(self.cbo_tema)
        baris.addWidget(self.btn_cari)
        tata.addLayout(baris)

        self.chk_auto_muat = QCheckBox("Muat otomatis ke kanvas setelah unduh")
        self.chk_auto_muat.setChecked(True)
        self.chk_auto_muat.setToolTip(
            "Otomatis menambahkan layer hasil unduhan (.gpkg / .tif) ke kanvas QGIS setelah selesai"
        )
        tata.addWidget(self.chk_auto_muat)

        self.lbl_info = QLabel("Belum ada portal dipilih.")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setMinimumWidth(0)
        tata.addWidget(self.lbl_info)

        gulung = QScrollArea()
        gulung.setWidgetResizable(True)
        gulung.setFrameShape(QFrame.NoFrame)
        gulung.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        gulung.setMinimumHeight(140)
        isi = QWidget()
        self._tata_hasil = QVBoxLayout(isi)
        self._tata_hasil.setContentsMargins(0, 0, 0, 0)
        self._tata_hasil.setSpacing(4)
        self._tata_hasil.addStretch(1)
        gulung.setWidget(isi)
        tata.addWidget(gulung, 1)

    def _info(self, teks):
        self.lbl_info.setText(teks)

    # -- masukan dari panel ----------------------------------------------
    def set_portal(self, portal):
        portal = dict(portal) if portal else None
        lama = (self._portal or {}).get("id")
        if portal and lama and portal.get("id") == lama:
            # Metadata portal yang sama berubah (mis. tipe hasil deteksi). Jangan
            # kosongkan hasil atau membatalkan pencarian yang sedang berjalan.
            self._portal = portal
            self._pasang_adapter()
            return

        # Naikkan penanda supaya hasil pencarian portal lama diabaikan.
        self._permintaan += 1
        self._portal = portal
        self._hasil = []
        self._kosongkan_hasil()
        self._isi_tema([])
        if not portal:
            self._adapter = None
            self.btn_cari.setEnabled(False)
            self._info("Belum ada portal dipilih.")
            return
        self._pasang_adapter()

    def _pasang_adapter(self):
        portal = self._portal or {}
        tipe = portal.get("tipe_efektif") or portal.get("tipe") or ""
        self._adapter = adapter_untuk(tipe, portal, self.http, self._cache)
        if self._adapter is None:
            self.btn_cari.setEnabled(False)
            if not tipe:
                self._info(
                    "Tipe layanan portal ini belum diketahui, jadi katalog belum bisa "
                    "ditelusuri. Tekan Periksa status untuk mendeteksi ulang."
                )
            else:
                self._info(
                    "Adapter '%s' belum tersedia (%s). Portal terdaftar dan bisa diperiksa; "
                    "katalog dan unduhan untuk tipe ini menyusul di fase berikutnya."
                    % (tipe, portal.get("nama") or portal.get("id") or "-")
                )
        else:
            self.btn_cari.setEnabled(True)
            if not self._hasil:
                self._info(
                    "Tekan Cari untuk menelusuri katalog %s." % (portal.get("nama") or "")
                )

    # -- pencarian --------------------------------------------------------
    def _cari_dengan_nomor(self, adapter, nomor, kata, bbox, tema):
        return nomor, adapter.cari(kata, bbox, tema)

    def cari(self):
        if self._adapter is None or not self._portal:
            return
        kata = self.entri_cari.text().strip()
        tema = None if self.cbo_tema.currentIndex() <= 0 else self.cbo_tema.currentText()
        bbox = None

        self._permintaan += 1
        nomor = self._permintaan
        self.btn_cari.setEnabled(False)
        self._info("Mencari di %s…" % (self._portal.get("nama") or "portal"))
        self._pekerja.append(
            jalankan(
                self._cari_dengan_nomor,
                self._pada_selesai_cari,
                lambda pesan, n=nomor: self._pada_gagal_cari(pesan, n),
                self._adapter,
                nomor,
                kata,
                bbox,
                tema,
            )
        )

    def _pada_selesai_cari(self, paket):
        if self._dimatikan:
            return
        nomor, hasil = paket
        self._selesai_cari(hasil, nomor)

    def _pada_gagal_cari(self, pesan, nomor=None):
        if self._dimatikan:
            return
        self._gagal_cari(pesan, self._permintaan if nomor is None else nomor)

    def _selesai_cari(self, hasil, nomor=None):
        if nomor is not None and nomor != self._permintaan:
            return
        self.btn_cari.setEnabled(True)
        self._hasil = list(hasil or [])
        self._isi_tema(self._hasil)
        self._tampilkan(self._hasil)
        if not self._hasil:
            self._info("Tidak ada hasil. Coba kata kunci lain atau kosongkan filter.")

    def _gagal_cari(self, pesan, nomor=None):
        if nomor is not None and nomor != self._permintaan:
            return
        self.btn_cari.setEnabled(True)
        self._info("Pencarian gagal: %s" % pesan)

    def _saring_tema(self, *_):
        if not self._hasil:
            return
        tema = self.cbo_tema.currentText()
        if self.cbo_tema.currentIndex() <= 0:
            self._tampilkan(self._hasil)
            return
        terpilih = [i for i in self._hasil if str(i.get("tema") or "") == tema]
        self._tampilkan(terpilih)

    def _isi_tema(self, hasil):
        tema = sorted({str(i.get("tema")) for i in hasil if i.get("tema")})
        self.cbo_tema.blockSignals(True)
        self.cbo_tema.clear()
        self.cbo_tema.addItem("Semua tema")
        for nilai in tema:
            self.cbo_tema.addItem(nilai)
        self.cbo_tema.blockSignals(False)

    # -- render -----------------------------------------------------------
    def _kosongkan_hasil(self):
        while self._tata_hasil.count() > 1:
            butir = self._tata_hasil.takeAt(0)
            widget = butir.widget()
            if widget is not None:
                widget.deleteLater()

    def _tampilkan(self, hasil):
        self._kosongkan_hasil()
        bisa_unduh_adapter = bool(
            self._adapter is not None and self._adapter.dukung_unduh()
        )
        for item in hasil[:MAKS_HASIL]:
            baris = BarisKatalog(
                item,
                bisa_muat=self._adapter is not None,
                bisa_unduh=bisa_unduh_adapter and bool(item.get("bisa_unduh")),
            )
            baris.muat.connect(self._muat)
            baris.unduh.connect(self._unduh)
            self._tata_hasil.insertWidget(self._tata_hasil.count() - 1, baris)
        jumlah = len(hasil)
        if jumlah:
            catatan = "%d hasil" % jumlah
            if jumlah > MAKS_HASIL:
                catatan += " (menampilkan %d pertama)" % MAKS_HASIL
            self._info(catatan + ".")

    # -- aksi -------------------------------------------------------------
    @staticmethod
    def _siapkan_muat_paket(adapter, item):
        return adapter, item, adapter.siapkan_muat(item)

    def _muat(self, item):
        if self._adapter is None:
            return
        try:
            lapisan = self._adapter.muat(item)
        except Exception as exc:
            LOG.debug("muat() gagal", exc_info=True)
            self._info("Gagal memuat layer: %s" % pesan_manusiawi(exc))
            return
        if lapisan is not None:
            self._info("Layer dimuat: %s." % (item.get("judul") or lapisan or "-"))
            return
        # Adapter butuh data server yang lambat: ambil di thread pekerja supaya
        # jendela QGIS tidak membeku; layer dipasang di thread UI setelahnya.
        self._info("Mengambil data layer %s..." % (item.get("judul") or "dataset"))
        self._pekerja.append(
            jalankan(
                self._siapkan_muat_paket,
                self._pada_selesai_muat,
                self._gagal_muat,
                self._adapter,
                item,
            )
        )

    def _pada_selesai_muat(self, paket):
        if self._dimatikan:
            return
        adapter, item, bahan = paket
        if adapter is not self._adapter:
            return
        try:
            lapisan = adapter.pasang_muat(item, bahan)
        except Exception as exc:
            LOG.debug("pasang_muat() gagal", exc_info=True)
            self._info("Gagal memuat layer: %s" % pesan_manusiawi(exc))
            return
        self._info("Layer dimuat: %s." % (item.get("judul") or lapisan or "-"))

    def _gagal_muat(self, pesan):
        if self._dimatikan:
            return
        self._info("Gagal memuat layer: %s" % pesan)

    def _unduh(self, item):
        if self._adapter is None or not self._adapter.dukung_unduh():
            self._info("Adapter ini tidak menyediakan unduhan; hanya bisa dimuat.")
            return
        aoi = None
        if hasattr(self._adapter, "tawarkan_aoi") and self._adapter.tawarkan_aoi(item):
            dialog = DialogAoi(
                iface=self._iface, pengaturan=self.pengaturan, parent=self
            )
            dijalankan = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
            if dijalankan != QDialog.Accepted:
                return
            aoi = dialog.aoi_terpilih
        akhiran = ".tif" if str(item.get("tipe") or "").lower() == "raster" else ".gpkg"
        # Vektor: satu GeoPackage per sesi (bagian 9 rencana), layer per dataset.
        saran = self._saran_tujuan(item, akhiran)
        tujuan, _ = QFileDialog.getSaveFileName(
            self,
            "Simpan hasil unduhan",
            saran,
            "GeoTIFF (*.tif)" if akhiran == ".tif" else "GeoPackage (*.gpkg)",
        )
        if not tujuan:
            return
        if not tujuan.lower().endswith(akhiran):
            tujuan += akhiran
        folder = os.path.dirname(os.path.abspath(tujuan))
        if folder:
            self._folder_terakhir = folder

        if self._antrean is not None:
            try:
                self._antrean.tambah(
                    self._adapter,
                    item,
                    aoi,
                    tujuan,
                    auto_muat=self.chk_auto_muat.isChecked(),
                )
            except Exception as exc:
                self._info("Gagal menambahkan ke antrean: %s" % pesan_manusiawi(exc))
                return
            ket_atribusi = str(
                item.get("atribusi_teks") or item.get("lisensi") or "Lisensi mengikuti sumber"
            )
            self._info(
                "Ditambahkan ke antrean: %s (%s). Data publik untuk analisis, bukan alat bukti hukum."
                % (item.get("judul") or "dataset", ket_atribusi)
            )
            return

        self._info("Mengunduh %s…" % (item.get("judul") or "dataset"))
        self._pekerja.append(
            jalankan(
                self._adapter.unduh,
                self._selesai_unduh,
                self._gagal_unduh,
                item,
                aoi,
                tujuan,
                None,
            )
        )

    def _saran_tujuan(self, item, akhiran):
        nama_berkas = _nama_berkas(
            item.get("judul") or item.get("layer_name") or item.get("id"), akhiran
        )
        if self._folder_terakhir:
            return os.path.join(self._folder_terakhir, nama_berkas)
        return nama_berkas

    def _selesai_unduh(self, path):
        self._info("Unduhan selesai: %s" % path)

    def _gagal_unduh(self, pesan):
        self._info("Unduhan gagal: %s" % pesan)
