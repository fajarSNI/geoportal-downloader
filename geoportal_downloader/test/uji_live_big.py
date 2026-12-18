"""Uji adapter BIG sungguhan: RBI tanpa AOI dan DEMNAS dengan AOI kecil.

Skrip manual fase 3. Menjalankan seluruh jalur adapter ``big_rbi`` dan
``big_demnas`` terhadap ``geoservices.big.go.id``: cek(), cari(), unduh(), lalu
memeriksa berkas hasilnya (GeoPackage / GeoTIFF) supaya laporan tidak hanya
mengandalkan "tidak ada exception".

Butuh PyQGIS (untuk raster, AOI DEMNAS, dan geopackage):

    QT_QPA_PLATFORM=offscreen "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" \
        test/uji_live_big.py

Opsi:

    --aoi test/data/aoi_kecil.geojson   AOI khusus unduhan DEMNAS (baku)
    --layanan NAMA                      paksa satu service RBI
    --lewati-rbi / --lewati-demnas      lewati salah satu adapter
    --folder DIR                        folder hasil (baku: temp)

Hasil ditulis ke folder sementara (bukan ke repo). Keluar dengan kode 1 kalau
ada langkah gagal.
"""

import argparse
import json
import os
import sys
import tempfile
import time
import traceback

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core import adapter as modul_adapter  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.http import HttpClient  # noqa: E402

HASIL = []
GAGAL = 0


def langkah(nama, fungsi):
    """Jalankan satu langkah, catat OK/GAGAL tanpa menghentikan uji."""
    global GAGAL
    mulai = time.monotonic()
    print("\n>> %s" % nama, flush=True)
    try:
        nilai = fungsi()
    except Exception as exc:
        GAGAL += 1
        print("   GAGAL %.1fs: %s: %s" % (time.monotonic() - mulai, type(exc).__name__, exc))
        detail = getattr(exc, "detail", "")
        if detail:
            print("   detail: %s" % str(detail)[:400])
        jejak = traceback.format_exc().strip().splitlines()
        for baris in jejak[-4:]:
            print("   | %s" % baris)
        HASIL.append((nama, "GAGAL", str(exc)))
        return None
    print("   OK %.1fs" % (time.monotonic() - mulai))
    HASIL.append((nama, "OK", ""))
    return nilai


def portal(jalur, portal_id):
    with open(jalur, encoding="utf-8") as berkas:
        data = json.load(berkas)
    for entri in data.get("portal", []):
        if entri.get("id") == portal_id:
            return entri
    raise SystemExit("Portal %s tidak ada di portals.json" % portal_id)


def baca_aoi(jalur):
    with open(jalur, encoding="utf-8") as berkas:
        return modul_aoi.dari_teks(berkas.read(), sumber="uji live %s" % os.path.basename(jalur))


def periksa_gpkg(jalur):
    """Buka GeoPackage hasil dan laporkan layer, fitur, CRS, isi tabel meta."""
    from osgeo import ogr

    sumber = ogr.Open(jalur)
    if sumber is None:
        raise RuntimeError("GeoPackage hasil tidak bisa dibuka GDAL")
    try:
        nama = [sumber.GetLayerByIndex(i).GetName() for i in range(sumber.GetLayerCount())]
        print("   layer: %s" % nama)
        vektor = [n for n in nama if n != "_meta_unduhan"]
        if not vektor:
            raise RuntimeError("tidak ada layer vektor di GeoPackage")
        lapisan = sumber.GetLayerByName(vektor[0])
        jumlah = lapisan.GetFeatureCount()
        crs = lapisan.GetSpatialRef()
        print("   fitur: %d, CRS: %s" % (jumlah, crs.GetAuthorityName(None) if crs else "?"))
        if jumlah <= 0:
            raise RuntimeError("layer vektor kosong")
        contoh = lapisan.GetNextFeature()
        kolom = [contoh.GetFieldDefnRef(i).GetName() for i in range(contoh.GetFieldCount())]
        print("   kolom: %s" % kolom[:10])
        meta = sumber.GetLayerByName("_meta_unduhan")
        if meta is not None and meta.GetFeatureCount() > 0:
            baris = meta.GetNextFeature()
            for kunci in ("sumber_judul", "lisensi", "sumber_url", "modifikasi", "jumlah_fitur"):
                print("   meta.%s=%s" % (kunci, baris.GetField(kunci)))
        else:
            raise RuntimeError("tabel _meta_unduhan tidak ada/kosong")
        return jumlah
    finally:
        sumber = None


