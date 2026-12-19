"""AOI: dari layer, dari kanvas, atau dari teks WKT/GeoJSON.

Objek ``Aoi`` menyimpan geometri dalam WGS84 sebagai WKT dan menyediakan
serialisasi GeoJSON, bbox untuk query, dan luas untuk pemeriksaan batas
(default 0,25 derajat persegi per permintaan).
"""

import json

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDistanceArea,
    QgsGeometry,
    QgsJsonUtils,
    QgsMapLayer,
    QgsProject,
    QgsUnitTypes,
    QgsWkbTypes,
)

from .errors import DataTidakValid

CRS_WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")


def _pastikan_poligon(geometri):
    if geometri is None or geometri.isNull() or geometri.isEmpty():
        raise DataTidakValid("Geometri AOI kosong.")
    tipe = QgsWkbTypes.geometryType(QgsWkbTypes.flatType(geometri.wkbType()))
    if tipe != QgsWkbTypes.PolygonGeometry:
        raise DataTidakValid("AOI harus poligon; titik atau garis tidak bisa dipakai.")


class Aoi:
    """Area of interest dalam WGS84."""

    def __init__(self, wkt, sumber=""):
        self.wkt = wkt
        self.sumber = sumber or "AOI"

    # -- turunan ----------------------------------------------------------
    @property
    def geometri(self):
        geometri = QgsGeometry.fromWkt(self.wkt)
        _pastikan_poligon(geometri)
        return geometri

    def bbox(self):
        """(minx, miny, maxx, maxy) dalam derajat."""
        kotal = self.geometri.boundingBox()
        return (
            kotal.xMinimum(),
            kotal.yMinimum(),
            kotal.xMaximum(),
            kotal.yMaximum(),
        )

    def luas_derajat(self):
        return abs(float(self.geometri.area()))

    def luas_km2(self):
        pengukur = QgsDistanceArea()
        pengukur.setEllipsoid("WGS84")
        pengukur.setSourceCrs(CRS_WGS84, QgsProject.instance().transformContext())
        luas = pengukur.measureArea(self.geometri)
        return pengukur.convertAreaMeasurement(luas, QgsUnitTypes.AreaSquareKilometers)

    def geojson(self):
        return json.loads(self.geometri.asJson())

    def fitur_geojson(self):
        return {
            "type": "Feature",
            "geometry": self.geojson(),
            "properties": {"sumber": self.sumber},
        }

    def ringkas(self):
        return "AOI %s · %.4f°² · %.0f km²" % (
            self.sumber,
            self.luas_derajat(),
            self.luas_km2(),
        )

    def melebihi(self, batas_derajat):
        return self.luas_derajat() > float(batas_derajat)

    def __repr__(self):
        return "<Aoi %s %.4f derajat2>" % (self.sumber, self.luas_derajat())


def dari_geometri(geometri, sumber="", crs=None):
    """Bangun AOI dari geometri QGIS, diproyeksikan ke WGS84 bila perlu."""
    if geometri is None or geometri.isNull() or geometri.isEmpty():
        raise DataTidakValid("Geometri AOI kosong.")
    salinan = QgsGeometry(geometri)
    if crs is not None and crs.isValid() and crs != CRS_WGS84:
        ubah = QgsCoordinateTransform(
            crs, CRS_WGS84, QgsProject.instance().transformContext()
        )
        salinan.transform(ubah)
    _pastikan_poligon(salinan)
    return Aoi(salinan.asWkt(), sumber=sumber)


def dari_layer(layer, hanya_terpilih=False, sumber=None):
    """Gabungkan geometri satu layer vektor menjadi satu AOI."""
    if layer is None or layer.type() != QgsMapLayer.VectorLayer:
        raise DataTidakValid("Pilih layer vektor terlebih dahulu.")
    if not layer.crs().isValid():
        raise DataTidakValid("Layer '%s' tidak punya CRS yang sah." % layer.name())

    fitur = layer.selectedFeatures() if hanya_terpilih else layer.getFeatures()
    bagian = [QgsGeometry(f.geometry()) for f in fitur if f.hasGeometry()]
    if not bagian:
        if hanya_terpilih:
            raise DataTidakValid("Tidak ada fitur terpilih di layer '%s'." % layer.name())
        raise DataTidakValid("Layer '%s' tidak punya geometri." % layer.name())

    gabungan = QgsGeometry.unaryUnion(bagian)
    asal = sumber or ("layer %s%s" % (layer.name(), " (terpilih)" if hanya_terpilih else ""))
    return dari_geometri(gabungan, sumber=asal, crs=layer.crs())


def dari_kanvas(iface, sumber="kanvas"):
    """AOI berupa kotak batas kanvas saat ini."""
    if iface is None:
        raise DataTidakValid("Kanvas QGIS tidak tersedia.")
    kanvas = iface.mapCanvas()
    kotal = kanvas.extent()
    if kotal.isEmpty():
        raise DataTidakValid("Kanvas belum menampilkan wilayah; geser peta dulu.")
    geometri = QgsGeometry.fromRect(kotal)
    return dari_geometri(
        geometri, sumber=sumber, crs=kanvas.mapSettings().destinationCrs()
    )


def _geometri_dari_teks_geojson(teks):
    """Baca geometri GeoJSON dengan API yang ada di QGIS 3.28 maupun 3.44."""
    if hasattr(QgsJsonUtils, "geometryFromGeoJson"):
        return QgsJsonUtils.geometryFromGeoJson(teks)
    return QgsGeometry.fromGeoJson(teks)  # QGIS 3.28


def _geometri_dari_geojson(data):
    tipe = data.get("type") if isinstance(data, dict) else None
    if tipe == "FeatureCollection":
        bagian = []
        for fitur in data.get("features", []) or []:
            geometri = fitur.get("geometry") if isinstance(fitur, dict) else None
            if geometri:
                bagian.append(_geometri_dari_teks_geojson(json.dumps(geometri)))
        if not bagian:
            raise DataTidakValid("GeoJSON tidak berisi geometri.")
        return QgsGeometry.unaryUnion(bagian)
    if tipe == "Feature":
        geometri = data.get("geometry")
        if not geometri:
            raise DataTidakValid("Feature GeoJSON tidak berisi geometri.")
        return _geometri_dari_teks_geojson(json.dumps(geometri))
    return _geometri_dari_teks_geojson(json.dumps(data))


def dari_teks(teks, sumber="tempel"):
    """AOI dari WKT atau GeoJSON; keduanya dianggap EPSG:4326."""
    teks = (teks or "").strip()
    if not teks:
        raise DataTidakValid("Teks AOI kosong.")
    if teks[0] in "{[":
        try:
            data = json.loads(teks)
        except ValueError as exc:
            raise DataTidakValid("GeoJSON tidak bisa dibaca.", detail=str(exc))
        geometri = _geometri_dari_geojson(data)
    else:
        geometri = QgsGeometry.fromWkt(teks)
    return dari_geometri(geometri, sumber=sumber, crs=CRS_WGS84)
