"""Smoke test fase 7 tanpa jaringan: QGIS Auth + adapter ``inageoportal``.

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_fase7.py
"""

import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsVectorLayer  # noqa: E402

from geoportal_downloader.adapters.inageoportal import Adapter as AdapterIna  # noqa: E402
from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.adapter import adapter_untuk  # noqa: E402
from geoportal_downloader.core.auth import simpan_konfig_auth  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.errors import KesalahanHttp  # noqa: E402

INA_URL = "https://contoh.inageoportal.go.id"
AOI_TEKS = (
    "POLYGON((106.70 -6.55, 106.74 -6.55, 106.74 -6.51, 106.70 -6.51, 106.70 -6.55))"
)

LULUS = []
GAGAL = []


def cek(nama, syarat, keterangan=""):
    if syarat:
        LULUS.append(nama)
        print("  ok    %s" % nama)
    else:
        GAGAL.append(nama)
        print("  GAGAL %s %s" % (nama, keterangan))


class AuthConfigPalsu:
    def __init__(self):
        self._id = ""
        self._name = ""
        self._method = ""
        self._map = {}

    def id(self):
        return self._id

    def setId(self, val):  # noqa: N802
        self._id = val

    def setName(self, val):  # noqa: N802
        self._name = val

    def setMethod(self, val):  # noqa: N802
        self._method = val

    def setConfig(self, key, val):  # noqa: N802
        self._map[key] = val

    def config(self, key, default=""):
        return self._map.get(key, default)


class AuthManagerPalsu:
    def __init__(self):
        self.simpanan = {}

    def storeAuthenticationConfig(self, cfg, overwrite=False):  # noqa: N802
        cfg.setId("cfg01")
        self.simpanan["cfg01"] = dict(cfg._map)
        return True

    def updateAuthenticationConfig(self, cfg):  # noqa: N802
        self.simpanan[cfg.id()] = dict(cfg._map)
        return True

    def loadAuthenticationConfig(self, authcfg_id, cfg, full=False):  # noqa: N802
        data = self.simpanan.get(authcfg_id)
        if not data:
            return False
        cfg.setId(authcfg_id)
        if full:
            for k, v in data.items():
                cfg.setConfig(k, v)
        return True


class ResponsPalsu:
    def __init__(self, url, kode_status=200, teks=""):
        self.url = url
        self.kode_status = kode_status
        self.teks = teks
        self.headers = {}
        self.isi = teks.encode("utf-8")

    @property
    def ok(self):
        return 200 <= self.kode_status < 300

    def json(self):
        return json.loads(self.teks)


class HttpPalsu:
    def __init__(self):
        self.auth_terakhir = None

    def ambil(self, url, params=None, timeout=None, headers=None, metode="GET", data=None, auth=None):
        self.auth_terakhir = auth
        if url.endswith("/api/datasets"):
            return ResponsPalsu(
                url,
                200,
                json.dumps(
                    {
                        "versi": "2.0",
                        "datasets": [
                            {
                                "id": "batas-kab",
                                "judul": "Batas Kabupaten",
                                "lisensi": "",
                                "unduh_url": INA_URL + "/api/unduh/batas-kab",
                            }
                        ],
                    }
                ),
            )
        if url.endswith("/api/unduh/batas-kab"):
            if auth != ("pengguna_ina", "sandi_rahasia"):
                return ResponsPalsu(url, 401, "Unauthorized")
            return ResponsPalsu(
                url,
                200,
                json.dumps(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "properties": {"nama": "Kabupaten Uji"},
                                "geometry": {
                                    "type": "Polygon",
                                    "coordinates": [[
                                        [106.68, -6.56],
                                        [106.75, -6.56],
                                        [106.75, -6.50],
                                        [106.68, -6.50],
                                        [106.68, -6.56],
                                    ]],
                                },
                            }
                        ],
                    }
                ),
            )
        return ResponsPalsu(url, 404, "not found")


def main():
    app = QgsApplication([], False)
    app.initQgis()
    vektor = None
    try:
        aoi = modul_aoi.dari_teks(AOI_TEKS, sumber="uji fase 7")
        cache = Cache(penyimpan=PenyimpanMemori())
        http = HttpPalsu()
        portal = {
            "id": "ina-geoportal",
            "nama": "Ina-Geoportal",
            "tingkat": "nasional",
            "url": INA_URL,
            "tipe": "inageoportal",
        }
        adp = AdapterIna(portal, http, cache)

        # 1. Tanpa sesi login -> status login, bisa_unduh=False, lisensi tidak diperiksa
        cek("tanpa sesi: cek() -> login", adp.cek()["status"] == "login")
        kat = adp.cari()
        cek("tanpa sesi: item bisa_unduh=False", len(kat) == 1 and kat[0]["bisa_unduh"] is False)
        cek(
            "tanpa sesi: lisensi 'tidak diperiksa (perlu login)'",
            kat[0]["lisensi"] == "tidak diperiksa (perlu login)",
            kat[0]["lisensi"],
        )
        try:
            adp.unduh(kat[0], aoi, "gagal.gpkg")
        except KesalahanHttp as exc:
            cek("tanpa sesi: unduh() ditolak HTTP 401", exc.kode_status == 401)
        else:
            cek("tanpa sesi: unduh() ditolak HTTP 401", False)

        # 2. Dengan sesi QGIS Auth -> cek() ok, bisa_unduh=True, unduh() berhasil
        mgr = AuthManagerPalsu()
        simpan_konfig_auth(
            "ina-geoportal",
            "pengguna_ina",
            "sandi_rahasia",
            cache=cache,
            auth_manager=mgr,
            kelas_config=AuthConfigPalsu,
        )
        # Suntik kredensial resolver via cache/mgr uji
        from geoportal_downloader.core import auth as modul_auth

        asli_kred = modul_auth.kredensial_untuk
        modul_auth.kredensial_untuk = lambda pid, cache=None: asli_kred(
            pid, cache=cache, auth_manager=mgr, kelas_config=AuthConfigPalsu
        )
        try:
            cek("dengan sesi: cek() -> ok", adp.cek()["status"] == "ok")
            kat_login = adp.cari()
            cek("dengan sesi: bisa_unduh=True", len(kat_login) == 1 and kat_login[0]["bisa_unduh"] is True)
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
                gpkg = os.path.join(temp, "ina.gpkg")
                adp.unduh(kat_login[0], aoi, gpkg)
                vektor = QgsVectorLayer("%s|layername=Batas_Kabupaten" % gpkg, "uji", "ogr")
                cek("dengan sesi: GPKG hasil valid & terpotong AOI", vektor.isValid() and vektor.featureCount() == 1)
                vektor = None
        finally:
            modul_auth.kredensial_untuk = asli_kred

        cek(
            "adapter_untuk('inageoportal') tersedia",
            adapter_untuk("inageoportal", portal, http, cache) is not None,
        )
    finally:
        vektor = None
        app.exitQgis()

    print("\n%d lulus, %d gagal" % (len(LULUS), len(GAGAL)))
    return 0 if not GAGAL else 1


if __name__ == "__main__":
    KODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(KODE)
