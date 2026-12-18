"""Tulis hasil unduhan vektor ke GeoPackage beserta tabel metadata sumber.

Bagian 9 dan 10 rencana: satu GeoPackage per sesi, satu layer per dataset, dan
tabel ``_meta_unduhan`` yang wajib ikut supaya hasil bisa dipertanggungjawabkan.
Berkas ``atribusi.txt`` di folder yang sama memuat keterangan yang sama dalam
bentuk teks siap tempel.

Nilai metadata diambil apa adanya dari adapter. Kalau sumber tidak menyatakan
lisensi, yang ditulis ``Tidak dinyatakan`` — modul ini tidak pernah mengarang
lisensi.
"""

import logging
import os
import threading

from .errors import DataTidakValid, KesalahanPlugin

LOG = logging.getLogger(__name__)

_KUNCI_PETA = threading.Lock()
_KUNCI_BERKAS = {}


def kunci_berkas(tujuan):
    """Kembalikan ``threading.Lock`` bersama per jalur berkas GeoPackage."""
    jalur = os.path.normcase(os.path.abspath(str(tujuan or "").strip()))
    with _KUNCI_PETA:
        kunci = _KUNCI_BERKAS.get(jalur)
        if kunci is None:
            kunci = threading.Lock()
            _KUNCI_BERKAS[jalur] = kunci
        return kunci

NAMA_TABEL_META = "_meta_unduhan"
NAMA_BERKAS_ATRIBUSI = "atribusi.txt"

# (nama kolom, tipe OGR)
KOLOM_META = (
    ("layer", "string"),
    ("sumber_judul", "string"),
    ("sumber_pemilik", "string"),
    ("portal_id", "string"),
    ("sumber_url", "string"),
    ("atribusi_teks", "string"),
    ("lisensi", "string"),
    ("lisensi_url", "string"),
    ("batasan", "string"),
    ("waktu_unduh", "string"),
    ("aoi_wkt", "string"),
    ("modifikasi", "string"),
    ("jumlah_fitur", "integer"),
)


def nama_layer_aman(teks, cadangan="layer"):
    """Ubah judul dataset menjadi nama layer GeoPackage yang sah."""
    hasil = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(teks or ""))
    hasil = "_".join(bagian for bagian in hasil.split("_") if bagian)
    return (hasil[:60] or cadangan)


def _ogr():
    try:
        from osgeo import ogr
    except ImportError as exc:  # pragma: no cover - GDAL selalu ada di QGIS
        raise KesalahanPlugin("GDAL/OGR tidak tersedia di Python QGIS.", detail=str(exc))
    return ogr


def _tulis_vektor_writer(layer, tujuan):
    from qgis.core import QgsCoordinateTransformContext, QgsVectorFileWriter

    opsi = QgsVectorFileWriter.SaveVectorOptions()
    opsi.driverName = "GPKG"
    opsi.layerName = layer.name()
    opsi.fileEncoding = "UTF-8"
    opsi.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteLayer
        if os.path.exists(tujuan)
        else QgsVectorFileWriter.CreateOrOverwriteFile
    )
    keluaran = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, tujuan, QgsCoordinateTransformContext(), opsi
    )
    kode, pesan = keluaran[0], keluaran[1]
    if int(kode) != 0:  # 0 = Success / NoError
        raise KesalahanPlugin(
            "Gagal menulis GeoPackage: %s" % (pesan or "kode %s" % kode)
        )


def _layer_dari_geojson(geojson, nama):
    """Buka GeoJSON hasil server sebagai layer OGR di berkas sementara."""
    import json
    import tempfile

    from qgis.core import QgsVectorLayer

    if isinstance(geojson, dict):
        jumlah = len(geojson.get("features") or [])
        if geojson.get("type") == "FeatureCollection" and not jumlah:
            raise DataTidakValid(
                "AOI ini tidak beririsan dengan dataset; tidak ada fitur untuk disimpan."
            )

    berkas = tempfile.NamedTemporaryFile(
        "w", suffix=".geojson", prefix="geoportal_", delete=False, encoding="utf-8"
    )
    try:
        json.dump(geojson, berkas, ensure_ascii=False)
    finally:
        berkas.close()

    layer = QgsVectorLayer(berkas.name, nama, "ogr")
    if not layer.isValid():
        layer = None
        try:
            os.unlink(berkas.name)
        except OSError:
            pass
        raise DataTidakValid("Balasan server tidak bisa dibaca sebagai vektor.")
    return layer, berkas.name


