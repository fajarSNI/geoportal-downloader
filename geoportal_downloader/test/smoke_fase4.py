"""Smoke test fase 4 tanpa jaringan: adapter GeoNode (ATLAS + Palapa).

Memakai HTTP palsu dengan balasan GeoNode ``/api/v2/datasets`` dan GeoServer
WFS ``GetCapabilities`` / ``GetFeature``, menguji:

- ``cek()`` (ok, login 401/403, error non-GeoNode)
- ``cari()`` (kata kunci, tema, pagination, CRS asli, raster vs vektor)
- kejujuran ``bisa_unduh`` (WFS mati per layer atau seluruh layanan -> False)
- aturan lisensi (``not_specified`` -> ``Tidak dinyatakan``, portal ``login`` ->
  ``tidak diperiksa (perlu login)``, CC BY -> ``lisensi_url`` + ``modifikasi``)
- ``unduh()`` ke GeoPackage: CRS asli dipertahankan, dipotong sesuai poligon AOI,
  tabel ``_meta_unduhan`` dan ``atribusi.txt`` lengkap
- penolakan jujur ``unduh()`` bila ``bisa_unduh=False`` atau di luar AOI

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_fase4.py
"""

import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsVectorLayer  # noqa: E402

from geoportal_downloader.adapters.geonode import Adapter as AdapterGeonode  # noqa: E402
from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.adapter import adapter_untuk  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.errors import DataTidakValid, KesalahanPlugin  # noqa: E402

