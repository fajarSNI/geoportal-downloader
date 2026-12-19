"""Smoke test fase 6: kunci GPKG per berkas (dan nanti antrean QgsTask).

    QT_QPA_PLATFORM=offscreen \
      "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_fase6.py
"""

import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from qgis.core import QgsApplication  # noqa: E402
from qgis.PyQt.QtCore import QEventLoop, QTimer  # noqa: E402

from geoportal_downloader.core import aoi as modul_aoi  # noqa: E402
from geoportal_downloader.core import geopackage  # noqa: E402
from geoportal_downloader.core.downloader import AntreanUnduh  # noqa: E402
from geoportal_downloader.core.errors import (  # noqa: E402
    BatasTerlampaui,
    DataTidakValid,
    KesalahanHttp,
    WaktuHabis,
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


def _geojson_contoh(nama):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"nama": nama},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[
                        [100.35, -0.92],
                        [100.37, -0.92],
                        [100.37, -0.90],
                        [100.35, -0.90],
                        [100.35, -0.92],
                    ]],
                },
            }
        ],
    }


def uji_gpkg_konkuren():
    kunci_a = geopackage.kunci_berkas("contoh.gpkg")
    kunci_b = geopackage.kunci_berkas(os.path.abspath("contoh.gpkg"))
    cek("kunci_berkas mengembalikan objek Lock sama untuk jalur setara", kunci_a is kunci_b)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        gpkg = os.path.join(temp, "sesi_bersama.gpkg")
        galat = []

        def tulis(nama_layer):
            try:
                geopackage.tulis_vektor(
                    _geojson_contoh(nama_layer),
                    gpkg,
                    nama_layer,
                    crs="EPSG:4326",
                    meta={
                        "sumber_judul": nama_layer,
                        "sumber_pemilik": "Pemda",
                        "portal_id": "uji",
                        "sumber_url": "https://contoh.test",
                        "atribusi_teks": "Pemda",
                        "lisensi": "Tidak dinyatakan",
                        "waktu_unduh": "2026-12-04T18:00:00",
                        "aoi_wkt": "POLYGON((100.35 -0.92, 100.37 -0.92, 100.37 -0.90, 100.35 -0.90, 100.35 -0.92))",
                    },
                )
            except Exception as exc:
                galat.append((nama_layer, repr(exc)))

        t1 = threading.Thread(target=tulis, args=("layer_satu",))
        t2 = threading.Thread(target=tulis, args=("layer_dua",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        cek("penulisan GPKG konkuren tanpa error SQLite lock", not galat, str(galat))

        from osgeo import ogr

        ds = ogr.Open(gpkg)
        nama_layer = (
            sorted(ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount()))
            if ds is not None
            else []
        )
        meta = ds.GetLayerByName("_meta_unduhan") if ds is not None else None
        jumlah_meta = meta.GetFeatureCount() if meta is not None else 0
        ds = None
        cek(
            "kedua layer dan tabel meta tersimpan utuh",
            nama_layer == ["_meta_unduhan", "layer_dua", "layer_satu"] and jumlah_meta == 2,
            "%s meta=%s" % (nama_layer, jumlah_meta),
        )


def _tunggu_hingga(syarat, batas_detik=10.0):
    tenggat = time.monotonic() + batas_detik
    while not syarat() and time.monotonic() < tenggat:
        QgsApplication.processEvents(QEventLoop.AllEvents, 50)
        time.sleep(0.02)
    return syarat()


class AdapterTiruan:
    def __init__(self, fungsi):
        self.portal = {"id": "uji-antre", "nama": "Portal Uji"}
        self.portal_id = "uji-antre"
        self._fungsi = fungsi

    def unduh(self, item, aoi, tujuan, progres=None):
        return self._fungsi(item, aoi, tujuan, progres)


def uji_antrean_unduh():
    aoi_kecil = modul_aoi.dari_teks(
        "POLYGON((100.35 -0.92, 100.37 -0.92, 100.37 -0.90, 100.35 -0.90, 100.35 -0.92))",
        sumber="kecil",
    )
    aoi_besar = modul_aoi.dari_teks(
        "POLYGON((100.0 -1.0, 101.0 -1.0, 101.0 0.0, 100.0 0.0, 100.0 -1.0))",
        sumber="besar",
    )

    antrean = AntreanUnduh(
        pengaturan={"permintaan_paralel": 2, "jeda_ms": 150, "aoi_maks_derajat_persegi": 0.25}
    )
    try:
        # 1. Batas AOI ditolak sebelum masuk antrean
        try:
            antrean.tambah(
                AdapterTiruan(lambda *a: "x"),
                {"id": "1", "judul": "Besar"},
                aoi_besar,
                "x.gpkg",
            )
        except BatasTerlampaui:
            cek("AntreanUnduh menolak AOI melebihi batas", True)
        else:
            cek("AntreanUnduh menolak AOI melebihi batas", False, "tidak melempar")

        # 2. Maksimal 2 paralel + jeda antar mulai
        kunci = threading.Lock()
        aktif = [0]
        puncak = [0]
        waktu_mulai = []

        def kerja_lambat(item, aoi, tujuan, progres):
            with kunci:
                aktif[0] += 1
                puncak[0] = max(puncak[0], aktif[0])
                waktu_mulai.append(time.monotonic())
            if progres:
                progres(0.5, "setengah")
            time.sleep(0.25)
            with kunci:
                aktif[0] -= 1
            if progres:
                progres(1.0, "rampung")
            return tujuan

        adp_lambat = AdapterTiruan(kerja_lambat)
        ids = [
            antrean.tambah(adp_lambat, {"id": str(i), "judul": "L%d" % i}, aoi_kecil, "out%d.gpkg" % i)
            for i in range(4)
        ]
        selesai = _tunggu_hingga(
            lambda: all(
                d["status"] == "selesai"
                for d in antrean.daftar()
                if d["id"] in ids
            ),
            batas_detik=10.0,
        )
        cek("AntreanUnduh menyelesaikan 4 tugas", selesai)
        cek("AntreanUnduh membatasi maks 2 tugas paralel", 1 <= puncak[0] <= 2, "puncak=%d" % puncak[0])
        if len(waktu_mulai) >= 2:
            waktu_mulai.sort()
            jeda_awal = waktu_mulai[1] - waktu_mulai[0]
            cek("AntreanUnduh memberi jeda antar mulai", jeda_awal >= 0.12, "jeda=%.3fs" % jeda_awal)
        else:
            cek("AntreanUnduh memberi jeda antar mulai", False, "kurang data")

        # 3. Retry selektif: WaktuHabis diulang 1x -> sukses; DataTidakValid & 403 gagal langsung
        hitung = {"timeout": 0, "valid": 0, "auth": 0}

        def kerja_retry(item, aoi, tujuan, progres):
            jenis = item["id"]
            hitung[jenis] += 1
            if jenis == "timeout":
                if hitung[jenis] == 1:
                    raise WaktuHabis("lambat")
                return tujuan
            if jenis == "valid":
                raise DataTidakValid("kosong")
            raise KesalahanHttp(403, "perlu login")

        adp_retry = AdapterTiruan(kerja_retry)
        id_to = antrean.tambah(adp_retry, {"id": "timeout", "judul": "Timeout"}, aoi_kecil, "to.gpkg")
        id_dv = antrean.tambah(adp_retry, {"id": "valid", "judul": "Invalid"}, aoi_kecil, "dv.gpkg")
        id_403 = antrean.tambah(adp_retry, {"id": "auth", "judul": "Login"}, aoi_kecil, "auth.gpkg")

        siap = _tunggu_hingga(
            lambda: all(
                d["status"] in ("selesai", "gagal")
                for d in antrean.daftar()
                if d["id"] in (id_to, id_dv, id_403)
            ),
            batas_detik=10.0,
        )
        peta = {d["id"]: d for d in antrean.daftar()}
        cek("retry selektif selesai", siap)
        cek("WaktuHabis diulang 1x lalu selesai", peta[id_to]["status"] == "selesai" and hitung["timeout"] == 2, "%s hitung=%s" % (peta[id_to], hitung["timeout"]))
        cek("DataTidakValid gagal tanpa ulang", peta[id_dv]["status"] == "gagal" and hitung["valid"] == 1)
        cek("HTTP 403 gagal tanpa ulang", peta[id_403]["status"] == "gagal" and hitung["auth"] == 1)

        # 4. Pembatalan tugas di antrean & tugas berjalan (race batal/ulangi)
        def kerja_lama(item, aoi, tujuan, progres):
            for langkah in range(20):
                if progres:
                    progres(langkah / 20.0, "langkah %d" % langkah)
                time.sleep(0.05)
            return tujuan

        adp_lama = AdapterTiruan(kerja_lama)
        b1 = antrean.tambah(adp_lama, {"id": "b1", "judul": "B1"}, aoi_kecil, "b1.gpkg")
        b2 = antrean.tambah(adp_lama, {"id": "b2", "judul": "B2"}, aoi_kecil, "b2.gpkg")
        b3 = antrean.tambah(adp_lama, {"id": "b3", "judul": "B3"}, aoi_kecil, "b3.gpkg")
        dibatalkan = antrean.batal(b3)
        cek("batal() pada tugas antre mengembalikan True", dibatalkan)

        # Batalkan b1 yang sedang berjalan -> harus masuk 'membatalkan' & tolak ulangi()
        _tunggu_hingga(lambda: (antrean.per_id(b1) or {}).get("status") == "berjalan", batas_detik=3.0)
        batal_jalan = antrean.batal(b1)
        cek("batal() pada tugas berjalan mengembalikan True", batal_jalan)
        st_b1 = (antrean.per_id(b1) or {}).get("status")
        cek("status menjadi 'membatalkan' atau 'batal' sebelum selesai", st_b1 in ("membatalkan", "batal"), str(st_b1))
        if st_b1 == "membatalkan":
            cek("ulangi() ditolak saat tugas masih membatalkan", antrean.ulangi(b1) is False)

        _tunggu_hingga(
            lambda: all(
                d["status"] in ("selesai", "gagal", "batal")
                for d in antrean.daftar()
                if d["id"] in (b1, b2, b3)
            ),
            batas_detik=10.0,
        )
        peta2 = {d["id"]: d for d in antrean.daftar()}
        cek("tugas antre dibatalkan berstatus 'batal'", peta2[b3]["status"] == "batal", str(peta2[b3]))
        cek("tugas berjalan dibatalkan berstatus 'batal'", peta2[b1]["status"] == "batal", str(peta2[b1]))
    finally:
        antrean.matikan()


def main():
    app = QgsApplication([], False)
    app.initQgis()
    try:
        uji_gpkg_konkuren()
        uji_antrean_unduh()
    finally:
        app.exitQgis()

    print("\n%d lulus, %d gagal" % (len(LULUS), len(GAGAL)))
    return 0 if not GAGAL else 1


if __name__ == "__main__":
    KODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(KODE)
