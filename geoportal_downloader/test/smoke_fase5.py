"""Smoke test fase 5 tanpa jaringan: adapter ArcGIS REST daerah + OGC generik.

Menguji tanpa jaringan:
- ``arcgis_rest``: penemuan root ``/server/rest/services``, enumerasi folder &
  leaf layer (melewati Group Layer), kejujuran ``bisa_unduh`` berdasarkan
  ``supportedQueryFormats`` (geoJSON vs tanpa geoJSON), ``unduh()`` dengan CRS
  asli dan pemotongan AOI ke GeoPackage
- ``ogc_generic``:
  - mode WMS + WFS ``ExceptionReport`` -> ``bisa_unduh=False``, unduh ditolak
    jujur, lisensi ``none`` -> ``Tidak dinyatakan``
  - mode WMS + WFS aktif -> ``bisa_unduh=True``, unduh WFS ke GeoPackage
  - mode CSW -> parsing ``csw:Record``, tautan ``OGC:WMS``, ``bisa_unduh=False``
    bila tidak ada ``OGC:WFS``

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_fase5.py
"""

import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsVectorLayer  # noqa: E402

from geoportal_downloader.adapters.arcgis_rest import Adapter as AdapterArcgis  # noqa: E402
from geoportal_downloader.adapters.ogc_generic import Adapter as AdapterOgc  # noqa: E402
from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.adapter import adapter_untuk  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.errors import KesalahanPlugin  # noqa: E402

ARC_BASE = "https://contoh.arc.go.id"
ARC_ROOT = ARC_BASE + "/server/rest/services"
OGC_WMS_ONLY = "https://wmsonly.contoh.go.id"
OGC_WFS = "https://wfs.contoh.go.id"
OGC_CSW = "https://csw.contoh.go.id"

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
        self.handler = []

    def tambah(self, cocok, balas):
        self.handler.append((cocok, balas))

    def ambil(
        self, url, params=None, timeout=None, headers=None, metode="GET", data=None, auth=None
    ):
        p = dict(params or {})
        for cocok, balas in self.handler:
            if cocok(url, p):
                return balas(url, p)
        return ResponsPalsu(url, 404, "not found")

    def ambil_json(self, url, params=None, timeout=None, headers=None, auth=None):
        jawab = self.ambil(url, params=params, timeout=timeout, headers=headers, auth=auth)
        if not jawab.ok:
            raise KesalahanPlugin("HTTP %s" % jawab.kode_status)
        return jawab.json()


def siapkan_arcgis(http):
    http.tambah(
        lambda u, p: u == ARC_ROOT,
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "currentVersion": 10.71,
                    "folders": ["RDTR", "System", "Utilities"],
                    "services": [
                        {"name": "Peta_Hanya_Lihat", "type": "MapServer"}
                    ],
                }
            ),
        ),
    )
    http.tambah(
        lambda u, p: u == ARC_ROOT + "/RDTR",
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {"services": [{"name": "RDTR/RDTR_Contoh", "type": "MapServer"}]}
            ),
        ),
    )
    http.tambah(
        lambda u, p: u == ARC_ROOT + "/RDTR/RDTR_Contoh/MapServer",
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "serviceDescription": "<p>RDTR Kecamatan Contoh</p>",
                    "copyrightText": "Pemkab Bogor",
                    "supportedQueryFormats": "JSON, geoJSON",
                    "capabilities": "Map,Query,Data",
                    "spatialReference": {"wkid": 32748, "latestWkid": 32748},
                    "layers": [
                        {"id": 0, "name": "Grup Struktur", "subLayerIds": [1], "type": "Group Layer"},
                        {"id": 1, "name": "Pola Ruang", "subLayerIds": None, "type": "Feature Layer"},
                    ],
                }
            ),
        ),
    )
    http.tambah(
        lambda u, p: u == ARC_ROOT + "/Peta_Hanya_Lihat/MapServer",
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "supportedQueryFormats": "JSON",
                    "capabilities": "Map",
                    "spatialReference": {"wkid": 4326},
                    "layers": [{"id": 0, "name": "Citra", "subLayerIds": None}],
                }
            ),
        ),
    )
    http.tambah(
        lambda u, p: u == ARC_ROOT + "/RDTR/RDTR_Contoh/MapServer/1/query"
        and str(p.get("returnCountOnly") or "").lower() == "true",
        lambda u, p: ResponsPalsu(u, 200, json.dumps({"count": 3933})),
    )
    http.tambah(
        lambda u, p: u == ARC_ROOT + "/RDTR/RDTR_Contoh/MapServer/1/query",
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "properties": {"zona": "Permukiman"},
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [[
                                    [685000, 9273000],
                                    [695000, 9273000],
                                    [695000, 9283000],
                                    [685000, 9283000],
                                    [685000, 9273000],
                                ]],
                            },
                        }
                    ],
                }
            ),
        ),
    )