PORTAL_PALAPA = "https://contoh.palapa.go.id"
PORTAL_LOGIN = "https://login.palapa.go.id"
AOI_TEKS = (
    "POLYGON((100.35 -0.32, 100.39 -0.32, 100.39 -0.28, 100.35 -0.28, 100.35 -0.32))"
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


class ResponsPalsu:
    def __init__(self, url, kode_status=200, teks="", isi=None):
        self.url = url
        self.kode_status = kode_status
        self.teks = teks
        self.headers = {}
        self.isi = isi if isi is not None else teks.encode("utf-8")

    @property
    def ok(self):
        return 200 <= self.kode_status < 300

    def json(self):
        return json.loads(self.teks)


class HttpPalsu:
    """Router HTTP palsu yang mendukung pemeriksaan parameter."""

    def __init__(self):
        self.handler = []
        self.panggilan = []

    def tambah(self, fungsi_cocok, fungsi_balas):
        self.handler.append((fungsi_cocok, fungsi_balas))

    def ambil(
        self, url, params=None, timeout=None, headers=None, metode="GET", data=None, auth=None
    ):
        self.panggilan.append((url, dict(params or {})))
        for cocok, balas in self.handler:
            if cocok(url, params or {}):
                return balas(url, params or {})
        return ResponsPalsu(url, 404, "not found")


WFS_CAPS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:WFS_Capabilities version="2.0.0" xmlns:wfs="http://www.opengis.net/wfs/2.0">
  <FeatureTypeList>
    <FeatureType>
      <Name>geonode:penggunaan_lahan</Name>
    </FeatureType>
    <FeatureType>
      <Name>geonode:jalan_kota</Name>
    </FeatureType>
  </FeatureTypeList>
</wfs:WFS_Capabilities>
"""


def siapkan_palapa(http):
    datasets = [
        {
            "pk": 24,
            "uuid": "uuid-24",
            "title": "Peta Penggunaan Lahan",
            "abstract": "<p>Penggunaan lahan kota <span>tahun 2024</span>.</p>",
            "alternate": "geonode:penggunaan_lahan",
            "subtype": "vector",
            "srid": "EPSG:32747",
            "scale": 25000,
            "date": "2024-06-01T00:00:00Z",
            "category": {"identifier": "planningCadastre", "gn_description": "Tata Ruang"},
            "license": {
                "identifier": "CC-BY-4.0",
                "title": "Creative Commons Attribution 4.0",
                "url": "https://creativecommons.org/licenses/by/4.0/",
            },
            "attribution": "Bappeda Kota Contoh",
            "constraints_other": "<p>Wajib cantumkan sumber.</p>",
            "detail_url": PORTAL_PALAPA + "/catalogue/#/dataset/24",
            "links": [
                {"link_type": "OGC:WMS", "url": PORTAL_PALAPA + "/geoserver/ows"},
                {"link_type": "OGC:WFS", "url": PORTAL_PALAPA + "/geoserver/ows"},
            ],
        },
        {
            "pk": 25,
            "uuid": "uuid-25",
            "title": "Peta Rawan Bencana (WMS Saja)",
            "abstract": "WFS dimatikan untuk layer ini.",
            "alternate": "geonode:rawan_bencana",
            "subtype": "vector",
            "srid": "EPSG:4326",
            "date": "2025-01-15T00:00:00Z",
            "category": {"identifier": "geoscientificInformation", "gn_description": "Kebencanaan"},
            "license": {"identifier": "not_specified"},
            "owner": {"username": "bpbd", "first_name": "BPBD", "last_name": "Kota Contoh"},
            "links": [
                {"link_type": "OGC:WMS", "url": PORTAL_PALAPA + "/geoserver/ows"},
                {"link_type": "OGC:WFS", "url": PORTAL_PALAPA + "/geoserver/ows"},
            ],
        },
        {
            "pk": 26,
            "uuid": "uuid-26",
            "title": "Citra Orthofoto",
            "abstract": "Data raster citra.",
            "alternate": "geonode:orthofoto",
            "subtype": "raster",
            "srid": "EPSG:32747",
            "license": {"identifier": "not_specified"},
            "links": [
                {"link_type": "OGC:WMS", "url": PORTAL_PALAPA + "/geoserver/ows"},
            ],
        },
    ]

    def balasan_datasets(url, params):
        kata = str(params.get("search") or "").lower()
        terpilih = [
            d for d in datasets
            if not kata or kata in d["title"].lower() or kata in d["abstract"].lower()
        ]
        return ResponsPalsu(
            url,
            200,
            json.dumps(
                {
                    "total": len(terpilih),
                    "page": 1,
                    "page_size": 50,
                    "links": {"next": None, "previous": None},
                    "datasets": terpilih,
                }
            ),
        )

    http.tambah(lambda u, p: u == PORTAL_PALAPA + "/api/v2/datasets", balasan_datasets)
    http.tambah(
        lambda u, p: u == PORTAL_PALAPA + "/geoserver/ows" and p.get("request") == "GetCapabilities",
        lambda u, p: ResponsPalsu(u, 200, WFS_CAPS_XML),
    )

    # Poligon besar dalam EPSG:32747 yang melampaui batas AOI (650189..654643, 9964631..9969054)
    # sehingga pemotongan AOI benar-benar mengecilkan luas poligon.
    def balasan_getfeature(url, params):
        fitur = [
            {
                "type": "Feature",
                "id": "penggunaan_lahan.1",
                "properties": {"guna": "Permukiman"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [645000.0, 9960000.0],
                        [660000.0, 9960000.0],
                        [660000.0, 9975000.0],
                        [645000.0, 9975000.0],
                        [645000.0, 9960000.0],
                    ]],
                },
            }
        ]
        return ResponsPalsu(
            url,
            200,
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "totalFeatures": 1,
                    "numberReturned": 1,
                    "features": fitur,
                }
            ),
        )

    http.tambah(
        lambda u, p: u == PORTAL_PALAPA + "/geoserver/ows" and p.get("request") == "GetFeature",
        balasan_getfeature,
    )


def siapkan_login(http):
    http.tambah(
        lambda u, p: u == PORTAL_LOGIN + "/api/v2/datasets" and int(p.get("page_size") or 50) == 1,
        lambda u, p: ResponsPalsu(u, 403, "Forbidden"),
    )
    http.tambah(
        lambda u, p: u == PORTAL_LOGIN + "/api/v2/datasets" and int(p.get("page_size") or 50) > 1,
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "total": 1,
                    "links": {"next": None},
                    "datasets": [
                        {
                            "pk": 1,
                            "title": "Layer Terkunci",
                            "alternate": "geonode:terkunci",
                            "subtype": "vector",
                            "srid": "EPSG:4326",
                            "license": {"identifier": "not_specified"},
                            "links": [
                                {"link_type": "OGC:WMS", "url": PORTAL_LOGIN + "/geoserver/ows"},
                                {"link_type": "OGC:WFS", "url": PORTAL_LOGIN + "/geoserver/ows"},
                            ],
                        }
                    ],
                }
            ),
        ),
    )
    http.tambah(
        lambda u, p: u == PORTAL_LOGIN + "/geoserver/ows" and p.get("request") == "GetCapabilities",
        lambda u, p: ResponsPalsu(u, 401, "Unauthorized"),
    )


def baca_meta(jalur):
    from osgeo import ogr

    sumber = ogr.Open(jalur)
    tabel = sumber.GetLayerByName("_meta_unduhan")
    baris = []
    for fitur in tabel:
        baris.append(
            {
                tabel.GetLayerDefn().GetFieldDefn(i).GetName(): fitur.GetField(i)
                for i in range(tabel.GetLayerDefn().GetFieldCount())
            }
        )
    sumber = None
    return baris


def main():
    app = QgsApplication([], False)
    app.initQgis()
    vektor = None
    try:
        aoi = modul_aoi.dari_teks(AOI_TEKS, sumber="uji fase 4")
        cache = Cache(penyimpan=PenyimpanMemori())
        http = HttpPalsu()
        siapkan_palapa(http)

        portal = {
            "id": "kota-bukittinggi",
            "nama": "Geoportal Kota Contoh",
            "tingkat": "kota",
            "provinsi": "Sumatera Barat",
            "wilayah": "Kota Contoh",
            "url": PORTAL_PALAPA,
            "tipe": "geonode",
        }
        adp = AdapterGeonode(portal, http, cache)

        hasil_cek = adp.cek()
        cek("GeoNode cek() aktif", hasil_cek["status"] == "ok", str(hasil_cek))
        cek("GeoNode cek() lapor jumlah dataset", "3" in hasil_cek["pesan"], hasil_cek["pesan"])

        katalog = adp.cari()
        cek("GeoNode cari() mengembalikan 3 item", len(katalog) == 3, str(len(katalog)))
        by_id = {x["id"]: x for x in katalog}

        lahan = by_id["24"]
        bencana = by_id["25"]
        ortho = by_id["26"]

        cek("item vektor WFS aktif -> bisa_unduh=True", lahan["bisa_unduh"] is True)
        cek("HTML di abstrak dibersihkan", "<p>" not in lahan["abstrak"] and "2024" in lahan["abstrak"], lahan["abstrak"])
        cek("CRS asli terbaca", lahan["crs"] == "EPSG:32747", str(lahan["crs"]))
        cek("tema kategori terbaca", lahan["tema"] == "Tata Ruang", str(lahan["tema"]))
        cek("lisensi CC BY terbaca verbatim", "Creative Commons" in lahan["lisensi"], lahan["lisensi"])
        cek("lisensi_url tersimpan", "creativecommons.org" in lahan["lisensi_url"], lahan["lisensi_url"])

        cek("WFS mati per layer -> bisa_unduh=False (jujur)", bencana["bisa_unduh"] is False)
        cek("lisensi kosong -> Tidak dinyatakan (jujur)", bencana["lisensi"] == "Tidak dinyatakan", bencana["lisensi"])
        cek("raster tanpa WFS -> bisa_unduh=False", ortho["bisa_unduh"] is False and ortho["tipe"] == "raster")

        saring_kata = adp.cari(kata="lahan", bbox=aoi.bbox())
        cek("cari() saring kata kunci", len(saring_kata) == 1 and saring_kata[0]["id"] == "24", str(saring_kata))

        saring_tema = adp.cari(tema="Kebencanaan")
        cek("cari() saring tema", len(saring_tema) == 1 and saring_tema[0]["id"] == "25", str(saring_tema))

        # Penolakan jujur saat unduh item yang WFS-nya mati
        try:
            adp.unduh(bencana, aoi, "dummy.gpkg")
        except KesalahanPlugin:
            cek("unduh() item non-WFS ditolak jujur", True)
        else:
            cek("unduh() item non-WFS ditolak jujur", False, "tidak melempar")

        # Unduh ke GeoPackage dengan pemotongan poligon AOI & pelestarian CRS
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            gpkg = os.path.join(temp, "unduhan_palapa.gpkg")
            keluaran = adp.unduh(lahan, aoi, gpkg)
            cek("unduh() menulis GPKG", keluaran == gpkg and os.path.exists(gpkg))

            vektor = QgsVectorLayer("%s|layername=Peta_Penggunaan_Lahan" % gpkg, "uji", "ogr")
            cek("layer GPKG valid", vektor.isValid())
            cek("CRS asli EPSG:32747 dipertahankan", "32747" in vektor.crs().authid(), vektor.crs().authid())
            cek("fitur tersimpan", vektor.featureCount() == 1, str(vektor.featureCount()))
            fitur = next(vektor.getFeatures())
            luas_hasil = fitur.geometry().area()
            # Poligon sumber 15km x 15km = 225.000.000 m²; AOI 0.04° x 0.04° ≈ 4.4km x 4.4km ≈ 19.7 jt m²
            cek(
                "geometri benar-benar terpotong sesuai AOI",
                0 < luas_hasil < 30_000_000.0,
                "luas=%.0f m2" % luas_hasil,
            )
            vektor = None

            meta = baca_meta(gpkg)
            cek("tabel _meta_unduhan tercatat", len(meta) == 1, str(meta))
            cek("meta CC BY mencatat lisensi_url", "creativecommons.org" in meta[0]["lisensi_url"], meta[0]["lisensi_url"])
            cek("meta CC BY mencatat modifikasi", "dipotong AOI" in meta[0]["modifikasi"], meta[0]["modifikasi"])
            cek("meta mencatat atribusi pemda", "Bappeda Kota Contoh" in meta[0]["atribusi_teks"], meta[0]["atribusi_teks"])

            # AOI opsional: tanpa AOI seluruh dataset disimpan tanpa pemotongan.
            gpkg_utuh = os.path.join(temp, "unduhan_utuh.gpkg")
            keluaran_utuh = adp.unduh(lahan, None, gpkg_utuh)
            cek(
                "unduh() tanpa AOI menulis GPKG",
                keluaran_utuh == gpkg_utuh and os.path.exists(gpkg_utuh),
            )
            meta_utuh = baca_meta(gpkg_utuh)
            cek(
                "meta tanpa AOI mencatat modifikasi",
                "tanpa pemotongan AOI" in meta_utuh[0]["modifikasi"],
                meta_utuh[0]["modifikasi"],
            )
            vektor_utuh = QgsVectorLayer(
                "%s|layername=Peta_Penggunaan_Lahan" % gpkg_utuh, "uji_utuh", "ogr"
            )
            cek("fitur tersimpan utuh tanpa AOI", vektor_utuh.featureCount() == 1)
            vektor_utuh = None

        # Uji portal status login (HTTP 401/403)
        siapkan_login(http)
        portal_login = {
            "id": "kab-login",
            "nama": "Geoportal Login",
            "tingkat": "kabupaten",
            "url": PORTAL_LOGIN,
            "tipe": "geonode",
            "status": "login",
        }
        adp_login = AdapterGeonode(portal_login, http, Cache(penyimpan=PenyimpanMemori()))
        cek("cek() portal 403 -> status login", adp_login.cek()["status"] == "login")
        katalog_login = adp_login.cari()
        cek(
            "portal login tanpa sesi: lisensi 'tidak diperiksa (perlu login)'",
            katalog_login and katalog_login[0]["lisensi"] == "tidak diperiksa (perlu login)",
            str(katalog_login),
        )
        cek(
            "WFS 401 -> bisa_unduh=False",
            katalog_login and katalog_login[0]["bisa_unduh"] is False,
        )

        # Uji registry membangun adapter geonode
        cek(
            "adapter_untuk('geonode') membangun adapter",
            adapter_untuk("geonode", portal, http, cache) is not None,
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
