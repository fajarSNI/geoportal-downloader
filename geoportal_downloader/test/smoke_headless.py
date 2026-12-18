"""Smoke test headless fase 1-2: plugin, panel, wilayah, AOI, dialog portal.

Butuh PyQGIS, dijalankan tanpa jendela (offscreen). Contoh di Windows:

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_headless.py

Skrip tidak menyentuh berkas portal pengguna di profil QGIS: Registry diuji
dengan berkas sementara di folder temp.
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsRectangle, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.detect import periksa_portal  # noqa: E402
from geoportal_downloader.core.http import HttpClient  # noqa: E402
from geoportal_downloader.core.registry import Registry, lokasi_bawaan  # noqa: E402
from geoportal_downloader.plugin import GeoportalDownloaderPlugin  # noqa: E402
from geoportal_downloader.ui.dialog_portal import DialogPortal  # noqa: E402

LULUS = []
GAGAL = []


def cek(nama, syarat, keterangan=""):
    if syarat:
        LULUS.append(nama)
        print("  ok   %s" % nama)
    else:
        GAGAL.append(nama)
        print("  GAGAL %s %s" % (nama, keterangan))


class IfacePalsu:
    """Bagian ``iface`` QGIS yang benar-benar dipakai plugin."""

    def __init__(self):
        self.win = QMainWindow()
        self.canvas = QgsMapCanvas()
        self.win.setCentralWidget(self.canvas)
        self.ikon = []

    def mainWindow(self):  # noqa: N802
        return self.win

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def addToolBarIcon(self, aksi):  # noqa: N802
        self.ikon.append(aksi)

    def removeToolBarIcon(self, aksi):  # noqa: N802
        if aksi in self.ikon:
            self.ikon.remove(aksi)

    def addPluginToWebMenu(self, menu, aksi):  # noqa: N802
        pass

    def removePluginWebMenu(self, menu, aksi):  # noqa: N802
        pass


def indeks_kabupaten(panel, kode):
    for posisi in range(panel.cbo_kabupaten.count()):
        data = panel.cbo_kabupaten.itemData(posisi) or {}
        if data.get("kode") == kode:
            return posisi
    return -1


def teks_semua(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def main():
    app = QgsApplication([], False)
    app.initQgis()
    try:
        iface = IfacePalsu()

        # -- plugin: initGui/unload dan panel dibuat malas ----------------
        plugin = GeoportalDownloaderPlugin(iface)
        plugin.initGui()
        cek("initGui membuat aksi", plugin.aksi is not None)
        cek("panel belum dibuat sebelum diklik", plugin.panel is None)
        plugin._tampilkan(True)
        panel = plugin.panel
        cek("panel terbuka", panel is not None)
        cek("panel terdaftar sebagai dock", panel.parent() is iface.win)
        from qgis.PyQt.QtWidgets import QScrollArea
        cek(
            "panel dibungkus outer QScrollArea resizable",
            isinstance(panel.widget(), QScrollArea) and panel.widget().widgetResizable(),
        )
        cek("tab daftar punya minimumHeight >= 140", panel.tab.minimumHeight() >= 140)
        cek(
            "tombol utama punya tooltip",
            all(
                bool(btn.toolTip())
                for btn in (
                    panel.btn_periksa,
                    panel.btn_tambah,
                    panel.btn_harvest,
                )
            ),
        )

        # -- wilayah: provinsi/kabupaten dari config ----------------------
        cek("provinsi terisi", panel.cbo_provinsi.count() > 0)

        # Pilih Kalimantan Selatan lewat Barito Kuala (kode 6304).
        wilayah = panel.registry.wilayah()
        indeks_prov = next(
            (
                i
                for i, prov in enumerate(wilayah)
                if any(k["kode"] == "6304" for k in prov["kabupaten"])
            ),
            -1,
        )
        cek("provinsi Kalimantan Selatan ada", indeks_prov >= 0)
        panel.cbo_provinsi.setCurrentIndex(indeks_prov)
        posisi = indeks_kabupaten(panel, "6304")
        cek("Barito Kuala ada di dropdown", posisi >= 0)
        panel.cbo_kabupaten.setCurrentIndex(posisi)
        cek(
            "wilayah memakai geoportal daerahnya sendiri",
            "portal daerah" in panel.lbl_wilayah.text(),
            panel.lbl_wilayah.text(),
        )
        cek(
            "ringkasan simpul JIGN tampil",
            "Simpul JIGN:" in panel.lbl_simpul.text()
            and "snapshot" in panel.lbl_simpul.text(),
            panel.lbl_simpul.text(),
        )
        cek(
            "dropdown kabupaten menandai sumber simpul",
            any("simpul JIGN" in t for t in teks_semua(panel.cbo_kabupaten)),
            str(teks_semua(panel.cbo_kabupaten)[:4]),
        )
        cek(
            "dropdown portal berisi simpul JIGN wilayah itu",
            panel.cbo_portal.count() == 1
            and (panel.cbo_portal.itemData(0) or {}).get("id") == "simpul-6304",
            str(teks_semua(panel.cbo_portal)),
        )
        cek(
            "tidak ada fallback nasional saat wilayah dipilih",
            not any("[nasional]" in t for t in teks_semua(panel.cbo_portal)),
            str(teks_semua(panel.cbo_portal)),
        )
        cek(
            "setiap wilayah punya portal atau simpul",
            all("tanpa portal" not in t for t in teks_semua(panel.cbo_kabupaten)),
            str(teks_semua(panel.cbo_kabupaten)[:6]),
        )
        cek("panel utama tanpa kontrol AOI permanen", not hasattr(panel, "lbl_aoi"))

        from geoportal_downloader.core.adapter import BaseAdapter
        from geoportal_downloader.adapters import big_demnas

        cek(
            "BaseAdapter default tawarkan_aoi False",
            BaseAdapter({"id": "contoh", "url": "https://example.invalid"}).tawarkan_aoi() is False,
        )
        cek(
            "big_demnas tawarkan_aoi True",
            big_demnas.Adapter({"id": "big-demnas", "url": "https://example.invalid"}).tawarkan_aoi() is True,
        )

        # -- dua sumber: daerah vs nasional -------------------------------
        panel.cbo_sumber.setCurrentIndex(panel.cbo_sumber.findData("nasional"))
        cek(
            "mode nasional menyembunyikan pilihan wilayah",
            panel.cbo_provinsi.isHidden() and panel.cbo_kabupaten.isHidden(),
        )
        cek(
            "mode nasional menawarkan layanan nasional",
            panel.cbo_portal.count() >= 3
            and any("[nasional]" in t for t in teks_semua(panel.cbo_portal)),
            str(teks_semua(panel.cbo_portal)),
        )
        panel.cbo_sumber.setCurrentIndex(panel.cbo_sumber.findData("daerah"))
        cek(
            "kembali ke daerah memunculkan pilihan wilayah",
            not panel.cbo_provinsi.isHidden() and not panel.cbo_kabupaten.isHidden(),
        )
        indeks_dki = next(
            i for i, prov in enumerate(panel.registry.wilayah()) if prov["kode"] == "31"
        )
        panel.cbo_provinsi.setCurrentIndex(indeks_dki)
        cek(
            "DKI menampilkan portal tingkat provinsi",
            panel.cbo_kabupaten.count() > 0
            and "portal provinsi" in panel.cbo_kabupaten.itemText(0),
            panel.cbo_kabupaten.itemText(0) if panel.cbo_kabupaten.count() else "-",
        )
        panel.cbo_provinsi.setCurrentIndex(indeks_prov)

        # -- katalog: adapter tersedia vs tipe yang belum ada --------------
        portal = panel.cbo_portal.currentData()
        panel._ganti_portal()
        halaman = panel.halaman_sumber
        cek("portal terpilih diteruskan ke katalog", halaman._portal is not None)
        cek("portal cadangan bisa diperiksa", portal is not None)

        halaman.set_portal(
            {
                "id": "big-rbi",
                "nama": "BIG — RBI Tematik",
                "tipe": "big_rbi",
                "url": "https://geoservices.big.go.id/rbi/rest/services",
            }
        )
        cek("adapter BIG RBI tersedia sejak fase 3", halaman._adapter is not None)
        cek("tombol Cari hidup untuk portal ber-adapter", halaman.btn_cari.isEnabled())
        cek("adapter RBI mengaku bisa mengunduh", halaman._adapter.dukung_unduh() is True)

        halaman.set_portal({"id": "uji-geonode", "nama": "Uji GeoNode", "tipe": "geonode"})
        cek("adapter GeoNode tersedia sejak fase 4", halaman._adapter is not None)
        cek("tombol Cari hidup untuk GeoNode", halaman.btn_cari.isEnabled())

        halaman.set_portal({"id": "uji-stub", "nama": "Uji Tak Dikenal", "tipe": "tidak_dikenal"})
        cek(
            "katalog menyebut adapter belum ada",
            "belum tersedia" in halaman.lbl_info.text(),
            halaman.lbl_info.text(),
        )
        cek("tombol Cari mati tanpa adapter", not halaman.btn_cari.isEnabled())
        cek("adapter benar-benar None untuk tipe tanpa implementasi", halaman._adapter is None)

        # -- DialogAoi (khusus DEMNAS): tanpa AOI, GeoJSON, layer, kanvas --
        from geoportal_downloader.ui.dialog_aoi import DialogAoi

        dialog_aoi = DialogAoi(iface=iface, pengaturan={"aoi_maks_derajat_persegi": 0.25})
        cek(
            "tombol DialogAoi punya tooltip",
            all(
                bool(btn.toolTip())
                for btn in (dialog_aoi.btn_kanvas, dialog_aoi.btn_layer, dialog_aoi.btn_tempel)
            ),
        )
        dialog_aoi._terima()
        cek("DialogAoi default mengembalikan tanpa AOI (None)", dialog_aoi.aoi_terpilih is None)

        jalur = os.path.join(os.path.dirname(__file__), "data", "aoi_kecil.geojson")
        with open(jalur, encoding="utf-8") as berkas:
            teks = berkas.read()
        aoi = modul_aoi.dari_teks(teks)
        dialog_aoi.rad_pakai_aoi.setChecked(True)
        dialog_aoi._pasang_aoi(aoi)
        dialog_aoi._terima()
        cek("DialogAoi menerima AOI dari GeoJSON", dialog_aoi.aoi_terpilih is aoi)

        layer = QgsVectorLayer(
            "Polygon?crs=EPSG:4326&field=nama:string",
            "uji",
            "memory",
        )
        fitur = modul_aoi.dari_teks("POLYGON((100.35 -0.92, 100.37 -0.92, 100.37 -0.9, 100.35 -0.9, 100.35 -0.92))")
        from qgis.core import QgsFeature, QgsGeometry

        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(fitur.wkt))
        layer.dataProvider().addFeatures([f])
        layer.updateExtents()
        from qgis.core import QgsProject

        QgsProject.instance().addMapLayer(layer)
        dialog_aoi._muat_layer()
        dialog_aoi.cbo_layer.setCurrentIndex(dialog_aoi.cbo_layer.findData(layer.id()))
        dialog_aoi._ambil_dari_layer()
        dialog_aoi._terima()
        cek(
            "DialogAoi ambil AOI dari layer",
            dialog_aoi.aoi_terpilih is not None and "layer uji" in dialog_aoi.aoi_terpilih.sumber,
        )

        iface.canvas.setExtent(QgsRectangle(100.30, -0.95, 100.40, -0.85))
        dialog_aoi._ambil_dari_kanvas()
        dialog_aoi._terima()
        cek(
            "DialogAoi ambil AOI dari kanvas",
            dialog_aoi.aoi_terpilih is not None and dialog_aoi.aoi_terpilih.sumber == "kanvas",
        )

        # -- periksa_portal tanpa jaringan: URL tidak sah ------------------
        hasil = periksa_portal(
            {"id": "uji", "url": "bukan-url", "tipe": "ogc_generic"},
            HttpClient(jeda_detik=0),
            None,
            True,
        )
        cek("URL tidak sah jadi status offline", hasil["status"] == "offline", str(hasil))
        cek("pesan kesalahan manusiawi", "http" in hasil["pesan"].lower(), hasil["pesan"])

        # -- dialog tambah portal ------------------------------------------
        with tempfile.TemporaryDirectory() as temp:
            jalur_pengguna = os.path.join(temp, "portals_pengguna.json")
            registry = Registry(jalur_bawaan=lokasi_bawaan(), jalur_pengguna=jalur_pengguna)
            dialog = DialogPortal(registry, HttpClient(jeda_detik=0), {})
            dialog.entri_nama.setText("Geoportal Kabupaten Barito Kuala")
            dialog.entri_url.setText("https://geoportal.baritokualakab.go.id")
            dialog.entri_wilayah.setText("Kabupaten Barito Kuala")
            dialog.entri_provinsi.setText("Kalimantan Selatan")
            dialog.entri_kode.setText("6304")
            dialog._simpan()
            cek("dialog menyimpan portal", dialog.portal_tersimpan is not None)
            cek("berkas pengguna tertulis", os.path.exists(jalur_pengguna))
            cek(
                "portal baru muncul di wilayahnya",
                any(p["id"] == dialog.portal_tersimpan["id"] for p in registry.portal_wilayah("6304")),
            )

        # -- antrean unduhan & tombol harvest (fase 6) ----------------------
        from qgis.PyQt.QtCore import QEventLoop
        from geoportal_downloader.core.downloader import AntreanUnduh

        cek("panel punya AntreanUnduh", isinstance(getattr(panel, "antrean", None), AntreanUnduh))
        cek(
            "HalamanSumber terhubung ke antrean",
            getattr(halaman, "_antrean", None) is getattr(panel, "antrean", None),
        )
        cek("tombol Perbarui simpul ada dan aktif", hasattr(panel, "btn_harvest") and panel.btn_harvest.isEnabled())

        cek(
            "saran nama file mengikuti judul sumber",
            halaman._saran_tujuan({"judul": "Batas Desa Temanggung"}, ".gpkg")
            == "batas_desa_temanggung.gpkg",
        )
        cek(
            "opsi auto-muat tersedia dan aktif baku",
            hasattr(halaman, "chk_auto_muat")
            and halaman.chk_auto_muat.isChecked()
            and bool(halaman.chk_auto_muat.toolTip()),
        )

        class _AdapterUjiAntre:
            portal = {"id": "uji", "nama": "Portal Uji"}
            portal_id = "uji"

            def unduh(self, item, aoi_arg, tujuan, progres=None):
                from geoportal_downloader.core import geopackage as _gp

                _gp.tulis_vektor(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {"nama": "a"},
                                "geometry": {
                                    "type": "Polygon",
                                    "coordinates": [[
                                        [100.35, -0.92],
                                        [100.37, -0.92],
                                        [100.37, -0.90],
                                        [100.35, -0.90],
                                        [100.35, -0.92],
                                    ]],
                                },
                            }
                        ],
                    },
                    tujuan,
                    _gp.nama_layer_aman(item["judul"]),
                    crs="EPSG:4326",
                )
                if progres:
                    progres(1.0, "ok")
                return tujuan

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp_antre:
            tujuan_gpkg = os.path.join(temp_antre, "layer_uji.gpkg")
            jumlah_awal = len(QgsProject.instance().mapLayers())
            tid = panel.antrean.tambah(
                _AdapterUjiAntre(),
                {"id": "1", "judul": "Layer Uji"},
                None,
                tujuan_gpkg,
                auto_muat=True,
            )
            cek("HalamanUnduh membuat baris untuk tugas", tid in panel.halaman_unduh._baris)
            import time as _time
            tenggat = _time.monotonic() + 5.0
            while _time.monotonic() < tenggat:
                QgsApplication.processEvents(QEventLoop.AllEvents, 50)
                daftar_t = panel.antrean.daftar()
                if daftar_t and daftar_t[0]["status"] == "selesai":
                    break
                _time.sleep(0.02)
            cek(
                "auto-muat menambahkan layer ke proyek setelah unduh selesai",
                len(QgsProject.instance().mapLayers()) == jumlah_awal + 1,
            )
            QgsProject.instance().removeAllMapLayers()
        cek(
            "HalamanUnduh memperbarui progres 100% saat selesai",
            panel.halaman_unduh.progres.value() == 100 and "selesai" in panel.halaman_unduh.lbl_antrean.text(),
            panel.halaman_unduh.lbl_antrean.text(),
        )
        panel.halaman_unduh._bersihkan()
        cek("tombol Bersihkan selesai mengosongkan antrean", not panel.antrean.daftar())

        if hasattr(panel, "_selesai_harvest"):
            panel._selesai_harvest({"ditambah": 1, "diperbarui": 0, "dilewati": 2, "galat": []})
            cek(
                "ringkasan harvest tampil di status",
                "1" in panel.lbl_status.text() and "simpul" in panel.lbl_status.text().lower(),
                panel.lbl_status.text(),
            )
        else:
            cek("ringkasan harvest tampil di status", False, "_selesai_harvest belum ada")

        # -- unload ---------------------------------------------------------
        plugin.unload()
        cek("unload menghapus panel", plugin.panel is None)
        cek("unload menghapus aksi", plugin.aksi is None and not iface.ikon)
        QgsProject.instance().removeAllMapLayers()
    finally:
        app.exitQgis()

    print("\n%d lulus, %d gagal" % (len(LULUS), len(GAGAL)))
    return 0 if not GAGAL else 1


if __name__ == "__main__":
    sys.exit(main())
