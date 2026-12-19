"""Panel dock Geoportal Downloader.

Alur: pilih wilayah/portal -> cari dataset -> muat atau unduh.
Panel tidak memanggil HTTP langsung; pekerjaan jaringan dilempar ke
``ui.pekerja`` dan hasilnya dikembalikan lewat signal.
"""

import logging

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgsCollapsibleGroupBox, QgsDockWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import geopackage
from ..core import sumber
from ..core.detect import periksa_portal
from ..core.downloader import AntreanUnduh
from ..core.errors import pesan_manusiawi
from ..core.harvest import kumpulkan_kandidat
from .dialog_portal import DialogPortal
from .page_sumber import HalamanSumber
from .page_unduh import HalamanUnduh
from .pekerja import jalankan

LOG = logging.getLogger(__name__)

LABEL_STATUS = {
    "aktif": "● aktif",
    "login": "● login",
    "offline": "● offline",
    "belum_diperiksa": "○ belum diperiksa",
    "belum_ada": "○ belum ada portal",
}

LABEL_TINGKAT = {"provinsi": "provinsi", "nasional": "nasional"}


class PanelGeoportal(QgsDockWidget):
    def __init__(self, iface, registry, http, pengaturan=None, parent=None):
        super().__init__("Geoportal Downloader", parent)
        self.setObjectName("GeoportalDownloaderDock")
        self.iface = iface
        self.registry = registry
        self.http = http
        self.pengaturan = dict(pengaturan or {})
        self._wilayah = []
        self._kode = ""
        self._form_w = None
        self._pekerja = []
        #: Id portal simpul yang sudah pernah dicoba dideteksi (sukses atau tidak),
        #: supaya deteksi yang gagal tidak diulang setiap dropdown disusun ulang.
        self._deteksi_dicoba = set()

        self._bangun()
        self._muat_wilayah()

        if getattr(registry, "kesalahan", None):
            self._info("Registry: " + " ".join(registry.kesalahan[:2]))

    # ------------------------------------------------------------------
    # Bangun antarmuka
    # ------------------------------------------------------------------
    @staticmethod
    def _atur_combo(combo, tooltip):
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
        combo.setMinimumWidth(0)
        combo.setToolTip(tooltip)

    def _bangun(self):
        gulung_luar = QScrollArea(self)
        gulung_luar.setWidgetResizable(True)
        gulung_luar.setFrameShape(QFrame.NoFrame)
        gulung_luar.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        isi = QWidget(gulung_luar)
        tata = QVBoxLayout(isi)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        pemisah = QSplitter(Qt.Vertical, isi)
        atas = QWidget(pemisah)
        tata_atas = QVBoxLayout(atas)
        tata_atas.setContentsMargins(0, 0, 0, 0)
        tata_atas.setSpacing(4)

        # -- Wilayah -> portal ----------------------------------------

        # -- wilayah dan portal ---------------------------------------
        grup_wilayah = QgsCollapsibleGroupBox("Wilayah dan portal", atas)
        grup_wilayah.setCollapsed(False)
        form_w = QFormLayout(grup_wilayah)
        form_w.setContentsMargins(6, 6, 6, 6)
        form_w.setSpacing(4)
        self._form_w = form_w
        self.cbo_sumber = QComboBox()
        self.cbo_sumber.addItem("Kabupaten/kota — geoportal daerah", sumber.DAERAH)
        self.cbo_sumber.addItem("Nasional — Ina-GeoID, BIG, Atlas BPN", sumber.NASIONAL)
        self._atur_combo(
            self.cbo_sumber,
            "Pilih sumber data: geoportal daerah yang dipilih, atau layanan nasional",
        )
        self.cbo_provinsi = QComboBox()
        self.cbo_kabupaten = QComboBox()
        self.cbo_portal = QComboBox()
        self._atur_combo(self.cbo_provinsi, "Pilih provinsi untuk menyaring simpul daerah")
        self._atur_combo(self.cbo_kabupaten, "Pilih kabupaten/kota target")
        self._atur_combo(self.cbo_portal, "Pilih portal sumber data atau cadangan provinsi/nasional")
        form_w.addRow("Sumber data", self.cbo_sumber)
        form_w.addRow("Provinsi", self.cbo_provinsi)
        form_w.addRow("Kabupaten/kota", self.cbo_kabupaten)
        form_w.addRow("Portal", self.cbo_portal)

        baris_portal = QGridLayout()
        baris_portal.setContentsMargins(0, 0, 0, 0)
        baris_portal.setSpacing(4)
        self.btn_periksa = QPushButton("Periksa status")
        self.btn_periksa.setToolTip("Uji konektivitas dan deteksi tipe layanan portal terpilih")
        self.btn_periksa.clicked.connect(self._periksa_portal_terpilih)
        self.btn_tambah = QPushButton("Tambah portal")
        self.btn_tambah.setToolTip("Daftarkan URL geoportal baru secara manual")
        self.btn_tambah.clicked.connect(self._tambah_portal)
        self.btn_harvest = QPushButton("Perbarui simpul")
        self.btn_harvest.setToolTip("Ambil pembaruan daftar simpul dari sumber JIGN & provinsi")
        self.btn_harvest.clicked.connect(self._perbarui_simpul)
        for btn in (self.btn_periksa, self.btn_tambah, self.btn_harvest):
            btn.setMinimumWidth(0)
        baris_portal.addWidget(self.btn_periksa, 0, 0)
        baris_portal.addWidget(self.btn_tambah, 0, 1)
        baris_portal.addWidget(self.btn_harvest, 1, 0, 1, 2)
        form_w.addRow("", baris_portal)

        self.lbl_simpul = QLabel("")
        self.lbl_simpul.setWordWrap(True)
        self.lbl_simpul.setMinimumWidth(0)
        self.lbl_simpul.setStyleSheet("color: palette(mid);")
        self.lbl_simpul.setToolTip(
            "Snapshot daftar simpul JIGN Ina-GeoID yang dipakai dropdown wilayah"
        )
        form_w.addRow("", self.lbl_simpul)

        self.lbl_wilayah = QLabel("")
        self.lbl_wilayah.setWordWrap(True)
        self.lbl_wilayah.setMinimumWidth(0)
        self.lbl_wilayah.setStyleSheet("color: palette(mid);")
        form_w.addRow("", self.lbl_wilayah)
        tata_atas.addWidget(grup_wilayah)
        pemisah.addWidget(atas)

        # -- tab ------------------------------------------------------
        self.antrean = AntreanUnduh(self.pengaturan, parent=self)
        self.antrean.tugas_selesai.connect(self._pada_antrean_selesai)
        self.antrean.tugas_gagal.connect(self._pada_antrean_gagal)
        self.halaman_sumber = HalamanSumber(
            self.http,
            self.pengaturan,
            cache=getattr(self.registry, "cache", None),
            antrean=self.antrean,
            iface=self.iface,
        )
        self.halaman_unduh = HalamanUnduh(self.antrean)
        self.tab = QTabWidget(pemisah)
        self.tab.setMinimumHeight(180)
        self.tab.addTab(self.halaman_sumber, "Katalog")
        self.tab.addTab(self.halaman_unduh, "Antrean")
        pemisah.addWidget(self.tab)
        pemisah.setStretchFactor(0, 0)
        pemisah.setStretchFactor(1, 1)
        tata.addWidget(pemisah, 1)

        self.lbl_status = QLabel("Siap.")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setMinimumWidth(0)
        tata.addWidget(self.lbl_status, 0)

        self.cbo_sumber.currentIndexChanged.connect(self._ganti_sumber)
        self.cbo_provinsi.currentIndexChanged.connect(self._ganti_provinsi)
        self.cbo_kabupaten.currentIndexChanged.connect(self._ganti_kabupaten)
        self.cbo_portal.currentIndexChanged.connect(self._ganti_portal)

        gulung_luar.setWidget(isi)
        self.setWidget(gulung_luar)

    def _info(self, teks):
        self.lbl_status.setText(teks)

    # ------------------------------------------------------------------
    # Wilayah -> portal
    # ------------------------------------------------------------------
    def _muat_wilayah(self, pilih_kode=None, pilih_id=None):
        self._wilayah = self.registry.wilayah()
        self._perbarui_ringkasan_simpul()
        self.cbo_provinsi.blockSignals(True)
        self.cbo_provinsi.clear()
        for provinsi in self._wilayah:
            self.cbo_provinsi.addItem(provinsi["nama"])
        self.cbo_provinsi.blockSignals(False)

        target = pilih_kode or self._kode
        indeks = self._indeks_provinsi(target)
        if indeks >= 0 and indeks != self.cbo_provinsi.currentIndex():
            self.cbo_provinsi.blockSignals(True)
            self.cbo_provinsi.setCurrentIndex(indeks)
            self.cbo_provinsi.blockSignals(False)
        self._ganti_sumber(pilih_kode=target, pilih_id=pilih_id)

    def _indeks_provinsi(self, kode):
        kode = str(kode or "").strip()
        if not kode:
            return self.cbo_provinsi.currentIndex()
        for indeks, provinsi in enumerate(self._wilayah):
            if provinsi.get("kode") == kode or provinsi.get("nama") == kode:
                return indeks
            if any(k.get("kode") == kode for k in provinsi.get("kabupaten", [])):
                return indeks
        return -1

    def _nama_provinsi_aktif(self):
        indeks = self.cbo_provinsi.currentIndex()
        if 0 <= indeks < len(self._wilayah):
            return str(self._wilayah[indeks].get("nama") or "")
        return ""

    def _ganti_sumber(self, *_args, pilih_kode=None, pilih_id=None):
        """Terapkan pilihan sumber: geoportal daerah atau layanan nasional.

        Dua sumber ini tidak saling menggantikan: memilih kabupaten tidak pernah
        diam-diam jatuh ke data nasional.
        """
        daerah = (self.cbo_sumber.currentData() or sumber.DAERAH) == sumber.DAERAH
        for widget in (self.cbo_provinsi, self.cbo_kabupaten):
            widget.setEnabled(daerah)
            widget.setVisible(daerah)
        if self._form_w is not None and hasattr(self._form_w, "setRowVisible"):
            self._form_w.setRowVisible(self.cbo_provinsi, daerah)
            self._form_w.setRowVisible(self.cbo_kabupaten, daerah)
        if not daerah:
            self._kode = ""
            self.cbo_kabupaten.blockSignals(True)
            self.cbo_kabupaten.clear()
            self.cbo_kabupaten.blockSignals(False)
            self.lbl_wilayah.setText(
                "Sumber nasional: Ina-GeoID, BIG, dan Atlas ATR/BPN. "
                "Wilayah tidak perlu dipilih."
            )
            self._isi_portal_nasional(pilih_id)
            return
        self._ganti_provinsi(pilih_kode=pilih_kode, pilih_id=pilih_id)

    def _perbarui_ringkasan_simpul(self):
        ringkas = {}
        if hasattr(self.registry, "ringkasan_simpul"):
            try:
                ringkas = self.registry.ringkasan_simpul() or {}
            except Exception:
                LOG.debug("ringkasan_simpul gagal", exc_info=True)
        snapshot = str(ringkas.get("snapshot") or "").strip()
        teks = "Simpul JIGN: %d provinsi · %d kab/kota" % (
            int(ringkas.get("provinsi") or 0),
            int(ringkas.get("kabupaten") or 0),
        )
        teks += " · snapshot %s" % snapshot if snapshot else " · snapshot belum ada"
        self.lbl_simpul.setText(teks)

    @staticmethod
    def _teks_wilayah(kabupaten):
        label = kabupaten["nama"]
        if not kabupaten.get("kode"):
            return label
        badge = LABEL_STATUS.get(kabupaten["status"])
        if badge and kabupaten["status"] != "belum_ada":
            label = "%s  %s" % (label, badge)
        if kabupaten.get("portal"):
            label += " · portal terdaftar"
        elif kabupaten.get("url_simpul"):
            label += " · simpul JIGN"
        else:
            label += " · tanpa portal"
        return label

    def _ganti_provinsi(self, *_args, pilih_kode=None, pilih_id=None):
        indeks = self.cbo_provinsi.currentIndex()
        provinsi = self._wilayah[indeks] if 0 <= indeks < len(self._wilayah) else None
        self.cbo_kabupaten.blockSignals(True)
        self.cbo_kabupaten.clear()
        if provinsi:
            if provinsi.get("portal"):
                self.cbo_kabupaten.addItem(
                    "Provinsi %s · portal provinsi" % provinsi["nama"],
                    {
                        "nama": "Provinsi %s" % provinsi["nama"],
                        "kode": provinsi.get("kode") or "",
                        "tingkat": "provinsi",
                        "portal": list(provinsi["portal"]),
                        "status": "belum_ada",
                    },
                )
            for kabupaten in provinsi["kabupaten"]:
                self.cbo_kabupaten.addItem(
                    self._teks_wilayah(kabupaten), kabupaten
                )
            if pilih_kode:
                for posisi in range(self.cbo_kabupaten.count()):
                    data = self.cbo_kabupaten.itemData(posisi) or {}
                    if data.get("kode") == pilih_kode:
                        self.cbo_kabupaten.setCurrentIndex(posisi)
                        break
        self.cbo_kabupaten.blockSignals(False)
        self._ganti_kabupaten(pilih_id=pilih_id)

    def _ganti_kabupaten(self, *_args, pilih_id=None):
        kabupaten = self.cbo_kabupaten.currentData()
        self._kode = kabupaten["kode"] if kabupaten else ""
        self._isi_portal(self._kode, pilih_id)

    def _isi_portal(self, _kode=None, pilih_id=None):
        """Isi dropdown portal dengan sumber milik wilayah terpilih saja."""
        self.cbo_portal.blockSignals(True)
        self.cbo_portal.clear()
        kabupaten = self.cbo_kabupaten.currentData() or {}
        daftar = sumber.portal_wilayah(
            kabupaten,
            provinsi=self._nama_provinsi_aktif(),
            tingkat=kabupaten.get("tingkat") or None,
        )
        if daftar:
            self.lbl_wilayah.setText(
                "%s: %d portal daerah."
                % (kabupaten.get("nama") or "Wilayah", len(daftar))
            )
            for portal in daftar:
                if portal.get("sumber") == "simpul":
                    portal = sumber.terapkan_deteksi(
                        portal, self.registry.status_tersimpan(portal.get("id"))
                    )
                self.cbo_portal.addItem(self._teks_portal(portal), portal)
        elif kabupaten:
            self.lbl_wilayah.setText(
                "Wilayah ini belum punya geoportal daerah. Pilih Sumber data "
                "Nasional untuk RBI/DEMNAS/Atlas BPN."
            )
        else:
            self.lbl_wilayah.setText("Pilih kabupaten/kota untuk melihat portalnya.")
        self._pilih_portal(pilih_id)
        self.cbo_portal.blockSignals(False)
        self._ganti_portal()

    def _isi_portal_nasional(self, pilih_id=None):
        """Isi dropdown portal dengan layanan nasional, tanpa wilayah."""
        self.cbo_portal.blockSignals(True)
        self.cbo_portal.clear()
        daftar = sumber.portal_nasional(self.registry)
        for portal in daftar:
            self.cbo_portal.addItem(
                self._teks_portal(portal, paksa_tingkat="nasional"), portal
            )
        if not daftar:
            self.lbl_wilayah.setText("Tidak ada portal nasional di daftar.")
        self._pilih_portal(pilih_id)
        self.cbo_portal.blockSignals(False)
        self._ganti_portal()

    def _pilih_portal(self, pilih_id):
        if not pilih_id:
            return
        for posisi in range(self.cbo_portal.count()):
            data = self.cbo_portal.itemData(posisi) or {}
            if data.get("id") == pilih_id:
                self.cbo_portal.setCurrentIndex(posisi)
                break

    def _teks_portal(self, portal, paksa_tingkat=None):
        badge = LABEL_STATUS.get(portal.get("status", "belum_diperiksa"), "")
        asal = ""
        if paksa_tingkat:
            asal = " [%s]" % LABEL_TINGKAT.get(paksa_tingkat, paksa_tingkat)
        elif portal.get("sumber") == "simpul":
            asal = " [simpul]"
        return "%s%s  %s" % (portal.get("nama") or "(tanpa nama)", asal, badge)

    def _ganti_portal(self, *_):
        portal = self.cbo_portal.currentData()
        self.halaman_sumber.set_portal(portal)
        if not portal:
            return
        tipe = portal.get("tipe_efektif") or portal.get("tipe") or "-"
        rincian = ["tipe %s" % tipe, "status %s" % portal.get("status", "belum_diperiksa")]
        if portal.get("versi_terdeteksi"):
            rincian.append("versi %s" % portal["versi_terdeteksi"])
        if portal.get("status_diperiksa"):
            rincian.append("diperiksa %s" % portal["status_diperiksa"])
        if portal.get("pesan_status"):
            rincian.append(portal["pesan_status"])
        self._info("%s: %s." % (portal.get("nama") or "Portal", " · ".join(rincian)))
        if self._perlu_deteksi(portal):
            self._deteksi_portal(portal)

    def _perlu_deteksi(self, portal):
        """Portal simpul yang tipenya belum diketahui dan belum pernah dicoba."""
        if (portal or {}).get("sumber") != "simpul":
            return False
        if portal.get("tipe_efektif") or portal.get("tipe"):
            return False
        return str(portal.get("id") or "") not in self._deteksi_dicoba

    def _deteksi_portal(self, portal):
        """Kenali tipe layanan portal simpul saat pertama kali dipilih.

        Hasilnya disimpan lewat ``registry.simpan_status`` (cache per portal),
        jadi dropdown berikutnya memakai tipe hasil deteksi, bukan tebakan. Kalau
        deteksi gagal, portal tetap ada dan tombol Periksa status bisa dipakai
        ulang secara manual.
        """
        portal_id = str(portal.get("id") or "")
        if not portal_id:
            return
        self._deteksi_dicoba.add(portal_id)
        self._info("Mengenali tipe layanan %s…" % (portal.get("nama") or "portal"))
        self._pekerja.append(
            jalankan(
                periksa_portal,
                self._selesai_deteksi,
                self._gagal_deteksi,
                portal,
                self.http,
                getattr(self.registry, "cache", None),
            )
        )

    def _selesai_deteksi(self, hasil):
        self.registry.simpan_status(
            hasil["portal_id"],
            hasil["status"],
            tipe=hasil.get("tipe"),
            versi=hasil.get("versi"),
            pesan=hasil.get("pesan"),
        )
        # Perbarui entri yang sedang dipilih saja. Membangun ulang dropdown di
        # sini akan mengosongkan katalog dan membatalkan pencarian yang sedang
        # berjalan setiap kali deteksi (yang bisa lambat) selesai.
        terpilih = self.cbo_portal.currentData() or {}
        if not terpilih or terpilih.get("id") != hasil["portal_id"]:
            # Pengguna sudah pindah wilayah sementara deteksi berjalan; hasilnya
            # tetap tersimpan di cache dan akan tampil saat portal itu dipilih lagi.
            return
        baru = sumber.terapkan_deteksi(terpilih, hasil)
        posisi = self.cbo_portal.currentIndex()
        self.cbo_portal.blockSignals(True)
        self.cbo_portal.setItemData(posisi, baru)
        self.cbo_portal.setItemText(posisi, self._teks_portal(baru))
        self.cbo_portal.blockSignals(False)
        self.halaman_sumber.set_portal(baru)
        self._info(
            "%s: tipe %s (%s)%s"
            % (
                baru.get("nama") or hasil["portal_id"],
                hasil.get("tipe") or "tidak dikenali",
                hasil["status"],
                (" — " + hasil["pesan"]) if hasil.get("pesan") else "",
            )
        )

    def _gagal_deteksi(self, pesan):
        self._info(
            "Deteksi tipe portal gagal: %s. Tekan Periksa status untuk mencoba lagi."
            % pesan
        )

    # ------------------------------------------------------------------
    # Aksi portal
    # ------------------------------------------------------------------
    def _periksa_portal_terpilih(self):
        portal = self.cbo_portal.currentData()
        if not portal:
            self._info("Tidak ada portal untuk diperiksa di wilayah ini.")
            return
        self.btn_periksa.setEnabled(False)
        self._info("Memeriksa %s…" % (portal.get("nama") or "portal"))
        cache = getattr(self.registry, "cache", None)
        self._pekerja.append(
            jalankan(
                periksa_portal,
                self._selesai_periksa,
                self._gagal_periksa,
                portal,
                self.http,
                cache,
                True,
            )
        )

    def _selesai_periksa(self, hasil):
        self.btn_periksa.setEnabled(True)
        self.registry.simpan_status(
            hasil["portal_id"],
            hasil["status"],
            tipe=hasil.get("tipe"),
            versi=hasil.get("versi"),
            pesan=hasil.get("pesan"),
        )
        self._muat_wilayah(pilih_kode=self._kode, pilih_id=hasil["portal_id"])
        self._info(
            "%s: %s (%s)%s"
            % (
                hasil["portal_id"],
                hasil["status"],
                hasil.get("tipe") or "tipe tidak dikenali",
                (" — " + hasil["pesan"]) if hasil.get("pesan") else "",
            )
        )

    def _gagal_periksa(self, pesan):
        self.btn_periksa.setEnabled(True)
        self._info("Pemeriksaan gagal: %s" % pesan)

    def _tambah_portal(self):
        dialog = DialogPortal(
            self.registry, self.http, self.pengaturan, parent=self
        )
        dijalankan = dialog.exec() if hasattr(dialog, "exec") else dialog.exec_()
        if dijalankan != QDialog.Accepted:
            return
        portal = dialog.portal_tersimpan or {}
        self._muat_wilayah(
            pilih_kode=portal.get("kode_wilayah"), pilih_id=portal.get("id")
        )
        self._info(
            "Portal '%s' ditambahkan. Tekan Periksa status untuk mengenali tipenya."
            % (portal.get("nama") or "-")
        )

    def _perbarui_simpul(self):
        self.btn_harvest.setEnabled(False)
        self._info("Memperbarui daftar simpul jaringan…")
        sumber_jign = str(self.pengaturan.get("jign_harvest_url") or "")
        wilayah_snapshot = self.registry.wilayah()
        prov_snapshot = self.registry.portal_tingkat("provinsi")
        self._pekerja.append(
            jalankan(
                kumpulkan_kandidat,
                self._selesai_harvest,
                self._gagal_harvest,
                self.http,
                wilayah_snapshot,
                prov_snapshot,
                sumber_jign,
            )
        )

    def _selesai_harvest(self, ringkas):
        self.btn_harvest.setEnabled(True)
        ringkas = dict(ringkas or {})
        if "kandidat" in ringkas and "ditambah" not in ringkas:
            gabung = self.registry.gabung_harvest(ringkas["kandidat"])
            ringkas = {
                "ditambah": gabung["ditambah"],
                "diperbarui": gabung["diperbarui"],
                "dilewati": gabung["dilewati"],
                "galat": ringkas.get("galat") or [],
            }
        self._muat_wilayah(pilih_kode=self._kode)
        galat = ringkas.get("galat") or []
        ditambah = int(ringkas.get("ditambah") or 0)
        diperbarui = int(ringkas.get("diperbarui") or 0)
        dilewati = int(ringkas.get("dilewati") or 0)
        if galat and not ditambah and not diperbarui and not dilewati:
            self._info(galat[0])
            return
        catatan = (" · %d catatan sumber" % len(galat)) if galat else ""
        self._info(
            "Daftar simpul diperbarui: %d ditambah, %d diperbarui, %d dilewati%s."
            % (ditambah, diperbarui, dilewati, catatan)
        )

    def _gagal_harvest(self, pesan):
        self.btn_harvest.setEnabled(True)
        self._info("Pembaruan simpul gagal: %s" % pesan)

    def _muat_hasil_ke_kanvas(self, path, judul):
        """Muat berkas hasil unduhan (.gpkg / .tif) ke proyek QGIS di thread UI."""
        teks_path = str(path or "").strip()
        if not teks_path:
            return False
        nama = str(judul or "").strip() or "Hasil unduhan"
        kecil = teks_path.lower()
        if kecil.endswith((".tif", ".tiff")):
            layer = QgsRasterLayer(teks_path, nama, "gdal")
            if layer.isValid():
                QgsProject.instance().addMapLayer(layer)
                return True
            return False
        if kecil.endswith(".gpkg"):
            nama_target = geopackage.nama_layer_aman(nama)
            kandidat = [nama_target]
            try:
                from osgeo import ogr

                ds = ogr.Open(teks_path)
                if ds is not None:
                    try:
                        semua = [
                            ds.GetLayerByIndex(i).GetName()
                            for i in range(ds.GetLayerCount())
                        ]
                        vektor = [n for n in semua if n != geopackage.NAMA_TABEL_META]
                        if nama_target not in vektor and vektor:
                            kandidat = [vektor[-1]]
                    finally:
                        ds = None
            except Exception:
                LOG.debug("Gagal membaca daftar layer GPKG %s", teks_path, exc_info=True)
            for lyr_name in kandidat:
                layer = QgsVectorLayer(
                    "%s|layername=%s" % (teks_path, lyr_name), nama, "ogr"
                )
                if layer.isValid():
                    QgsProject.instance().addMapLayer(layer)
                    return True
        return False

    def _pada_antrean_selesai(self, tugas_id, path):
        tugas = self.antrean.per_id(tugas_id) if self.antrean is not None else None
        ket = ""
        dimuat = False
        if tugas:
            ket = " (%s)" % (tugas.get("atribusi_teks") or tugas.get("lisensi") or "lihat atribusi.txt")
            if tugas.get("auto_muat"):
                dimuat = self._muat_hasil_ke_kanvas(path, tugas.get("judul"))
        status_muat = " · dimuat ke kanvas" if dimuat else ""
        self._info(
            "Unduhan selesai: %s%s%s. Data publik untuk analisis, bukan alat bukti hukum."
            % (path, status_muat, ket)
        )

    def _pada_antrean_gagal(self, _tugas_id, pesan):
        self._info("Unduhan gagal: %s" % pesan)

    # ------------------------------------------------------------------
    # Pembersihan saat plugin di-unload
    # ------------------------------------------------------------------
    def bersihkan(self):
        if hasattr(self, "halaman_sumber") and self.halaman_sumber is not None:
            self.halaman_sumber.bersihkan()
        if hasattr(self, "antrean") and self.antrean is not None:
            self.antrean.matikan()
        # ``_pekerja`` sengaja tidak dikosongkan: kalau ada tugas yang masih
        # berjalan, referensinya harus tetap hidup sampai signal terkirim.
        # Qt memutus koneksi sendiri saat panel dihapus, jadi tidak ada slot
        # yang dipanggil pada objek mati.
