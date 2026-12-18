"""Uji offline untuk harvest simpul JIGN/provinsi dan merge aman ke Registry.

Jalankan tanpa QGIS:  python test/uji_harvest.py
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
from geoportal_downloader.core.errors import WaktuHabis  # noqa: E402
from geoportal_downloader.core.harvest import (  # noqa: E402
    ambil_jign,
    ambil_remote_provinsi,
    harvest_semua,
    kumpulkan_kandidat,
    normalisasi_url,
)
from geoportal_downloader.core.registry import (  # noqa: E402
    Registry,
    lokasi_bawaan,
    lokasi_wilayah,
)


class ResponsPalsu:
    def __init__(self, kode_status=200, teks="", url="https://contoh.test"):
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

    def ambil(self, url, params=None, timeout=None, headers=None, metode="GET", data=None):
        self.dipanggil.append((url, dict(params or {})))
        for potongan, nilai in self.peta.items():
            if potongan in url:
                if isinstance(nilai, Exception):
                    raise nilai
                return nilai
        return ResponsPalsu(404, "", url)


class UjiHarvest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="geoportal-harvest-")
        self.jalur_pengguna = os.path.join(self.folder, "portals_pengguna.json")
        self.registry = Registry(
            jalur_bawaan=lokasi_bawaan(),
            jalur_pengguna=self.jalur_pengguna,
            jalur_wilayah=lokasi_wilayah(),
            cache=Cache(penyimpan=PenyimpanMemori()),
        )

    def tearDown(self):
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_normalisasi_url(self):
        self.assertEqual(
            normalisasi_url("HTTPS://Geoportal.HSU.go.id/geoservis/"),
            "https://geoportal.hsu.go.id/geoservis",
        )
        self.assertEqual(normalisasi_url("ftp://tidak-sah.test"), "")

    def test_jign_json_normalisasi_dan_bps(self):
        payload = {
            "simpul": [
                {
                    "nama": "Geoportal Kabupaten Barito Kuala",
                    "url": "https://geoportal.baritokualakab.go.id/",
                    "provinsi": "Kalimantan Selatan",
                    "wilayah": "Kabupaten Barito Kuala",
                    "tingkat": "kabupaten",
                },
                {
                    "name": "Simpul Provinsi Jawa Barat",
                    "domain": "https://geoportal.jabarprov.go.id/geoserver/ows",
                    "kode_bps": "32",
                    "tingkat": "provinsi",
                    "provinsi": "Jawa Barat",
                },
                {
                    "nama": "URL Lokal Tidak Sah",
                    "url": "http://localhost:8080/geoserver",
                },
            ]
        }
        http = HttpPalsu({"jign.test/api": ResponsPalsu(200, json.dumps(payload))})
        galat = []
        hasil = ambil_jign(
            http, "https://jign.test/api", self.registry.wilayah(), galat=galat
        )
        self.assertEqual(galat, [])
        self.assertEqual(len(hasil), 2)

        batola = hasil[0]
        self.assertEqual(batola["url"], "https://geoportal.baritokualakab.go.id")
        self.assertEqual(batola["kode_wilayah"], "6304")
        self.assertEqual(batola["status"], "belum_diperiksa")

        jabar = hasil[1]
        self.assertEqual(jabar["kode_wilayah"], "32")
        self.assertEqual(jabar["tipe"], "ogc_generic")
        self.assertEqual(jabar["tingkat"], "provinsi")

    def test_jign_html_atau_404_tidak_crash(self):
        http = HttpPalsu({"jign.test/html": ResponsPalsu(200, "<html><body>HTML</body></html>")})
        galat = []
        hasil = ambil_jign(
            http, "https://jign.test/html", self.registry.wilayah(), galat=galat
        )
        self.assertEqual(hasil, [])
        self.assertEqual(len(galat), 1)

        http_timeout = HttpPalsu({"jign.test/timeout": WaktuHabis("lambat")})
        galat2 = []
        hasil2 = ambil_jign(
            http_timeout, "https://jign.test/timeout", self.registry.wilayah(), galat=galat2
        )
        self.assertEqual(hasil2, [])
        self.assertEqual(len(galat2), 1)

    def test_remote_services_provinsi(self):
        portal_prov = [
            {
                "id": "prov-kalsel",
                "nama": "Geoportal Provinsi Kalimantan Selatan",
                "tingkat": "provinsi",
                "provinsi": "Kalimantan Selatan",
                "kode_wilayah": "63",
                "url": "https://geoportal.kalselprov.go.id",
                "tipe": "geonode",
            }
        ]
        services_json = {
            "services": [
                {
                    "name": "Geoportal Kabupaten Barito Kuala",
                    "base_url": "https://geoportal.baritokualakab.go.id/geoserver/ows",
                    "type": "WMS",
                },
                {
                    "name": "Internal Kalsel",
                    "base_url": "https://geoportal.kalselprov.go.id/geoserver/ows",
                    "type": "WMS",
                },
                {
                    "name": "Lokal",
                    "base_url": "http://127.0.0.1/geoserver",
                    "type": "WMS",
                },
            ]
        }
        http = HttpPalsu(
            {
                "kalselprov.go.id/api/v2/services": ResponsPalsu(
                    200, json.dumps(services_json)
                )
            }
        )
        galat = []
        hasil = ambil_remote_provinsi(
            http, portal_prov, self.registry.wilayah(), galat=galat
        )
        self.assertEqual(galat, [])
        self.assertEqual(len(hasil), 1)
        self.assertEqual(hasil[0]["kode_wilayah"], "6304")
        self.assertEqual(hasil[0]["provinsi"], "Kalimantan Selatan")
        self.assertEqual(hasil[0]["status"], "belum_diperiksa")
        self.assertEqual(hasil[0]["tipe"], "ogc_generic")

    def test_harvest_semua_gabungan(self):
        payload = {
            "simpul": [
                {
                    "nama": "Geoportal Kabupaten Barito Kuala",
                    "url": "https://geoportal.baritokualakab.go.id",
                    "kode_wilayah": "6304",
                    "provinsi": "Kalimantan Selatan",
                    "wilayah": "Kabupaten Barito Kuala",
                    "tingkat": "kabupaten",
                }
            ]
        }
        http = HttpPalsu({"jign.test/simpul": ResponsPalsu(200, json.dumps(payload))})
        ringkas = harvest_semua(http, self.registry, sumber_jign="https://jign.test/simpul")
        self.assertEqual(ringkas["ditambah"], 1)
        self.assertEqual(len(self.registry.portal_wilayah("6304")), 1)

    def test_merge_tidak_timpa_kurasi_url_sama(self):
        # kab-hsu di portals.json berstatus "login" dengan catatan khusus
        sebelum = self.registry.per_id("kab-hsu")
        self.assertEqual(sebelum["status"], "login")
        ringkas = self.registry.gabung_harvest(
            [
                {
                    "nama": "HSU Baru",
                    "url": "http://geoportal.hsu.go.id/geoservis/",
                    "tipe": "geonode",
                    "tingkat": "kabupaten",
                    "kode_wilayah": "6308",
                    "status": "belum_diperiksa",
                    "catatan": "Hasil harvest yang tidak boleh menimpa",
                    "lisensi": "Lisensi palsu",
                }
            ]
        )
        self.assertEqual(ringkas["ditambah"], 0)
        self.assertEqual(ringkas["dilewati"], 1)
        sesudah = self.registry.per_id("kab-hsu")
        self.assertEqual(sesudah["status"], "login")
        self.assertIn("Unduh SHP perlu login", sesudah["catatan"])
        self.assertEqual(sesudah["tipe"], "ogc_generic")

    def test_merge_tidak_duplikat_kode_wilayah_dan_melengkapi_kosong(self):
        awal = self.registry.tambah(
            {
                "nama": "Geoportal Uji Daerah",
                "url": "https://uji-daerah.go.id",
                "tipe": "ogc_generic",
                "tingkat": "kabupaten",
                "kode_wilayah": "6304",
                "catatan": "Kurasi manual",
            }
        )
        self.assertEqual(awal["provinsi"], "")

        ringkas = self.registry.gabung_harvest(
            [
                {
                    "nama": "Geoportal Uji Daerah",
                    "url": "https://uji-daerah.go.id/",
                    "tipe": "geonode",
                    "tingkat": "kabupaten",
                    "provinsi": "Kalimantan Selatan",
                    "wilayah": "Kabupaten Barito Kuala",
                    "kode_wilayah": "6304",
                    "status": "belum_diperiksa",
                    "catatan": "Timpa",
                },
                {
                    "nama": "Geoportal Cadangan Barito Kuala",
                    "url": "https://cadangan.baritokualakab.go.id",
                    "tipe": "geonode",
                    "tingkat": "kabupaten",
                    "provinsi": "Kalimantan Selatan",
                    "wilayah": "Kabupaten Barito Kuala",
                    "kode_wilayah": "6304",
                    "status": "belum_diperiksa",
                },
            ]
        )
        self.assertEqual(ringkas["diperbarui"], 1)
        self.assertEqual(ringkas["ditambah"], 1)
        entri = self.registry.per_id(awal["id"])
        self.assertEqual(entri["provinsi"], "Kalimantan Selatan")
        self.assertEqual(entri["catatan"], "Kurasi manual")
        self.assertEqual(entri["tipe"], "ogc_generic")

    def test_merge_entri_baru_tersimpan_di_pengguna(self):
        ringkas = self.registry.gabung_harvest(
            [
                {
                    "nama": "Geoportal Kabupaten Barito Kuala",
                    "url": "https://geoportal.baritokualakab.go.id",
                    "tipe": "geonode",
                    "tingkat": "kabupaten",
                    "provinsi": "Kalimantan Selatan",
                    "wilayah": "Kabupaten Barito Kuala",
                    "kode_wilayah": "6304",
                }
            ]
        )
        self.assertEqual(ringkas["ditambah"], 1)
        baru = Registry(
            jalur_bawaan=lokasi_bawaan(),
            jalur_pengguna=self.jalur_pengguna,
            jalur_wilayah=lokasi_wilayah(),
            cache=Cache(penyimpan=PenyimpanMemori()),
        )
        portal = baru.portal_wilayah("6304")
        self.assertEqual(len(portal), 1)
        self.assertEqual(portal[0]["status"], "belum_diperiksa")

    def test_harvest_tanpa_sumber_dan_galat_provinsi(self):
        kosong = kumpulkan_kandidat(HttpPalsu({}), self.registry.wilayah(), [], sumber_jign="")
        self.assertEqual(kosong["kandidat"], [])
        self.assertTrue(kosong["galat"])

        prov = [
            {
                "id": "prov-uji",
                "nama": "Provinsi Uji",
                "tingkat": "provinsi",
                "url": "https://prov.uji.go.id",
            }
        ]
        galat = []
        hasil = ambil_remote_provinsi(
            HttpPalsu({"prov.uji.go.id": ResponsPalsu(503, "down")}),
            prov,
            self.registry.wilayah(),
            galat=galat,
        )
        self.assertEqual(hasil, [])
        self.assertEqual(len(galat), 1)
        self.assertIn("503", galat[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
