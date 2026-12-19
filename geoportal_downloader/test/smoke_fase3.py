"""Smoke test fase 3 tanpa jaringan: adapter BIG RBI + DEMNAS.

Memakai HTTP palsu dengan balasan ArcGIS REST yang bentuknya sama seperti
server asli, jadi jalur katalog, query, penulisan GeoPackage, dan pemotongan
GeoTIFF benar-benar dijalankan — hanya kabelnya yang diputus.

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_fase3.py
"""

import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication  # noqa: E402

from geoportal_downloader.adapters.big_demnas import Adapter as AdapterDemnas  # noqa: E402
from geoportal_downloader.adapters.big_rbi import Adapter as AdapterRbi  # noqa: E402
from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.adapter import adapter_untuk  # noqa: E402
from geoportal_downloader.core.errors import KesalahanPlugin  # noqa: E402

RBI = "https://contoh.big/rbi/rest/services"
DEM = "https://contoh.big/raster/rest/services/DEMNAS/DEM_Indonesia/ImageServer"
AOI_TEKS = (
    "POLYGON((100.32 -0.92, 100.34 -0.92, 100.34 -0.90, 100.32 -0.90, 100.32 -0.92))"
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
    """Balasan ArcGIS palsu berdasarkan URL tepat; URL tak dikenal -> 404."""

    def __init__(self):
        self.peta = {}

    def tambah(self, url, isi):
        self.peta[url] = ResponsPalsu(url, teks=json.dumps(isi))

    def tambah_bytes(self, url, isi):
        self.peta[url] = ResponsPalsu(url, isi=isi)

    def ambil(self, url, params=None, timeout=None, headers=None, metode="GET", data=None):
        jawab = self.peta.get(url)
        if jawab is None:
            return ResponsPalsu(url, 404, json.dumps({"error": {"message": "404 palsu"}}))
        jawab.params = dict(params or {})
        return jawab

    def ambil_json(self, url, params=None, timeout=None, headers=None):
        return self.ambil(url, params=params, timeout=timeout).json()


def fitur_geojson(koordinat, nama):
    return {
        "type": "Feature",
        "properties": {"nama": nama},
        "geometry": {"type": "Polygon", "coordinates": [koordinat]},
    }


def siapkan_rbi(http):
    http.tambah(
        RBI,
        {"currentVersion": 11.2, "folders": ["BATASWILAYAH", "HIDROGRAFI"]},
    )
    http.tambah(
        "%s/BATASWILAYAH" % RBI,
        {"services": [{"name": "BATASWILAYAH/BATAS_KECAMATAN", "type": "MapServer"}]},
    )
    http.tambah(
        "%s/HIDROGRAFI" % RBI,
        {"services": [{"name": "HIDROGRAFI/SUNGAI", "type": "MapServer"}]},
    )
    layanan = "%s/BATASWILAYAH/BATAS_KECAMATAN/MapServer" % RBI
    http.tambah(
        layanan,
        {
            "currentVersion": 11.2,
            "copyrightText": "<a href='https://big.go.id'>Badan Informasi Geospasial</a>",
            "accessInformation": "",
            "spatialReference": {"wkid": 32750, "latestWkid": 32750},
            "layers": [
                {"id": 0, "name": "Kecamatan"},
                {"id": 1, "name": "Kecamatan_Lain"},
            ],
        },
    )
    for id_layer in (0, 1):
        http.tambah(
            "%s/%d/query" % (layanan, id_layer),
            {
                "type": "FeatureCollection",
                "features": [
                    fitur_geojson(
                        [[253000, 9899000], [254000, 9899000], [254000, 9900000], [253000, 9899000]],
                        "kec-%d" % id_layer,
                    )
                ]
                * (2 if id_layer == 0 else 1),
            },
        )

    sungai = "%s/HIDROGRAFI/SUNGAI/MapServer" % RBI
    http.tambah(
        sungai,
        {
            "spatialReference": {"wkid": 102100},
            "layers": [{"id": 0, "name": "Sungai"}, {"id": 1, "name": "Sungai_Lain"}],
        },
    )
    for id_layer in (0, 1):
        http.tambah(
            "%s/%d/query" % (sungai, id_layer),
            {
                "type": "FeatureCollection",
                "features": [
                    fitur_geojson(
                        [[100.32, -0.92], [100.34, -0.92], [100.34, -0.90], [100.32, -0.92]],
                        "sungai-%d" % id_layer,
                    )
                ],
            },
        )


def buat_tiff(jalur, lebar=200, tinggi=200):
    from osgeo import gdal, osr

    driver = gdal.GetDriverByName("GTiff")
    data = driver.Create(jalur, lebar, tinggi, 1, gdal.GDT_Float32)
    data.SetGeoTransform((100.30, 0.001, 0.0, -0.70, 0.0, -0.001))
    acuan = osr.SpatialReference()
    acuan.ImportFromEPSG(4326)
    data.SetProjection(acuan.ExportToWkt())
    band = data.GetRasterBand(1)
    band.Fill(12.5)
    band.SetNoDataValue(-9999)
    data = None
    with open(jalur, "rb") as berkas:
        return berkas.read()


def baca_meta(jalur):
    from osgeo import ogr

    sumber = ogr.Open(jalur)
    tabel = sumber.GetLayerByName("_meta_unduhan")
    baris = []
    for fitur in tabel:
        baris.append({tabel.GetLayerDefn().GetFieldDefn(i).GetName(): fitur.GetField(i) for i in range(tabel.GetLayerDefn().GetFieldCount())})
    return baris


def main():
    app = QgsApplication([], False)
    app.initQgis()
    # Ditutup sebelum QGIS dimatikan: destructor dataset GDAL setelah
    # exitQgis() membuat proses crash (access violation) di Windows.
    hasil_ds = dari_ogr = vektor = None
    try:
        aoi = modul_aoi.dari_teks(AOI_TEKS, sumber="uji fase 3")
        cache = Cache(penyimpan=PenyimpanMemori())

        # ---------------------------------------------------------------- RBI
        http = HttpPalsu()
        siapkan_rbi(http)
        portal = {
            "id": "big-rbi",
            "nama": "BIG — RBI Tematik",
            "url": RBI,
            "tipe": "big_rbi",
            "lisensi": "Data terbuka BIG, wajib atribusi",
        }
        rbi = AdapterRbi(portal, http, cache)

        hasil = rbi.cek()
        cek("RBI cek() aktif", hasil["status"] == "ok", str(hasil))
        cek("RBI versi ArcGIS terbaca", hasil["versi"] == "11.2", hasil["versi"])

        katalog = rbi.cari(kata="kecamatan")
        cek("RBI cari() menyaring kata kunci", len(katalog) == 1, str(katalog))
        entri = katalog[0] if katalog else {}
        cek("RBI item punya tema folder", entri.get("tema") == "BATASWILAYAH", str(entri.get("tema")))
        cek("RBI item jujur bisa diunduh", entri.get("bisa_unduh") is True)
        cek("RBI dukung_unduh()", rbi.dukung_unduh() is True)
        cek(
            "RBI cari() tema lain",
            [i["judul"] for i in rbi.cari(tema="HIDROGRAFI")] == ["Sungai"],
            str(rbi.cari(tema="HIDROGRAFI")),
        )

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            gpkg = os.path.join(temp, "unduhan_big-rbi.gpkg")
            hasil = rbi.unduh(dict(entri), None, gpkg)
            cek("RBI unduh() mengembalikan path", hasil == gpkg and os.path.exists(gpkg))
            from qgis.core import QgsVectorLayer

            vektor = QgsVectorLayer("%s|layername=Batas_Kecamatan" % gpkg, "uji", "ogr")
            cek("GeoPackage berisi layer RBI", vektor.isValid())
            cek(
                "fitur dari semua layer tergabung",
                vektor.featureCount() == 3,
                vektor.featureCount(),
            )
            cek(
                "CRS asli sumber dipakai (bukan dipaksa 4326)",
                "32750" in vektor.crs().authid(),
                vektor.crs().authid(),
            )
            vektor = None  # lepaskan berkas GPKG sebelum folder temp dibersihkan
            permintaan = http.peta["%s/BATASWILAYAH/BATAS_KECAMATAN/MapServer/0/query" % RBI]
            cek(
                "unduhan RBI tanpa AOI tidak mengirim filter geometri",
                "geometry" not in permintaan.params,
            )
            cek(
                "query tanpa AOI mempertahankan CRS layanan yang dikenal",
                "outSR" not in permintaan.params,
                str(permintaan.params),
            )

            meta = baca_meta(gpkg)
            cek("tabel _meta_unduhan bertambah", len(meta) == 1, str(meta))
            cek("meta memuat portal_id", meta and meta[0]["portal_id"] == "big-rbi")
            cek(
                "atribusi dari copyrightText server",
                meta and "Badan Informasi Geospasial" in meta[0]["atribusi_teks"],
                meta[0]["atribusi_teks"] if meta else "",
            )
            cek("jumlah fitur tercatat", meta and int(meta[0]["jumlah_fitur"]) == 3)
            cek(
                "modifikasi menyebut CRS asli",
                meta and "CRS asli" in meta[0]["modifikasi"],
                meta[0]["modifikasi"] if meta else "",
            )
            jalur_atribusi = os.path.join(temp, "atribusi.txt")
            cek("atribusi.txt dibuat", os.path.exists(jalur_atribusi))
            with open(jalur_atribusi, encoding="utf-8") as berkas:
                isi_atribusi = berkas.read()
            cek("atribusi.txt memuat lisensi", "Data terbuka BIG" in isi_atribusi)

            # Unduhan kedua ke GeoPackage yang sama (satu GPKG per sesi).
            entri_sungai = rbi.cari(tema="HIDROGRAFI")[0]
            rbi.unduh(dict(entri_sungai), None, gpkg)
            from osgeo import ogr

            dari_ogr = ogr.Open(gpkg)
            nama_layer = sorted(
                dari_ogr.GetLayerByIndex(i).GetName() for i in range(dari_ogr.GetLayerCount())
            )
            cek(
                "GPKG sesi menyimpan dua layer + tabel meta",
                nama_layer == sorted(["Sungai", "_meta_unduhan", "Batas_Kecamatan"]),
                str(nama_layer),
            )
            dari_ogr = None
            cek("tabel meta berisi dua baris", len(baca_meta(gpkg)) == 2, str(len(baca_meta(gpkg))))
            query_sungai = http.peta["%s/HIDROGRAFI/SUNGAI/MapServer/0/query" % RBI]
            cek(
                "wkid tak dikenal -> outSR=4326 (tidak salah label CRS)",
                query_sungai.params.get("outSR") == "4326",
                str(query_sungai.params),
            )

            # ------------------------------------------------------ DEMNAS
            tif = os.path.join(temp, "sumber.tif")
            isi_tif = buat_tiff(tif)
            http_dem = HttpPalsu()
            http_dem.tambah(
                DEM,
                {
                    "currentVersion": 11.2,
                    "pixelSizeX": 7.5e-05,
                    "pixelSizeY": 7.5e-05,
                    "licenseInfo": "",
                    "copyrightText": "Badan Informasi Geospasial",
                    "accessInformation": "",
                    "spatialReference": {"wkid": 4326},
                },
            )
            http_dem.tambah_bytes("%s/exportImage" % DEM, isi_tif)
            demnas = AdapterDemnas(
                {"id": "big-demnas", "nama": "BIG — DEMNAS", "url": DEM, "tipe": "big_demnas"},
                http_dem,
                cache,
            )
            cek("DEMNAS cek() aktif", demnas.cek()["status"] == "ok")
            katalog_dem = demnas.cari()
            cek("DEMNAS katalog satu item raster", len(katalog_dem) == 1, str(katalog_dem))
            cek(
                "lisensi kosong ditulis jujur",
                katalog_dem[0]["lisensi"] == "Tidak dinyatakan",
                katalog_dem[0]["lisensi"],
            )

            tujuan = os.path.join(temp, "dem_clip.tif")
            keluaran = demnas.unduh(dict(katalog_dem[0]), aoi, tujuan)
            cek("DEMNAS unduh() menulis GeoTIFF", keluaran == tujuan and os.path.exists(tujuan))
            from osgeo import gdal

            hasil_ds = gdal.Open(tujuan)
            cek("GeoTIFF hasil bisa dibuka", hasil_ds is not None)
            cek(
                "raster ter-clip (lebih kecil dari sumber 200 px)",
                hasil_ds.RasterXSize < 200 and hasil_ds.RasterYSize < 200,
                "%sx%s" % (hasil_ds.RasterXSize, hasil_ds.RasterYSize),
            )
            cek(
                "tag lisensi masuk ke TIFF",
                hasil_ds.GetMetadataItem("LICENSE") == "Tidak dinyatakan",
                str(hasil_ds.GetMetadataItem("LICENSE")),
            )
            cek(
                "tag atribusi DEMNAS masuk ke TIFF",
                "DEMNAS" in (hasil_ds.GetMetadataItem("ATTRIBUTION") or ""),
                str(hasil_ds.GetMetadataItem("ATTRIBUTION")),
            )
            permintaan_dem = http_dem.peta["%s/exportImage" % DEM].params
            lebar = int(permintaan_dem["size"].split(",")[0])
            cek("ukuran exportImage dibatasi", 0 < lebar <= 4000, permintaan_dem["size"])
            cek("bbox dikirim dalam 4326", permintaan_dem.get("bboxSR") == "4326")

            # ------------------------------------------------- kesalahan jujur
            http_rusak = HttpPalsu()
            rbi_rusak = AdapterRbi(portal, http_rusak, Cache(penyimpan=PenyimpanMemori()))
            try:
                rbi_rusak.cari()
            except KesalahanPlugin as exc:
                cek("katalog rusak -> KesalahanPlugin", True, str(exc))
            else:
                cek("katalog rusak -> KesalahanPlugin", False, "tidak melempar")

            # adapter_tersedia lewat registry tipe
            cek(
                "adapter_untuk('big_rbi') membangun adapter",
                adapter_untuk("big_rbi", portal, HttpPalsu(), cache) is not None,
            )
    finally:
        hasil_ds = dari_ogr = vektor = None
        app.exitQgis()

    print("\n%d lulus, %d gagal" % (len(LULUS), len(GAGAL)))
    return 0 if not GAGAL else 1


if __name__ == "__main__":
    KODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # QGIS + binding GDAL Python sering segfault saat teardown interpreter di
    # mode headless; hasil uji sudah dicetak, jadi keluar langsung.
    os._exit(KODE)
