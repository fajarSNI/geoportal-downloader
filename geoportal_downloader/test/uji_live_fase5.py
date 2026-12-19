"""Uji adapter Fase 5 sungguhan (jaringan nyata): ArcGIS REST + OGC generik.

Menguji terhadap portal nyata di ``config/portals.json``:
- ``kab-bogor`` (ArcGIS Enterprise ``/server/rest/services``) -> ``cek()``, ``cari()``, ``muat()`` (cuplikan), ``unduh()`` ke GPKG
- ``kab-banjar`` (Geoservis WMS-only) -> ``cek()``, ``cari()``, verifikasi ``bisa_unduh=False``, ``muat()`` WMS
- ``kab-batang`` (CSW ``pycsw``) -> ``cek()``, ``cari()``, ``muat()`` WMS

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/uji_live_fase5.py
"""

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


def langkah(nama, fungsi):
    global GAGAL
    mulai = time.monotonic()
    print("\n>> %s" % nama, flush=True)
    try:
        nilai = fungsi()
    except Exception as exc:
        GAGAL += 1
        print("   GAGAL %.1fs: %s: %s" % (time.monotonic() - mulai, type(exc).__name__, exc))
        for baris in traceback.format_exc().strip().splitlines()[-4:]:
            print("   | %s" % baris)
        HASIL.append((nama, "GAGAL", str(exc)))
        return None
    print("   OK %.1fs" % (time.monotonic() - mulai))
    HASIL.append((nama, "OK", ""))
    return nilai


def portal(portal_id):
    with open(os.path.join(AKAR, "config", "portals.json"), encoding="utf-8") as berkas:
        for entri in json.load(berkas).get("portal", []):
            if entri.get("id") == portal_id:
                return entri
    raise SystemExit("Portal %s tidak ditemukan" % portal_id)


def main():
    folder = tempfile.mkdtemp(prefix="uji_fase5_")
    print("Hasil: %s" % folder)
    http = HttpClient(timeout=30.0, jeda_detik=0.25)
    cache = Cache(penyimpan=PenyimpanMemori())

    # 1. ArcGIS REST: Kabupaten Bogor (RDTR Ciampea)
    print("\n=== kab-bogor (arcgis_rest) ===")
    adp_arc = modul_adapter.adapter_untuk("arcgis_rest", portal("kab-bogor"), http=http, cache=cache)
    langkah("kab-bogor cek()", adp_arc.cek)
    kat_arc = langkah("kab-bogor cari(tema='RDTR', kata='Pola Ruang')", lambda: adp_arc.cari(kata="Pola Ruang", tema="RDTR")) or []
    print("   jumlah item:", len(kat_arc))
    if kat_arc:
        ciampea = next((x for x in kat_arc if "ciampea" in x["id"].lower()), kat_arc[0])
        print("   dipilih:", ciampea["judul"], ciampea["id"], "bisa_unduh=", ciampea["bisa_unduh"])
        aoi_bogor = modul_aoi.dari_teks(
            "POLYGON((106.68 -6.58, 106.72 -6.58, 106.72 -6.54, 106.68 -6.54, 106.68 -6.58))",
            sumber="uji bogor",
        )
        gpkg = os.path.join(folder, "bogor.gpkg")
        langkah("kab-bogor unduh()", lambda: adp_arc.unduh(ciampea, aoi_bogor, gpkg))

        def muat_arc():
            lid = adp_arc.muat(ciampea)
            if lid is None:
                bahan = adp_arc.siapkan_muat(ciampea)
                lid = adp_arc.pasang_muat(ciampea, bahan)
            return lid

        langkah("kab-bogor muat()", muat_arc)

    # 2. OGC Generic WMS-only: Kabupaten Banjar
    print("\n=== kab-banjar (ogc_generic WMS) ===")
    adp_banjar = modul_adapter.adapter_untuk("ogc_generic", portal("kab-banjar"), http=http, cache=cache)
    cek_b = langkah("kab-banjar cek()", adp_banjar.cek)
    print("   cek:", cek_b)
    kat_b = langkah("kab-banjar cari(kata='desa')", lambda: adp_banjar.cari(kata="desa")) or []
    print("   jumlah:", len(kat_b), "bisa_unduh semua False:", all(not x["bisa_unduh"] for x in kat_b))
    if kat_b:
        def muat_banjar():
            lid = adp_banjar.muat(kat_b[0])
            if lid is None:
                bahan = adp_banjar.siapkan_muat(kat_b[0])
                lid = adp_banjar.pasang_muat(kat_b[0], bahan)
            return lid

        langkah("kab-banjar muat() WMS", muat_banjar)

    # 3. OGC Generic CSW: Kabupaten Batang
    print("\n=== kab-batang (ogc_generic CSW) ===")
    adp_batang = modul_adapter.adapter_untuk("ogc_generic", portal("kab-batang"), http=http, cache=cache)
    cek_bt = langkah("kab-batang cek()", adp_batang.cek)
    print("   cek:", cek_bt)
    kat_bt = langkah("kab-batang cari()", adp_batang.cari) or []
    print("   jumlah:", len(kat_bt))
    if kat_bt:
        def muat_batang():
            lid = adp_batang.muat(kat_bt[0])
            if lid is None:
                bahan = adp_batang.siapkan_muat(kat_bt[0])
                lid = adp_batang.pasang_muat(kat_bt[0], bahan)
            return lid

        langkah("kab-batang muat() WMS", muat_batang)

    QgsProject.instance().removeAllMapLayers()
    print("\n=== RINGKASAN ===")
    for nama, status, pesan in HASIL:
        print("%-42s %-5s %s" % (nama, status, pesan))
    print("\n%d langkah, %d gagal" % (len(HASIL), GAGAL))
    return 1 if GAGAL else 0


KODE = 1
try:
    KODE = main()
finally:
    app.exitQgis()
    sys.stdout.flush()
    os._exit(KODE)