WMS_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<WMS_Capabilities version="1.3.0" xmlns="http://www.opengis.net/wms">
  <Service>
    <Name>WMS</Name>
    <Fees>no conditions apply</Fees>
    <AccessConstraints>none</AccessConstraints>
  </Service>
  <Capability>
    <Layer>
      <Title>Root</Title>
      <Layer>
        <Name>SJIGD:jalan_kab</Name>
        <Title>Jaringan Jalan Kabupaten</Title>
        <Abstract>Jalan kabupaten.</Abstract>
        <KeywordList><Keyword>Transportasi</Keyword></KeywordList>
        <CRS>EPSG:32748</CRS>
        <EX_GeographicBoundingBox>
          <westBoundLongitude>106.0</westBoundLongitude>
          <eastBoundLongitude>107.0</eastBoundLongitude>
          <southBoundLatitude>-7.0</southBoundLatitude>
          <northBoundLatitude>-6.0</northBoundLatitude>
        </EX_GeographicBoundingBox>
      </Layer>
    </Layer>
  </Capability>
</WMS_Capabilities>
"""

WFS_EXCEPTION = """<?xml version="1.0" encoding="UTF-8"?>
<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows">
  <ows:Exception exceptionCode="InvalidParameterValue">
    <ows:ExceptionText>WFS is disabled</ows:ExceptionText>
  </ows:Exception>
</ows:ExceptionReport>
"""

WFS_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:WFS_Capabilities version="2.0.0" xmlns:wfs="http://www.opengis.net/wfs/2.0">
  <FeatureTypeList>
    <FeatureType><Name>SJIGD:jalan_kab</Name></FeatureType>
  </FeatureTypeList>
</wfs:WFS_Capabilities>
"""

CSW_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<csw:Capabilities version="2.0.2" xmlns:csw="http://www.opengis.net/cat/csw/2.0.2"/>
"""

CSW_WMS_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<WMS_Capabilities version="1.3.0" xmlns="http://www.opengis.net/wms">
  <Service><Name>WMS</Name></Service>
  <Capability>
    <Layer>
      <Title>Root</Title>
      <Layer>
        <Name>palapa:Lokasi_Radio</Name>
        <Title>Lokasi Radio</Title>
      </Layer>
    </Layer>
  </Capability>
</WMS_Capabilities>
"""

CSW_RECORDS = """<?xml version="1.0" encoding="UTF-8"?>
<csw:GetRecordsResponse xmlns:csw="http://www.opengis.net/cat/csw/2.0.2"
  xmlns:dc="http://purl.org/dc/elements/1.1/"
  xmlns:dct="http://purl.org/dc/terms/">
  <csw:SearchResults numberOfRecordsMatched="1" numberOfRecordsReturned="1" nextRecord="0">
    <csw:Record>
      <dc:identifier>Lokasi_Radio_2026</dc:identifier>
      <dc:title>Lokasi Radio 2026</dc:title>
      <dc:subject>Utilities</dc:subject>
      <dct:references scheme="OGC:WMS">https://csw.contoh.go.id/geoserver/palapa/wms</dct:references>
      <dct:modified>2026-06-24T13:00:00</dct:modified>
      <dct:abstract>Lokasi menara radio.</dct:abstract>
    </csw:Record>
  </csw:SearchResults>
</csw:GetRecordsResponse>
"""