def layer_memori(geojson, nama_layer):
    """Layer ``memory`` dari balasan GeoJSON, tanpa menyalin ulang pembacaan.

    OGR membaca GeoJSON-nya (jalur yang sama dengan ``tulis_vektor``), lalu
    fitur disalin apa adanya ke provider ``memory``. Berkas sementara dihapus
    setelah disalin, jadi layer hasil tidak bergantung pada berkas itu.
    """
    from qgis.core import QgsFeature, QgsMemoryProviderUtils

    sumber, berkas = _layer_dari_geojson(geojson, nama_layer)
    try:
        layer = QgsMemoryProviderUtils.createMemoryLayer(
            nama_layer, sumber.fields(), sumber.wkbType(), sumber.crs()
        )
        if layer is None or not layer.isValid():
            raise KesalahanPlugin(
                "Layer memori untuk %s tidak bisa dibuat." % nama_layer
            )
        layer.dataProvider().addFeatures([QgsFeature(f) for f in sumber.getFeatures()])
        layer.updateExtents()
        return layer
    finally:
        sumber = None
        try:
            os.unlink(berkas)
        except OSError:
            LOG.debug("Berkas GeoJSON sementara tidak terhapus: %s", berkas)


def _potong_layer_aoi(layer, aoi, nama_layer):
    """Potong fitur ``layer`` ke poligon ``aoi`` dalam CRS ``layer``."""
    from qgis.core import (
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsCoordinateTransformContext,
        QgsFeature,
        QgsGeometry,
        QgsMemoryProviderUtils,
        QgsWkbTypes,
    )

    crs_tujuan = layer.crs()
    aoi_geom = QgsGeometry(aoi.geometri)
    crs_wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    if crs_tujuan.isValid() and crs_tujuan != crs_wgs84:
        ubah = QgsCoordinateTransform(
            crs_wgs84, crs_tujuan, QgsCoordinateTransformContext()
        )
        aoi_geom.transform(ubah)

    tipe_tujuan = layer.wkbType()
    hasil = QgsMemoryProviderUtils.createMemoryLayer(
        nama_layer, layer.fields(), layer.wkbType(), crs_tujuan
    )
    if hasil is None or not hasil.isValid():
        raise KesalahanPlugin("Layer memori sementara untuk pemotongan AOI gagal dibuat.")

    fitur_masuk = []
    for f in layer.getFeatures():
        if not f.hasGeometry():
            continue
        geom = f.geometry()
        if not geom.intersects(aoi_geom):
            continue
        potong = geom.intersection(aoi_geom)
        if potong is None or potong.isNull() or potong.isEmpty():
            continue
        # geometryType() hanya membedakan point/line/polygon. Ia menganggap
        # Polygon dan MultiPolygon sama, padahal provider memory tetap menolak
        # multipart saat layer tujuan bertipe singlepart (dan sebaliknya).
        if potong.wkbType() != tipe_tujuan:
            bagian = potong.coerceToType(layer.wkbType())
            if not bagian:
                continue
            for sub in bagian:
                if sub is None or sub.isNull() or sub.isEmpty():
                    continue
                baru = QgsFeature(hasil.fields())
                baru.setAttributes(f.attributes())
                baru.setGeometry(sub)
                fitur_masuk.append(baru)
            continue
        baru = QgsFeature(hasil.fields())
        baru.setAttributes(f.attributes())
        baru.setGeometry(potong)
        fitur_masuk.append(baru)

    if not fitur_masuk:
        raise DataTidakValid(
            "AOI ini tidak beririsan dengan dataset; tidak ada fitur untuk disimpan."
        )
    ditambahkan = hasil.dataProvider().addFeatures(fitur_masuk)
    sukses = ditambahkan[0] if isinstance(ditambahkan, tuple) else ditambahkan
    if not sukses or hasil.featureCount() != len(fitur_masuk):
        raise KesalahanPlugin(
            "Provider layer memori menolak sebagian fitur hasil pemotongan AOI."
        )
    hasil.updateExtents()
    return hasil


