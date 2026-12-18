"""Uji adapter GeoNode sungguhan (jaringan nyata) terhadap simpul Palapa/GeoNode.

Skrip manual fase 4. Menjalankan ``cek()``, ``cari()``, ``muat()`` (WMS), dan
``unduh()`` (WFS -> GeoPackage) terhadap simpul GeoNode aktif di
``config/portals.json`` (baku: ``kota-bukittinggi`` dan ``kab-kotim``), lalu
memeriksa berkas GeoPackage dan tabel ``_meta_unduhan``.

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/uji_live_geonode.py
"""

import argparse
import json
import os
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], False)
app.initQgis()

from geoportal_downloader.core import adapter as modul_adapter  # noqa: E402
from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.http import HttpClient  # noqa: E402

HASIL = []
GAGAL = 0

AOI_BAKU = {
    "kota-bukittinggi": (
        "POLYGON((100.355 -0.315, 100.385 -0.315, 100.385 -0.285, 100.355 -0.285, 100.355 -0.315))"
    ),
    "kab-kotim": (
        "POLYGON((112.70 -2.50, 112.80 -2.50, 112.80 -2.40, 112.70 -2.40, 112.70 -2.50))"
    ),
}


def langkah(nama, fungsi):
    global GAGAL
    mulai = time.monotonic()
    print("\n>> %s" % nama, flush=True)
    try:
        nilai = fungsi()
    except Exception as exc:
        GAGAL += 1
        print("   GAGAL %.1fs: %s: %s" % (time.monotonic() - mulai, type(exc).__name__, exc))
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


def periksa_gpkg(jalur):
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
        auth = "%s:%s" % (crs.GetAuthorityName(None), crs.GetAuthorityCode(None)) if crs else "?"
        print("   fitur: %d, CRS: %s" % (jumlah, auth))
        if jumlah <= 0:
            raise RuntimeError("layer vektor kosong")
        meta = sumber.GetLayerByName("_meta_unduhan")
        if meta is None or meta.GetFeatureCount() <= 0:
            raise RuntimeError("tabel _meta_unduhan tidak ada/kosong")
        baris = meta.GetNextFeature()
        for kunci in ("sumber_judul", "lisensi", "atribusi_teks", "modifikasi", "jumlah_fitur"):
            print("   meta.%s=%s" % (kunci, baris.GetField(kunci)))
        return jumlah
    finally:
        sumber = None


def uji_satu_portal(portal_id, http, cache, folder):
    print("\n=== %s ===" % portal_id)
    entri = portal(os.path.join(AKAR, "config", "portals.json"), portal_id)
    adp = modul_adapter.adapter_untuk("geonode", entri, http=http, cache=cache)
    if adp is None:
        raise RuntimeError("adapter geonode tidak bisa diimpor")

    aoi_wkt = AOI_BAKU.get(portal_id) or AOI_BAKU["kota-bukittinggi"]
    aoi = modul_aoi.dari_teks(aoi_wkt, sumber="uji live %s" % portal_id)

    hasil_cek = langkah("%s cek()" % portal_id, adp.cek)
    if hasil_cek:
        print("   cek: %s" % hasil_cek)

    katalog = langkah(
        "%s cari(bbox)" % portal_id,
        lambda: adp.cari(bbox=aoi.bbox()),
    ) or []
    print("   jumlah dataset: %d" % len(katalog))
    bisa = [x for x in katalog if x.get("bisa_unduh")]
    print("   bisa_unduh=True: %d dari %d" % (len(bisa), len(katalog)))
    if not bisa:
        raise RuntimeError("tidak ada item bisa_unduh di %s" % portal_id)

    terpilih = bisa[0]
    print("   dipilih: %s (%s, %s)" % (terpilih["judul"], terpilih["layer_name"], terpilih["crs"]))

    def muat_wms():
        lid = adp.muat(terpilih)
        if lid is None:
            bahan = adp.siapkan_muat(terpilih)
            lid = adp.pasang_muat(terpilih, bahan)
        return lid

    langkah("%s muat() WMS" % portal_id, muat_wms)

    tujuan = os.path.join(folder, "%s.gpkg" % portal_id)
    hasil_gpkg = langkah(
        "%s unduh() WFS" % portal_id,
        lambda: adp.unduh(terpilih, aoi, tujuan),
    )
    if hasil_gpkg:
        langkah("%s periksa GPKG" % portal_id, lambda: periksa_gpkg(hasil_gpkg))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portal", nargs="*", default=["kota-bukittinggi", "kab-kotim"])
    parser.add_argument("--folder", default="")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    folder = args.folder or tempfile.mkdtemp(prefix="uji_geonode_")
    os.makedirs(folder, exist_ok=True)
    print("Hasil: %s" % folder)

    http = HttpClient(timeout=args.timeout, jeda_detik=0.3)
    cache = Cache(penyimpan=PenyimpanMemori())
    for portal_id in args.portal:
        uji_satu_portal(portal_id, http, cache, folder)

    QgsProject.instance().removeAllMapLayers()
    print("\n=== RINGKASAN ===")
    for nama, status, pesan in HASIL:
        print("%-34s %-5s %s" % (nama, status, pesan))
    print("\n%d langkah, %d gagal" % (len(HASIL), GAGAL))
    return 1 if GAGAL else 0


KODE = 1
try:
    KODE = main()
finally:
    app.exitQgis()
    sys.stdout.flush()
    os._exit(KODE)
