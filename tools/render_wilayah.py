"""Turunkan ``config/wilayah.json`` dari ``simpul.json`` + ``portals.json``.

Skrip dev-time. Aturan isi:

- provinsi: semua provinsi yang punya simpul JIGN atau portal terdaftar;
- kabupaten/kota: yang punya simpul JIGN (``simpul: true``) atau portal publik
  terdaftar di luar simpul (``simpul: false``);
- wilayah tanpa keduanya tidak masuk daftar.

    python3 tools/render_wilayah.py
"""

import argparse
import json
import os
import re
import sys

LABEL = {"provinsi": "Provinsi", "kabupaten": "Kabupaten", "kota": "Kota"}

NAMA_PROVINSI_BPS = {
    "11": "Aceh",
    "12": "Sumatera Utara",
    "13": "Sumatera Barat",
    "14": "Riau",
    "15": "Jambi",
    "16": "Sumatera Selatan",
    "17": "Bengkulu",
    "18": "Lampung",
    "19": "Kepulauan Bangka Belitung",
    "21": "Kepulauan Riau",
    "31": "Daerah Khusus Ibukota Jakarta",
    "32": "Jawa Barat",
    "33": "Jawa Tengah",
    "34": "Daerah Istimewa Yogyakarta",
    "35": "Jawa Timur",
    "36": "Banten",
    "51": "Bali",
    "52": "Nusa Tenggara Barat",
    "53": "Nusa Tenggara Timur",
    "61": "Kalimantan Barat",
    "62": "Kalimantan Tengah",
    "63": "Kalimantan Selatan",
    "64": "Kalimantan Timur",
    "65": "Kalimantan Utara",
    "71": "Sulawesi Utara",
    "72": "Sulawesi Tengah",
    "73": "Sulawesi Selatan",
    "74": "Sulawesi Tenggara",
    "75": "Gorontalo",
    "76": "Sulawesi Barat",
    "81": "Maluku",
    "82": "Maluku Utara",
    "91": "Papua",
    "92": "Papua Barat",
    "93": "Papua Selatan",
    "94": "Papua Tengah",
    "95": "Papua Pegunungan",
    "96": "Papua Barat Daya",
}


def _nama_provinsi_cadangan(kode):
    return NAMA_PROVINSI_BPS.get(kode, "Provinsi %s" % kode)


def normalisasi_kode(kode):
    return re.sub(r"\D", "", str(kode or ""))


def nama_tanpa_label(nama):
    return re.sub(r"^(provinsi|kabupaten|kota)\s+", "", str(nama or "").strip(), flags=re.I)


def kunci_url(url):
    return str(url or "").strip().lower().rstrip("/").replace("http://", "https://")


def baca(jalur):
    with open(jalur, encoding="utf-8") as berkas:
        return json.load(berkas)