def tulis_vektor(geojson, tujuan, nama_layer, crs=None, meta=None, aoi=None):
    """Tulis satu layer vektor ke ``tujuan`` (GPKG) dan catat metadatanya.

    ``crs`` adalah auth ID CRS asli geometri (mis. ``"EPSG:32750"``); kalau
    ``None`` dipakai CRS dari layer sementara (GeoJSON baku = EPSG:4326).
    Jika ``aoi`` diberikan, fitur disaring dan dipotong ke poligon AOI sebelum
    ditulis. Berkas yang sudah ada tidak dihapus: layer dengan nama sama
    ditimpa, layer lain tetap.
    """
    from qgis.core import QgsCoordinateReferenceSystem

    tujuan = str(tujuan or "").strip()
    if not tujuan.lower().endswith(".gpkg"):
        raise DataTidakValid("Hasil vektor harus disimpan sebagai .gpkg.")
    folder = os.path.dirname(os.path.abspath(tujuan))
    if folder:
        os.makedirs(folder, exist_ok=True)

    layer, berkas = _layer_dari_geojson(geojson, nama_layer)
    terpotong = None
    baris = dict(meta or {})
    baris["layer"] = nama_layer
    baris.setdefault("modifikasi", "tidak ada")
    try:
        if crs:
            acuan = QgsCoordinateReferenceSystem(str(crs))
            layer.setCrs(
                acuan if acuan.isValid() else QgsCoordinateReferenceSystem("EPSG:4326")
            )
        elif not layer.crs().isValid():
            layer.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        target_layer = layer
        if aoi is not None:
            terpotong = _potong_layer_aoi(layer, aoi, nama_layer)
            target_layer = terpotong
        jumlah = target_layer.featureCount()
        baris["jumlah_fitur"] = jumlah
        with kunci_berkas(tujuan):
            _tulis_vektor_writer(target_layer, tujuan)
            _tulis_meta(tujuan, baris)
            _tulis_atribusi(tujuan, baris)
    finally:
        terpotong = None
        layer = None
        try:
            os.unlink(berkas)
        except OSError:
            LOG.debug("Berkas GeoJSON sementara tidak terhapus: %s", berkas)

    return {
        "path": tujuan,
        "layer": nama_layer,
        "jumlah_fitur": jumlah,
        "modifikasi": baris["modifikasi"],
    }


def _tulis_meta(tujuan, baris):
    """Tambahkan satu baris ke tabel ``_meta_unduhan`` di dalam GeoPackage."""
    ogr = _ogr()
    sumber = ogr.Open(tujuan, 1)
    if sumber is None:
        raise KesalahanPlugin("GeoPackage tidak bisa dibuka untuk metadata: %s" % tujuan)
    try:
        tabel = sumber.GetLayerByName(NAMA_TABEL_META)
        if tabel is None:
            tabel = sumber.CreateLayer(NAMA_TABEL_META, geom_type=ogr.wkbNone)
            if tabel is None:
                raise KesalahanPlugin("Tabel %s tidak bisa dibuat." % NAMA_TABEL_META)
            for nama, tipe in KOLOM_META:
                tabel.CreateField(
                    ogr.FieldDefn(nama, ogr.OFTInteger if tipe == "integer" else ogr.OFTString)
                )
        definisi = tabel.GetLayerDefn()
        fitur = ogr.Feature(definisi)
        for nama, tipe in KOLOM_META:
            if definisi.GetFieldIndex(nama) < 0:
                continue
            nilai = baris.get(nama)
            if tipe == "integer":
                fitur.SetField(nama, int(nilai or 0))
            else:
                fitur.SetField(nama, str(nilai if nilai is not None else ""))
        if tabel.CreateFeature(fitur) != 0:
            raise KesalahanPlugin("Baris metadata gagal ditulis ke %s." % tujuan)
        tabel = None
    finally:
        sumber = None


def _tulis_atribusi(tujuan, baris):
    """Tulis/ tambahkan keterangan sumber ke ``atribusi.txt`` di folder hasil."""
    jalur = os.path.join(os.path.dirname(os.path.abspath(tujuan)), NAMA_BERKAS_ATRIBUSI)
    try:
        with kunci_berkas(jalur):
            baru = not os.path.exists(jalur)
            with open(jalur, "a", encoding="utf-8") as berkas:
                if baru:
                    berkas.write("ATRIBUSI DAN LISENSI HASIL UNDUHAN\n")
                    berkas.write(
                        "Data publik untuk analisis, bukan alat bukti hukum.\n"
                        "Lisensi mengikuti sumber masing-masing; lisensi kosong berarti "
                        "sumber tidak menyatakannya.\n\n"
                    )
                berkas.write("Dataset    : %s\n" % (baris.get("sumber_judul") or baris.get("layer")))
                berkas.write("Pemilik    : %s\n" % (baris.get("sumber_pemilik") or "-"))
                berkas.write("Portal     : %s\n" % (baris.get("portal_id") or "-"))
                berkas.write("Sumber URL : %s\n" % (baris.get("sumber_url") or "-"))
                berkas.write("Lisensi    : %s\n" % (baris.get("lisensi") or "Tidak dinyatakan"))
                if baris.get("lisensi_url"):
                    berkas.write("Lisensi URL: %s\n" % baris["lisensi_url"])
                if baris.get("batasan"):
                    berkas.write("Batasan    : %s\n" % baris["batasan"])
                berkas.write("Atribusi   : %s\n" % (baris.get("atribusi_teks") or "-"))
                berkas.write("Diunduh    : %s\n" % (baris.get("waktu_unduh") or "-"))
                berkas.write("Modifikasi : %s\n" % (baris.get("modifikasi") or "tidak ada"))
                berkas.write("\n")
    except OSError:
        LOG.warning("Tidak bisa menulis %s", jalur, exc_info=True)
