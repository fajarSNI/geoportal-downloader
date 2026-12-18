"""Rekam daftar simpul JIGN Ina-GeoID menjadi ``config/simpul.json``.

Skrip dev-time, bukan bagian runtime plugin: plugin hanya membaca berkas hasil.

    python3 tools/snapshot_simpul.py
    python3 tools/snapshot_simpul.py --dari ekspor.json
    python3 tools/snapshot_simpul.py --keluaran geoportal_downloader/config/simpul.json

Sumber bawaan adalah API publik Ina-GeoID (tanpa login):

    https://tanahair.indonesia.go.id/peta/apis/simpul-jaringan/all/sj
"""

import argparse
import json
import os
import re
import sys
import urllib.request
from datetime import date

SUMBER = "https://tanahair.indonesia.go.id/peta/apis/simpul-jaringan/all/sj"
LABEL_KATEGORI = {
    "provinsi": "provinsi",
    "kabupaten": "kabupaten",
    "kota": "kota",
}
NASIONAL = (
    "kementerian",
    "kementerian / lpnk",
    "kementerian koordinator",
    "lpnk",
    "lns",
    "lembaga pemerintah",
    "alat negara",
)


def normalisasi_kode(kode):
    return re.sub(r"\D", "", str(kode or ""))


def bersihkan_url(url):
    return str(url or "").strip().rstrip("/")


def ambil_sumber(url=SUMBER):
    with urllib.request.urlopen(url, timeout=60) as jawab:
        return json.loads(jawab.read().decode("utf-8"))


def normalkan(data):
    """Ubah keluaran API/ekspor menjadi entri simpul yang siap dipakai plugin."""
    if isinstance(data, dict):
        for kunci in ("data", "simpul", "results", "items"):
            nilai = data.get(kunci)
            if isinstance(nilai, list):
                data = nilai
                break
    if not isinstance(data, list):
        raise SystemExit("Berkas sumber bukan daftar simpul.")

    simpul = []
    nasional = []
    dilewati = []
    terpakai = set()

    for asal in data:
        if not isinstance(asal, dict):
            dilewati.append("entri bukan objek")
            continue
        nama = str(asal.get("nama") or asal.get("name") or "").strip()
        url_portal = bersihkan_url(asal.get("url_portal") or asal.get("url"))
        if not nama or not url_portal:
            dilewati.append("tanpa nama/url: %s" % (nama or "-"))
            continue

        kategori = str(
            asal.get("kategori_nama") or asal.get("kategori") or asal.get("tingkat") or ""
        ).strip().lower()
        kode = normalisasi_kode(asal.get("kode") or asal.get("kode_wilayah"))
        status = str(asal.get("status_koneksi") or "").strip().upper()
        csw = bersihkan_url(asal.get("url_csw"))

        if kategori in NASIONAL:
            nasional.append(
                {
                    "nama": nama,
                    "kategori": kategori,
                    "url": url_portal,
                    "url_csw": csw,
                    "status": status,
                }
            )
            continue

        if kategori not in LABEL_KATEGORI:
            dilewati.append("kategori tak dikenal '%s': %s" % (kategori or "-", nama))
            continue
        panjang = 2 if kategori == "provinsi" else 4
        if len(kode) != panjang:
            dilewati.append("kode tidak %d digit (%s): %s" % (panjang, kode or "-", nama))
            continue
        kunci = (kategori, kode)
        if kunci in terpakai:
            dilewati.append("kode ganda %s: %s" % (kode, nama))
            continue
        terpakai.add(kunci)

        simpul.append(
            {
                "kode": kode,
                "wilayah": nama,
                "kategori": kategori,
                "nama": nama,
                "url": url_portal,
                "url_csw": csw,
                "status": status or "TIDAK DIKETAHUI",
            }
        )

    simpul.sort(key=lambda x: (x["kategori"] != "provinsi", x["kode"]))
    nasional.sort(key=lambda x: x["nama"])
    return simpul, nasional, dilewati


def main(argv=None):
    akar = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bawaan = os.path.join(akar, "geoportal_downloader", "config", "simpul.json")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dari", help="berkas JSON/ekspor; kosong = ambil dari API Ina-GeoID")
    parser.add_argument("--keluaran", default=bawaan, help="lokasi simpul.json")
    args = parser.parse_args(argv)

    if args.dari:
        with open(args.dari, encoding="utf-8") as berkas:
            data = json.load(berkas)
        sumber = os.path.abspath(args.dari)
    else:
        data = ambil_sumber()
        sumber = SUMBER

    simpul, nasional, dilewati = normalkan(data)
    jumlah = {
        "provinsi": sum(1 for x in simpul if x["kategori"] == "provinsi"),
        "kabupaten": sum(1 for x in simpul if x["kategori"] == "kabupaten"),
        "kota": sum(1 for x in simpul if x["kategori"] == "kota"),
    }
    isi = {
        "versi": 1,
        "sumber": "Ina-GeoID — Info Simpul Jaringan",
        "sumber_url": sumber,
        "diperbarui": date.today().isoformat(),
        "jumlah": dict(jumlah, nasional=len(nasional), total=len(simpul)),
        "simpul": simpul,
        "nasional": nasional,
    }

    folder = os.path.dirname(os.path.abspath(args.keluaran))
    os.makedirs(folder, exist_ok=True)
    with open(args.keluaran, "w", encoding="utf-8") as berkas:
        json.dump(isi, berkas, ensure_ascii=False, indent=2)
        berkas.write("\n")

    print(
        "simpul.json: %d provinsi, %d kabupaten, %d kota, %d nasional (total %d)"
        % (
            jumlah["provinsi"],
            jumlah["kabupaten"],
            jumlah["kota"],
            len(nasional),
            len(simpul),
        )
    )
    if dilewati:
        print("dilewati %d entri:" % len(dilewati))
        for baris in dilewati[:10]:
            print("  -", baris)
    print("ditulis ke", os.path.abspath(args.keluaran))
    return 0


if __name__ == "__main__":
    sys.exit(main())