def susun(simpul_data, portals):
    provinsi = {}
    kabupaten = {}

    def pastikan_provinsi(kode, nama):
        if kode not in provinsi:
            provinsi[kode] = {
                "nama": nama_tanpa_label(nama),
                "kode": kode,
                "simpul": False,
                "kabupaten": [],
            }
        return provinsi[kode]

    for entri in simpul_data.get("simpul", []):
        kode = normalisasi_kode(entri.get("kode"))
        kategori = str(entri.get("kategori") or "").strip().lower()
        wilayah = str(entri.get("wilayah") or entri.get("nama") or "").strip()
        if kategori == "provinsi":
            prov = pastikan_provinsi(kode, wilayah)
            prov["simpul"] = True
            prov["status_simpul"] = entri.get("status") or ""
            continue
        if not kode:
            continue
        induk = pastikan_provinsi(kode[:2], _nama_provinsi_cadangan(kode[:2]))
        if kode in kabupaten:
            entri_kab = kabupaten[kode]
            entri_kab["simpul"] = True
            entri_kab["sumber"] = "jign+portal" if entri_kab.get("_portal") else "jign"
            entri_kab["nama_simpul"] = entri.get("nama") or wilayah
            entri_kab["url_simpul"] = entri.get("url") or ""
            entri_kab["url_csw"] = entri.get("url_csw") or ""
            entri_kab["status_simpul"] = entri.get("status") or ""
            continue
        kabupaten[kode] = {
            "nama": wilayah,
            "kode": kode,
            "simpul": True,
            "sumber": "jign",
            "nama_simpul": entri.get("nama") or wilayah,
            "url_simpul": entri.get("url") or "",
            "url_csw": entri.get("url_csw") or "",
            "status_simpul": entri.get("status") or "",
            "_prov": kode[:2],
        }
        induk["kabupaten"].append(kabupaten[kode])

    # Portal publik terdaftar di luar simpul JIGN tetap masuk daftar.
    for portal in portals:
        kode = normalisasi_kode(portal.get("kode_wilayah"))
        tingkat = str(portal.get("tingkat") or "").strip().lower()
        if tingkat == "nasional" or not kode:
            continue
        if tingkat == "provinsi" or len(kode) == 2:
            nama = portal.get("provinsi") or portal.get("wilayah") or portal.get("nama")
            prov = pastikan_provinsi(kode, nama or _nama_provinsi_cadangan(kode))
            prov.setdefault("portal", []).append(portal.get("id"))
            continue
        if len(kode) != 4:
            continue
        prov_kode = kode[:2]
        if kode in kabupaten:
            entri_kab = kabupaten[kode]
            entri_kab["_portal"] = True
            if entri_kab.get("sumber") == "jign":
                entri_kab["sumber"] = "jign+portal"
            continue
        pastikan_provinsi(prov_kode, _nama_provinsi_cadangan(prov_kode))
        entri_kab = {
            "nama": portal.get("wilayah") or nama_tanpa_label(portal.get("nama")) or kode,
            "kode": kode,
            "simpul": False,
            "sumber": "portal",
            "_prov": prov_kode,
            "_portal": True,
        }
        kabupaten[kode] = entri_kab
        provinsi[prov_kode]["kabupaten"].append(entri_kab)

    hasil = []
    for kode in sorted(provinsi):
        prov = provinsi[kode]
        for entri in prov["kabupaten"]:
            entri.pop("_prov", None)
            entri.pop("_portal", None)
        prov["kabupaten"].sort(key=lambda x: x.get("kode", ""))
        hasil.append(prov)

    return {
        "versi": 2,
        "catatan": (
            "Daftar wilayah yang tampil di dropdown: punya simpul JIGN (sumber "
            "'jign') atau portal publik terdaftar (sumber 'portal'). ``url_csw`` "
            "hanya petunjuk; tipe layanan portal simpul dideteksi saat dipilih, "
            "tidak ditebak dari status CSW. Diturunkan oleh tools/render_wilayah.py "
            "dari config/simpul.json + config/portals.json; jangan disunting tangan."
        ),
        "sumber": {
            "simpul": "config/simpul.json",
            "portal": "config/portals.json",
            "snapshot": simpul_data.get("diperbarui") or "",
        },
        "provinsi": hasil,
    }


def main(argv=None):
    akar = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config = os.path.join(akar, "geoportal_downloader", "config")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simpul", default=os.path.join(config, "simpul.json"))
    parser.add_argument("--portal", default=os.path.join(config, "portals.json"))
    parser.add_argument("--keluaran", default=os.path.join(config, "wilayah.json"))
    args = parser.parse_args(argv)

    simpul_data = baca(args.simpul)
    portals = baca(args.portal)
    portals = portals.get("portal", []) if isinstance(portals, dict) else portals

    isi = susun(simpul_data, portals)
    with open(args.keluaran, "w", encoding="utf-8") as berkas:
        json.dump(isi, berkas, ensure_ascii=False, indent=2)
        berkas.write("\n")

    jumlah_kab = sum(len(p["kabupaten"]) for p in isi["provinsi"])
    jign = sum(1 for p in isi["provinsi"] for k in p["kabupaten"] if k.get("simpul"))
    print(
        "wilayah.json: %d provinsi, %d kabupaten/kota (%d simpul JIGN, %d portal saja)"
        % (len(isi["provinsi"]), jumlah_kab, jign, jumlah_kab - jign)
    )
    print("ditulis ke", os.path.abspath(args.keluaran))
    return 0


if __name__ == "__main__":
    sys.exit(main())