def periksa_tif(jalur, aoi):
    from osgeo import gdal

    gdal.UseExceptions()
    data = gdal.Open(jalur)
    if data is None:
        raise RuntimeError("GeoTIFF hasil tidak bisa dibuka GDAL")
    try:
        lebar, tinggi = data.RasterXSize, data.RasterYSize
        proyeksi = data.GetProjection()
        geotrans = data.GetGeoTransform()
        pita = data.GetRasterBand(1)
        stat = pita.GetStatistics(True, True)
        print("   ukuran: %dx%d, tipe: %s" % (lebar, tinggi, gdal.GetDataTypeName(pita.DataType)))
        print("   transform: %s" % (tuple(round(v, 6) for v in geotrans),))
        print("   statistik: min=%.2f max=%.2f mean=%.2f" % (stat[0], stat[1], stat[2]))
        print("   tag: %s" % data.GetMetadata())
        if not proyeksi:
            raise RuntimeError("GeoTIFF hasil tidak punya proyeksi")
        minx, miny, maxx, maxy = aoi.bbox()
        kiri = geotrans[0]
        atas = geotrans[3]
        print(
            "   bbox hasil: %.6f,%.6f .. %.6f,%.6f (AOI %.6f,%.6f .. %.6f,%.6f)"
            % (kiri, atas + geotrans[5] * tinggi, kiri + geotrans[1] * lebar, atas, minx, miny, maxx, maxy)
        )
        return lebar, tinggi
    finally:
        data = None


