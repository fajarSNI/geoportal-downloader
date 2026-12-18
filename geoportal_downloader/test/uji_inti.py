"""Uji offline untuk core: deteksi, registry, cache, dan pemetaan error.

Jalankan tanpa QGIS:  python test/uji_inti.py   (atau: make uji)
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.detect import deteksi, periksa_portal  # noqa: E402
from geoportal_downloader.core.errors import (  # noqa: E402
    KesalahanHttp,
    KonfigurasiTidakValid,
    PortalTidakDikenal,
    WaktuHabis,
    status_dari_kesalahan,
    status_wilayah,
)
from geoportal_downloader.core.registry import (  # noqa: E402
    Registry,
    id_dari_nama,
    lokasi_bawaan,
    lokasi_wilayah,
    normalisasi_kode,
)


class ResponsPalsu:
    def __init__(self, kode_status=200, teks="", url="http://contoh.test"):
        self.kode_status = kode_status
        self.teks = teks
        self.url = url
        self.headers = {}

    @property
    def ok(self):
        return 200 <= self.kode_status < 300

    def json(self):
        return json.loads(self.teks)


class HttpPalsu:
    def __init__(self, peta):
        self.peta = peta
        self.dipanggil = []

    def ambil(self, url, params=None, timeout=None, headers=None, metode="GET"):
        self.dipanggil.append(url)
        for potongan, nilai in self.peta.items():
            if potongan in url:
                if isinstance(nilai, Exception):
                    raise nilai
                return nilai
        return ResponsPalsu(404, "", url)


def _cache():
    return Cache(penyimpan=PenyimpanMemori())


class UjiDeteksi(unittest.TestCase):
    def test_geonode(self):
        http = HttpPalsu(
            {"api/v2/datasets": ResponsPalsu(200, json.dumps({"datasets": [], "total": 0}))}
        )
        hasil = deteksi("https://contoh.test", http=http, cache=None)
        self.assertEqual(hasil.tipe, "geonode")
        self.assertEqual(hasil.status, "ok")
        self.assertEqual(hasil.status_wilayah, "aktif")

    def test_arcgis_rest_dengan_versi(self):
        http = HttpPalsu(
            {
                "rest/services": ResponsPalsu(
                    200, json.dumps({"currentVersion": 10.81, "folders": []})
                )
            }
        )
        hasil = deteksi("https://contoh.test/", http=http, cache=None)
        self.assertEqual(hasil.tipe, "arcgis_rest")
        self.assertEqual(hasil.versi, "10.81")

    def test_arcgis_enterprise_server_path(self):
        http = HttpPalsu(
            {
                "server/rest/services": ResponsPalsu(
                    200, json.dumps({"currentVersion": 10.71, "folders": ["RDTR"]})
                )
            }
        )
        hasil = deteksi("https://geoportal.contoh.go.id", http=http, cache=None)
        self.assertEqual(hasil.tipe, "arcgis_rest")
        self.assertEqual(hasil.versi, "10.71")

    def test_wms_generik(self):
        xml = (
            '<?xml version="1.0"?><WMS_Capabilities version="1.3.0" '
            'xmlns="http://www.opengis.net/wms"></WMS_Capabilities>'
        )
        http = HttpPalsu({"geoserver/ows": ResponsPalsu(200, xml)})
        hasil = deteksi("https://contoh.test/geoservis", http=http, cache=None)
        self.assertEqual(hasil.tipe, "ogc_generic")
        self.assertEqual(hasil.versi, "1.3.0")

    def test_login(self):
        http = HttpPalsu({"": ResponsPalsu(401, "")})
        hasil = deteksi("https://contoh.test", http=http, cache=None)
        self.assertEqual(hasil.status, "login")
        self.assertEqual(hasil.tipe, "")
        self.assertEqual(hasil.status_wilayah, "login")

    def test_timeout(self):
        http = HttpPalsu({"": WaktuHabis("habis")})
        hasil = deteksi("https://contoh.test", http=http, cache=None)
        self.assertEqual(hasil.status, "timeout")
        self.assertEqual(hasil.status_wilayah, "offline")

    def test_gagal(self):
        http = HttpPalsu({"": ResponsPalsu(500, "rusak")})
        hasil = deteksi("https://contoh.test", http=http, cache=None)
        self.assertEqual(hasil.status, "gagal")

    def test_cache_per_domain(self):
        cache = _cache()
        http = HttpPalsu(
            {"api/v2/datasets": ResponsPalsu(200, json.dumps({"datasets": []}))}
        )
        pertama = deteksi("https://contoh.test", http=http, cache=cache)
        jumlah_panggilan = len(http.dipanggil)
        kedua = deteksi("https://contoh.test", http=http, cache=cache)
        self.assertTrue(pertama.dikenali)
        self.assertTrue(kedua.dari_cache)
        self.assertEqual(len(http.dipanggil), jumlah_panggilan)
        deteksi("https://contoh.test", http=http, cache=cache, paksa=True)
        self.assertGreater(len(http.dipanggil), jumlah_panggilan)

    def test_url_tidak_sah(self):
        with self.assertRaises(KonfigurasiTidakValid):
            deteksi("contoh.test", http=HttpPalsu({}), cache=None)

    def test_periksa_portal_tanpa_adapter(self):
        hasil = periksa_portal(
            {"id": "kab-x", "url": "https://contoh.test", "tipe": "ogc_generic"},
            http=HttpPalsu({"": ResponsPalsu(503, "")}),
            cache=_cache(),
            paksa=True,
        )
        self.assertEqual(hasil["portal_id"], "kab-x")
        self.assertEqual(hasil["status"], "offline")
        self.assertEqual(hasil["status_adapter"], "gagal")


class UjiRegistry(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="geoportal-uji-")
        self.jalur_pengguna = os.path.join(self.folder, "portals_pengguna.json")
        self.cache = _cache()
        self.registry = Registry(
            jalur_bawaan=lokasi_bawaan(),
            jalur_pengguna=self.jalur_pengguna,
            jalur_wilayah=lokasi_wilayah(),
            cache=self.cache,
        )

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_bawaan_dimuat(self):
        semua = self.registry.semua()
        id_semua = {p["id"] for p in semua}
        self.assertIn("big-rbi", id_semua)
        self.assertIn("atrbpn-atlas", id_semua)
        self.assertIn("kab-bogor", id_semua)
        self.assertGreaterEqual(len(semua), 25)
        for portal in semua:
            self.assertIn("tipe_efektif", portal)

    def test_wilayah_belum_ada_dan_cadangan(self):
        self.assertEqual(self.registry.portal_wilayah("6304"), [])
        wilayah = {p["nama"]: p for p in self.registry.wilayah()}
        kalsel = wilayah["Kalimantan Selatan"]
        barito = [k for k in kalsel["kabupaten"] if k["kode"] == "6304"][0]
        self.assertEqual(barito["status"], "belum_ada")

        cadangan = self.registry.cadangan_wilayah("6304")
        tingkat = [c["tingkat"] for c in cadangan]
        self.assertIn("nasional", tingkat)
        nasional = [c for c in cadangan if c["tingkat"] == "nasional"][0]
        self.assertIn("big-rbi", {p["id"] for p in nasional["portal"]})

    def test_tambah_portal_dan_muncul_di_wilayah(self):
        portal = self.registry.tambah(
            {
                "nama": "Geoportal Kabupaten Barito Kuala",
                "url": "https://contoh.test",
                "tipe": "ogc_generic",
                "tingkat": "kabupaten",
                "provinsi": "Kalimantan Selatan",
                "wilayah": "Kabupaten Barito Kuala",
                "kode_wilayah": "6304",
            }
        )
        self.assertEqual(portal["id"], "geoportal-kabupaten-barito-kuala")
        self.assertEqual(portal["status"], "belum_diperiksa")

        terdaftar = self.registry.portal_wilayah("63.04")
        self.assertEqual(len(terdaftar), 1)
        self.assertEqual(terdaftar[0]["id"], portal["id"])

        wilayah = {p["nama"]: p for p in self.registry.wilayah()}
        barito = [
            k
            for k in wilayah["Kalimantan Selatan"]["kabupaten"]
            if k["kode"] == "6304"
        ][0]
        self.assertEqual(barito["status"], "belum_diperiksa")

        # tersimpan ke berkas dan terbaca lagi oleh Registry baru
        baru = Registry(
            jalur_bawaan=lokasi_bawaan(),
            jalur_pengguna=self.jalur_pengguna,
            jalur_wilayah=lokasi_wilayah(),
            cache=self.cache,
        )
        self.assertIsNotNone(baru.per_id(portal["id"]))

    def test_validasi(self):
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.tambah({"nama": "", "url": "https://x.test", "tipe": "ogc_generic"})
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.tambah(
                {"nama": "X", "url": "ftp://x.test", "tipe": "ogc_generic"}
            )
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.tambah(
                {"nama": "X", "url": "https://x.test", "tipe": "tidak_ada"}
            )
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.tambah(
                {
                    "nama": "X",
                    "url": "https://x.test",
                    "tipe": "ogc_generic",
                    "tingkat": "kabupaten",
                }
            )
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.tambah(
                {
                    "id": "big-rbi",
                    "nama": "Duplikat",
                    "url": "https://x.test",
                    "tipe": "ogc_generic",
                }
            )

    def test_perbarui_dan_hapus(self):
        portal = self.registry.tambah(
            {
                "nama": "Uji",
                "url": "https://x.test",
                "tipe": "ogc_generic",
                "tingkat": "nasional",
            }
        )
        diubah = self.registry.perbarui(portal["id"], {"nama": "Uji Baru", "url": "https://y.test"})
        self.assertEqual(diubah["nama"], "Uji Baru")
        self.assertEqual(diubah["url"], "https://y.test")

        self.assertTrue(self.registry.hapus(portal["id"]))
        self.assertIsNone(self.registry.per_id(portal["id"]))
        with self.assertRaises(KonfigurasiTidakValid):
            self.registry.hapus("big-rbi")
        with self.assertRaises(PortalTidakDikenal):
            self.registry.perbarui("tidak-ada", {"nama": "X"})

    def test_status_cache_menimpa_entri(self):
        self.registry.simpan_status(
            "kab-agam", "aktif", tipe="geonode", versi="4.1", pesan="ok"
        )
        portal = self.registry.per_id("kab-agam")
        self.assertEqual(portal["status"], "aktif")
        self.assertEqual(portal["tipe_terdeteksi"], "geonode")
        self.assertEqual(portal["tipe_efektif"], "geonode")
        self.assertIsNotNone(portal["status_diperiksa"])


class UjiUtilitas(unittest.TestCase):
    def test_normalisasi_kode(self):
        self.assertEqual(normalisasi_kode("13.07"), "1307")
        self.assertEqual(normalisasi_kode(1307), "1307")
        self.assertEqual(normalisasi_kode(None), "")

    def test_id_dari_nama(self):
        self.assertEqual(id_dari_nama("Geoportal Kabupaten Agam"), "geoportal-kabupaten-agam")
        self.assertEqual(id_dari_nama(""), "portal")

    def test_pemetaan_status(self):
        self.assertEqual(status_wilayah("ok"), "aktif")
        self.assertEqual(status_wilayah("login"), "login")
        self.assertEqual(status_wilayah("timeout"), "offline")
        self.assertEqual(status_wilayah("ngawur"), "offline")
        self.assertEqual(status_dari_kesalahan(KesalahanHttp(401)), "login")
        self.assertEqual(status_dari_kesalahan(WaktuHabis()), "timeout")
        self.assertEqual(status_dari_kesalahan(RuntimeError("x")), "gagal")


class UjiCache(unittest.TestCase):
    def test_simpan_dan_ambil(self):
        cache = _cache()
        cache.simpan("a", {"nilai": 1})
        self.assertEqual(cache.ambil("a"), {"nilai": 1})
        cache.hapus("a")
        self.assertIsNone(cache.ambil("a"))

    def test_kedaluwarsa(self):
        cache = _cache()
        cache.simpan("a", 1, ttl_detik=-1)
        self.assertIsNone(cache.ambil("a"))

    def test_isi_rusak(self):
        penyimpan = PenyimpanMemori()
        cache = Cache(penyimpan=penyimpan)
        penyimpan.tulis("a", "bukan json")
        self.assertIsNone(cache.ambil("a"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