def siapkan_ogc(http):
    # Portal WMS-only (WFS membalas ExceptionReport 200 OK)
    http.tambah(
        lambda u, p: u == OGC_WMS_ONLY + "/geoserver/ows" and p.get("service") == "WMS",
        lambda u, p: ResponsPalsu(u, 200, WMS_CAPS),
    )
    http.tambah(
        lambda u, p: u == OGC_WMS_ONLY + "/geoserver/ows" and p.get("service") == "WFS",
        lambda u, p: ResponsPalsu(u, 200, WFS_EXCEPTION),
    )

    # Portal WMS + WFS aktif
    http.tambah(
        lambda u, p: u == OGC_WFS + "/geoserver/ows" and p.get("service") == "WMS",
        lambda u, p: ResponsPalsu(u, 200, WMS_CAPS),
    )
    http.tambah(
        lambda u, p: u == OGC_WFS + "/geoserver/ows"
        and p.get("service") == "WFS"
        and p.get("request") == "GetCapabilities",
        lambda u, p: ResponsPalsu(u, 200, WFS_CAPS),
    )
    http.tambah(
        lambda u, p: u == OGC_WFS + "/geoserver/ows"
        and p.get("service") == "WFS"
        and p.get("request") == "GetFeature",
        lambda u, p: ResponsPalsu(
            u,
            200,
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "totalFeatures": 1,
                    "features": [
                        {
                            "type": "Feature",
                            "id": "jalan.1",
                            "properties": {"nama": "Jl. Contoh"},
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [
                                    [688000, 9275000],
                                    [692000, 9280000],
                                ],
                            },
                        }
                    ],
                }
            ),
        ),
    )

    # Portal CSW (tanpa WMS di /geoserver/ows)
    http.tambah(
        lambda u, p: u == OGC_CSW + "/csw" and p.get("request") == "GetCapabilities",
        lambda u, p: ResponsPalsu(u, 200, CSW_CAPS),
    )
    http.tambah(
        lambda u, p: u == OGC_CSW + "/csw" and p.get("request") == "GetRecords",
        lambda u, p: ResponsPalsu(u, 200, CSW_RECORDS),
    )
    http.tambah(
        lambda u, p: u == OGC_CSW + "/geoserver/palapa/wms"
        and p.get("request") == "GetCapabilities",
        lambda u, p: ResponsPalsu(u, 200, CSW_WMS_CAPS),
    )