def pp(nama, nilai, satuan=""):
    print("   %s: %s%s" % (nama, nilai, satuan))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--aoi",
        default=os.path.join(AKAR, "test", "data", "aoi_kecil.geojson"),
        help="AOI khusus unduhan DEMNAS",
    )
    parser.add_argument("--layanan", default="")
    parser.add_argument("--folder", default="")
    parser.add_argument("--lewati-rbi", action="store_true")
    parser.add_argument("--lewati-demnas", action="store_true")
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()

    folder = args.folder or tempfile.mkdtemp(prefix="uji_big_")
    os.makedirs(folder, exist_ok=True)
    print("AOI DEMNAS: %s" % args.aoi)
    print("Hasil : %s" % folder)

    aoi = langkah("baca AOI", lambda: baca_aoi(args.aoi))
    if aoi is None:
        return 1
    print("   %s" % aoi.ringkas())

    http = HttpClient(timeout=args.timeout, jeda_detik=0.5)
    cache = Cache(penyimpan=PenyimpanMemori())
    jalur_portal = os.path.join(AKAR, "config", "portals.json")

    def progres(bagian, pesan):
        if int(bagian * 100) % 20 == 0 or bagian >= 1.0:
            print("   [%3d%%] %s" % (int(bagian * 100), pesan), flush=True)

    # ---------------- RBI ------------------------------------------------
    if not args.lewati_rbi:
        print("\n=== BIG RBI ===")
        entri_portal = portal(jalur_portal, "big-rbi")
        adp = modul_adapter.adapter_untuk("big_rbi", entri_portal, http=http, cache=cache)
        if adp is None:
            print("GAGAL: adapter big_rbi tidak bisa diimpor")
            return 1

        def cek_rbi():
            hasil = adp.cek()
            pp("cek", hasil)
            if hasil.get("status") != "ok":
                raise RuntimeError("status bukan ok")
            return hasil

        langkah("RBI cek()", cek_rbi)

        def cari_rbi():
            semua = adp.cari()
            pp("jumlah service", len(semua))
            tema = sorted({str(x.get("tema")) for x in semua})
            pp("tema", tema)
            if not semua:
                raise RuntimeError("katalog kosong")
            kata = adp.cari(kata="batas")
            pp("cari 'batas'", len(kata))
            return semua

        daftar = langkah("RBI cari()", cari_rbi) or []

        def pilih(daftar):
            if args.layanan:
                cocok = [x for x in daftar if args.layanan.lower() in str(x["id"]).lower()]
            else:
                cocok = [x for x in daftar if "batas" in str(x["id"]).lower()]
                if not cocok:
                    cocok = daftar
            if not cocok:
                raise RuntimeError("tidak ada service yang cocok")
            print("   dipilih: %s" % cocok[0]["id"])
            return cocok[0]

        terpilih = langkah("RBI pilih service", lambda: pilih(daftar)) if daftar else None

        if terpilih:
            def info_rbi():
                url = adp._url_layanan(adp._nama_layanan(terpilih))
                info = adp._json(url)
                pp("url", url)
                pp("nama", info.get("mapName"))
                pp("spatialReference", info.get("spatialReference"))
                pp("copyrightText", str(info.get("copyrightText"))[:120])
                pp("licenseInfo", str(info.get("licenseInfo"))[:120])
                pp("jumlah layer", len(info.get("layers") or []))
                pp("layer pertama", (info.get("layers") or [{}])[0])
                return info

            langkah("RBI info MapServer", info_rbi)

            def unduh_rbi():
                tujuan = os.path.join(folder, "rbi.gpkg")
                jalur = adp.unduh(terpilih, None, tujuan, progres=progres)
                pp("berkas", jalur)
                pp("ukuran", os.path.getsize(jalur), " byte")
                return jalur

            hasil = langkah("RBI unduh()", unduh_rbi)
            if hasil:
                langkah("RBI periksa GeoPackage", lambda: periksa_gpkg(hasil))

            def muat_rbi():
                id_layer = adp.muat(terpilih)
                if id_layer is None:
                    bahan = adp.siapkan_muat(terpilih)
                    id_layer = adp.pasang_muat(terpilih, bahan)
                pp("layer id", id_layer)
                return id_layer

            langkah("RBI muat()", muat_rbi)

    # ---------------- DEMNAS --------------------------------------------
    if not args.lewati_demnas:
        print("\n=== BIG DEMNAS ===")
        entri_portal = portal(jalur_portal, "big-demnas")
        adp = modul_adapter.adapter_untuk("big_demnas", entri_portal, http=http, cache=cache)
        if adp is None:
            print("GAGAL: adapter big_demnas tidak bisa diimpor")
            return 1

        def cek_dem():
            hasil = adp.cek()
            pp("cek", hasil)
            if hasil.get("status") != "ok":
                raise RuntimeError("status bukan ok")
            return hasil

        langkah("DEMNAS cek()", cek_dem)

        def info_dem():
            info = adp._info()
            for kunci in (
                "pixelSizeX",
                "pixelSizeY",
                "spatialReference",
                "bandCount",
                "pixelType",
                "minPixelSize",
                "maxPixelSize",
                "licenseInfo",
                "copyrightText",
            ):
                pp(kunci, str(info.get(kunci))[:120])
            return info

        info = langkah("DEMNAS info ImageServer", info_dem)

        def cari_dem():
            daftar = adp.cari()
            pp("jumlah item", len(daftar))
            if not daftar:
                raise RuntimeError("katalog kosong")
            pp("lisensi", daftar[0]["lisensi"])
            return daftar[0]

        item_dem = langkah("DEMNAS cari()", cari_dem)

        if info:
            def ukuran():
                lebar, tinggi, kecil = adp._ukuran(aoi.bbox())
                pp("permintaan piksel", "%dx%d (diperkecil=%s)" % (lebar, tinggi, kecil))
                pp("imageSR", adp._image_sr(info))
                return lebar, tinggi

            langkah("DEMNAS hitung ukuran", ukuran)

        if item_dem:
            def unduh_dem():
                tujuan = os.path.join(folder, "demnas.tif")
                jalur = adp.unduh(item_dem, aoi, tujuan, progres=progres)
                pp("berkas", jalur)
                return jalur

            hasil = langkah("DEMNAS unduh()", unduh_dem)
            if hasil:
                langkah("DEMNAS periksa GeoTIFF", lambda: periksa_tif(hasil, aoi))

            def muat_dem():
                id_layer = adp.muat(item_dem)
                pp("layer id", id_layer)
                return id_layer

            langkah("DEMNAS muat()", muat_dem)

    # ---------------- ringkasan -----------------------------------------
    print("\n=== RINGKASAN ===")
    for nama, status, pesan in HASIL:
        print("%-28s %-5s %s" % (nama, status, pesan))
    print("\n%d langkah, %d gagal" % (len(HASIL), GAGAL))
    return 1 if GAGAL else 0


KODE = 1
try:
    KODE = main()
finally:
    app.exitQgis()
    sys.stdout.flush()
    os._exit(KODE)
