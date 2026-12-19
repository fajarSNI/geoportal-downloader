"""Simpan raster hasil ``exportImage`` sebagai GeoTIFF, dipotong ke AOI.

Bagian 9 rencana: raster disimpan dengan CRS asli sumber, lalu di-clip memakai
cutline AOI (``gdal.Warp``). Metadata sumber ditulis ke tag TIFF supaya ikut
terbawa saat berkas dipindahkan, dan overview dibuat agar hasil besar tetap
ringan saat ditampilkan.
"""

import logging
import os
import tempfile

from .errors import DataTidakValid, KesalahanPlugin

LOG = logging.getLogger(__name__)

TAG_META = {
    "lisensi": "LICENSE",
    "atribusi_teks": "ATTRIBUTION",
    "portal_id": "PORTAL_ID",
    "sumber_url": "SOURCE_URL",
    "sumber_judul": "DATASET",
    "waktu_unduh": "DOWNLOADED",
    "modifikasi": "MODIFIED",
    "batasan": "RESTRICTION",
}


def _gdal():
    try:
        from osgeo import gdal
    except ImportError as exc:  # pragma: no cover - GDAL selalu ada di QGIS
        raise KesalahanPlugin("GDAL tidak tersedia di Python QGIS.", detail=str(exc))
    gdal.UseExceptions()
    return gdal


def periksa_isi(isi, batas_wajar=1e30):
    """Periksa TIFF di memori sebelum ditulis ke disk.

    Ditemukan pada uji jaringan 2026-12-04: ImageServer DEMNAS BIG membalas
    200 OK dengan piksel yang tidak pernah diinisialisasi (≈±FLT_MAX) bila
    ukuran piksel keluar lebih halus dari ≈0,00045°; kepala TIFF-nya tetap sah
    sehingga GDAL tidak protes. Fungsi ini membaca nilai piksel sebenarnya.

    Mengembalikan ``{lebar, tinggi, minimum, maksimum, rusak}``.
    """
    if not isi:
        raise DataTidakValid("Server mengirim berkas raster kosong.")

    gdal = _gdal()
    jalur = "/vsimem/geoportal_periksa_%d.tif" % id(isi)
    gdal.FileFromMemBuffer(jalur, isi)
    try:
        data = gdal.Open(jalur)
        if data is None:
            raise DataTidakValid("Balasan server bukan GeoTIFF yang bisa dibaca GDAL.")
        try:
            pita = data.GetRasterBand(1)
            minimum, maksimum = pita.ComputeRasterMinMax(False)
            lebar, tinggi = data.RasterXSize, data.RasterYSize
        finally:
            data = None
    finally:
        try:
            gdal.Unlink(jalur)
        except Exception:
            LOG.debug("Berkas /vsimem tidak terhapus: %s", jalur)

    rusak = abs(minimum) > batas_wajar or abs(maksimum) > batas_wajar
    return {
        "lebar": lebar,
        "tinggi": tinggi,
        "minimum": minimum,
        "maksimum": maksimum,
        "rusak": rusak,
    }


def _tulis_cutline(aoi):
    """Tulis AOI sebagai GeoJSON kecil untuk cutline gdal.Warp."""
    import json

    berkas = tempfile.NamedTemporaryFile(
        "w", suffix=".geojson", prefix="aoi_", delete=False, encoding="utf-8"
    )
    try:
        json.dump(
            {"type": "FeatureCollection", "features": [aoi.fitur_geojson()]}, berkas
        )
    finally:
        berkas.close()
    return berkas.name


def simpan_geotiff(isi, tujuan, aoi=None, meta=None, buat_overview=True):
    """Tulis ``isi`` (bytes TIFF dari server) ke ``tujuan`` dan potong ke AOI.

    Mengembalikan ``{path, crs, lebar, tinggi, modifikasi}``.
    """
    if not isi:
        raise DataTidakValid("Server mengirim berkas raster kosong.")

    gdal = _gdal()
    tujuan = str(tujuan or "").strip()
    if not tujuan.lower().endswith((".tif", ".tiff")):
        raise DataTidakValid("Hasil raster harus disimpan sebagai .tif.")
    folder = os.path.dirname(os.path.abspath(tujuan))
    if folder:
        os.makedirs(folder, exist_ok=True)

    sementara = tempfile.NamedTemporaryFile(
        "wb", suffix=".tif", prefix="geoportal_", delete=False
    )
    try:
        sementara.write(isi)
    finally:
        sementara.close()

    modifikasi = "tidak ada"
    cutline = None
    try:
        sumber = gdal.Open(sementara.name)
        if sumber is None:
            raise DataTidakValid("Balasan server bukan GeoTIFF yang bisa dibaca GDAL.")
        crs = sumber.GetProjection()
        sumber = None

        try:
            if aoi is not None:
                cutline = _tulis_cutline(aoi)
                hasil = gdal.Warp(
                    tujuan,
                    sementara.name,
                    format="GTiff",  # nama driver GDAL, bukan label format
                    cutlineDSName=cutline,
                    cutlineSRS="EPSG:4326",
                    cropToCutline=True,
                    creationOptions=["TILED=YES", "COMPRESS=DEFLATE"],
                    multithread=True,
                )
                if hasil is None:
                    raise KesalahanPlugin("Pemotongan raster ke AOI gagal (gdal.Warp).")
                hasil = None
                modifikasi = "dipotong AOI"
            else:
                salin = gdal.Translate(
                    tujuan,
                    sementara.name,
                    format="GTiff",
                    creationOptions=["TILED=YES", "COMPRESS=DEFLATE"],
                )
                if salin is None:
                    raise KesalahanPlugin("Raster tidak bisa disalin ke GeoTIFF.")
                salin = None
        except KesalahanPlugin:
            raise
        except Exception as exc:  # GDAL melempar RuntimeError saat UseExceptions()
            raise KesalahanPlugin(
                "Raster tidak bisa dipotong/disalin ke GeoTIFF: %s" % exc,
                detail=str(exc),
            )
    finally:
        for jalur in (sementara.name, cutline):
            if jalur:
                try:
                    os.unlink(jalur)
                except OSError:
                    LOG.debug("Berkas sementara tidak terhapus: %s", jalur)

    hasil = gdal.Open(tujuan, gdal.GA_Update)
    if hasil is None:
        raise KesalahanPlugin("GeoTIFF hasil tidak bisa dibuka lagi: %s" % tujuan)
    try:
        for kunci, tag in TAG_META.items():
            nilai = str((meta or {}).get(kunci) or "")
            if nilai:
                hasil.SetMetadataItem(tag, nilai)
        if buat_overview and max(hasil.RasterXSize, hasil.RasterYSize) > 1024:
            hasil.BuildOverviews("AVERAGE", [2, 4, 8])
        lebar, tinggi = hasil.RasterXSize, hasil.RasterYSize
        crs = hasil.GetProjection() or crs
    finally:
        hasil = None

    return {
        "path": tujuan,
        "crs": crs,
        "lebar": lebar,
        "tinggi": tinggi,
        "modifikasi": modifikasi,
    }