def main():
    app = QgsApplication([], False)
    app.initQgis()
    vektor = None
    try:
        aoi = modul_aoi.dari_teks(AOI_TEKS, sumber="uji fase 5")
        http = HttpPalsu()
        siapkan_arcgis(http)
        siapkan_ogc(http)

        # ----------------------------------------------------- ArcGIS REST
        portal_arc = {
            "id": "kab-bogor",
            "nama": "Geoportal Kabupaten Bogor",
            "tingkat": "kabupaten",
            "wilayah": "Kabupaten Bogor",
            "url": ARC_BASE,
            "tipe": "arcgis_rest",
        }
        arc = AdapterArcgis(portal_arc, http, Cache(penyimpan=PenyimpanMemori()))
        hasil_arc = arc.cek()
        cek("ArcGIS cek() menemukan /server/rest/services", hasil_arc["status"] == "ok", str(hasil_arc))
        cek("ArcGIS cek() membaca versi", hasil_arc["versi"] == "10.71", str(hasil_arc))

        kat_arc = arc.cari()
        by_id = {x["id"]: x for x in kat_arc}
        cek("ArcGIS melewati Group Layer & folder System", len(kat_arc) == 2 and "RDTR/RDTR_Contoh/MapServer:0" not in by_id, str(list(by_id)))
        pola = by_id["RDTR/RDTR_Contoh/MapServer:1"]
        hanya_lihat = by_id["Peta_Hanya_Lihat/MapServer:0"]
        cek("ArcGIS geoJSON + Query -> bisa_unduh=True", pola["bisa_unduh"] is True)
        cek("ArcGIS tanpa geoJSON -> bisa_unduh=False (jujur)", hanya_lihat["bisa_unduh"] is False)
        cek("ArcGIS lisensi kosong -> Tidak dinyatakan", pola["lisensi"] == "Tidak dinyatakan", pola["lisensi"])

        try:
            arc.unduh(hanya_lihat, aoi, "x.gpkg")
        except KesalahanPlugin:
            cek("ArcGIS unduh() tanpa geoJSON ditolak jujur", True)
        else:
            cek("ArcGIS unduh() tanpa geoJSON ditolak jujur", False)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            # Cuplikan ArcGIS saat fitur > 1000 tetapi server mendukung resultRecordCount
            bahan_arc = arc.siapkan_muat(pola)
            cek(
                "ArcGIS siapkan_muat() berhasil untuk layer >1000 fitur via resultRecordCount",
                bool(bahan_arc and bahan_arc.get("data", {}).get("features")),
            )

            gpkg_arc = os.path.join(temp, "arc.gpkg")
            arc.unduh(pola, aoi, gpkg_arc)
            vektor = QgsVectorLayer("%s|layername=Pola_Ruang" % gpkg_arc, "uji", "ogr")
            cek("ArcGIS GPKG valid", vektor.isValid())
            cek("ArcGIS mempertahankan CRS asli 32748", "32748" in vektor.crs().authid(), vektor.crs().authid())
            cek("ArcGIS memotong poligon ke AOI", vektor.featureCount() == 1 and 0 < next(vektor.getFeatures()).geometry().area() < 30_000_000)
            vektor = None

            # ------------------------------------------------- OGC WMS-only
            ogc1 = AdapterOgc(
                {"id": "kab-banjar", "nama": "Geoservis Banjar", "tingkat": "kabupaten", "url": OGC_WMS_ONLY, "tipe": "ogc_generic"},
                http,
                Cache(penyimpan=PenyimpanMemori()),
            )
            cek_wms = ogc1.cek()
            cek("OGC WMS-only cek() ok", cek_wms["status"] == "ok" and "tidak aktif" in cek_wms["pesan"], str(cek_wms))
            kat_wms = ogc1.cari()
            cek("OGC WMS-only jujur bisa_unduh=False saat ExceptionReport", len(kat_wms) == 1 and kat_wms[0]["bisa_unduh"] is False)
            cek("OGC AccessConstraints none -> Tidak dinyatakan", kat_wms[0]["lisensi"] == "Tidak dinyatakan", kat_wms[0]["lisensi"])
            try:
                ogc1.unduh(kat_wms[0], aoi, os.path.join(temp, "gagal.gpkg"))
            except KesalahanPlugin:
                cek("OGC unduh() saat WFS mati ditolak jujur", True)
            else:
                cek("OGC unduh() saat WFS mati ditolak jujur", False)

            # ------------------------------------------------- OGC WMS+WFS
            ogc2 = AdapterOgc(
                {"id": "kab-wfs", "nama": "Geoservis WFS", "tingkat": "kabupaten", "url": OGC_WFS, "tipe": "ogc_generic"},
                http,
                Cache(penyimpan=PenyimpanMemori()),
            )
            kat_wfs = ogc2.cari(bbox=aoi.bbox())
            cek("OGC WMS+WFS bisa_unduh=True", len(kat_wfs) == 1 and kat_wfs[0]["bisa_unduh"] is True)
            gpkg_ogc = os.path.join(temp, "ogc.gpkg")
            ogc2.unduh(kat_wfs[0], aoi, gpkg_ogc)
            vektor = QgsVectorLayer("%s|layername=Jaringan_Jalan_Kabupaten" % gpkg_ogc, "uji2", "ogr")
            cek("OGC GPKG valid & berisi fitur", vektor.isValid() and vektor.featureCount() == 1)
            vektor = None

            # ------------------------------------------------- OGC CSW
            ogc3 = AdapterOgc(
                {"id": "kab-batang", "nama": "Geoportal Batang", "tingkat": "kabupaten", "url": OGC_CSW, "tipe": "ogc_generic"},
                http,
                Cache(penyimpan=PenyimpanMemori()),
            )
            cek("OGC CSW cek() ok", ogc3.cek()["status"] == "ok")
            kat_csw = ogc3.cari()
            cek("OGC CSW membaca record & tautan WMS", len(kat_csw) == 1 and kat_csw[0]["wms_url"].endswith("/palapa/wms"), str(kat_csw))
            cek(
                "OGC CSW mencocokkan layer_name ke WMS GetCapabilities",
                kat_csw and kat_csw[0]["layer_name"] == "palapa:Lokasi_Radio",
                str(kat_csw[0]["layer_name"] if kat_csw else ""),
            )
            cek("OGC CSW tanpa OGC:WFS -> bisa_unduh=False", kat_csw[0]["bisa_unduh"] is False)

        cek("adapter_untuk('arcgis_rest') tersedia", adapter_untuk("arcgis_rest", portal_arc, http) is not None)
        cek("adapter_untuk('ogc_generic') tersedia", adapter_untuk("ogc_generic", portal_arc, http) is not None)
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
