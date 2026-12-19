"""Smoke test daftar wilayah simpul JIGN — tanpa jaringan, tanpa QGIS.

    python3 test/smoke_simpul.py
"""

import json
import os
import sys
import tempfile

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from geoportal_downloader.core.registry import Registry, normalisasi_kode  # noqa: E402

LULUS = []
GAGAL = []
CONFIG = os.path.join(AKAR, "config")


def cek(nama, syarat, keterangan=""):
    if syarat:
        LULUS.append(nama)
        print("  ok    %s" % nama)
    else:
        GAGAL.append(nama)
        print("  GAGAL %s %s" % (nama, keterangan))


def baca(nama):
    with open(os.path.join(CONFIG, nama), encoding="utf-8") as berkas:
        return json.load(berkas)


def uji_simpul(simpul):
    cek("simpul.json punya versi & sumber", simpul.get("versi") == 1 and simpul.get("sumber"))
    daftar = simpul.get("simpul") or []
    jumlah = simpul.get("jumlah") or {}
    cek(
        "jumlah simpul konsisten dengan isi",
        jumlah.get("total") == len(daftar)
        and jumlah.get("provinsi") == sum(1 for x in daftar if x["kategori"] == "provinsi")
        and jumlah.get("kabupaten") == sum(1 for x in daftar if x["kategori"] == "kabupaten")
        and jumlah.get("kota") == sum(1 for x in daftar if x["kategori"] == "kota"),
        str(jumlah),
    )
    cek("snapshot bertanggal", bool(simpul.get("diperbarui")))
    kode_salah = [
        x
        for x in daftar
        if len(normalisasi_kode(x.get("kode")))
        != (2 if x.get("kategori") == "provinsi" else 4)
    ]
    cek("semua kode simpul 2/4 digit", not kode_salah, str(kode_salah[:3]))
    kunci = [(x.get("kategori"), normalisasi_kode(x.get("kode"))) for x in daftar]
    cek("tidak ada simpul ganda", len(kunci) == len(set(kunci)))
    url_salah = [x for x in daftar if not str(x.get("url") or "").startswith("http")]
    cek("semua simpul punya URL http(s)", not url_salah, str(url_salah[:3]))


def uji_wilayah(wilayah):
    provinsi = wilayah.get("provinsi") or []
    cek("wilayah.json versi 2", wilayah.get("versi") == 2)
    cek("38 provinsi tampil", len(provinsi) == 38, str(len(provinsi)))
    kode_kab = [k["kode"] for p in provinsi for k in p.get("kabupaten") or []]
    cek("kode kabupaten unik", len(kode_kab) == len(set(kode_kab)))
    cek("daftar kabupaten jauh lebih lengkap dari sebelumnya", len(kode_kab) > 300, str(len(kode_kab)))
    tanpa_sumber = [
        k
        for p in provinsi
        for k in p.get("kabupaten") or []
        if not k.get("simpul") and not str(k.get("sumber") or "").startswith("portal")
    ]
    cek("tiap kabupaten punya sumber jelas", not tanpa_sumber, str(tanpa_sumber[:3]))
    simpul_tanpa_url = [
        k
        for p in provinsi
        for k in p.get("kabupaten") or []
        if k.get("simpul") and not str(k.get("url_simpul") or "").startswith("http")
    ]
    cek("entri simpul membawa URL simpul", not simpul_tanpa_url, str(simpul_tanpa_url[:3]))
    simpul_tanpa_csw = [
        k
        for p in provinsi
        for k in p.get("kabupaten") or []
        if k.get("simpul") and not str(k.get("url_csw") or "").startswith("http")
    ]
    cek("entri simpul membawa url_csw", not simpul_tanpa_csw, str(simpul_tanpa_csw[:3]))
    cek("snapshot tercatat", bool((wilayah.get("sumber") or {}).get("snapshot")))


def uji_registry():
    registry = Registry()
    daftar = registry.wilayah()
    total = sum(len(p["kabupaten"]) for p in daftar)
    cek("registry membangun dropdown dari wilayah.json", len(daftar) == 38 and total > 300, "%d/%d" % (len(daftar), total))

    ringkas = registry.ringkasan_simpul()
    cek(
        "ringkasan simpul menghitung entri bertanda simpul",
        ringkas["provinsi"] > 30 and ringkas["kabupaten"] == total,
        str(ringkas),
    )
    cek("ringkasan menyertakan tanggal snapshot", bool(ringkas["snapshot"]))

    temanggung = next(
        k for p in daftar for k in p["kabupaten"] if k["kode"] == "3323"
    )
    cek("wilayah simpul ditandai", temanggung["simpul"] is True)
    cek(
        "portal terdaftar menempel pada wilayah simpul",
        [p["id"] for p in temanggung["portal"]] == ["kab-temanggung"],
        str([p["id"] for p in temanggung["portal"]]),
    )
    cek(
        "wilayah simpul tanpa portal tetap tampil",
        any(not k["portal"] for p in daftar for k in p["kabupaten"]),
    )

    # Cadangan provinsi/nasional: kode provinsi (2 digit) kini dikenali.
    cadangan = registry.cadangan_wilayah("33")
    cek(
        "cadangan_wilayah menerima kode provinsi",
        any(x["tingkat"] == "nasional" for x in cadangan),
        str(cadangan),
    )


def uji_sumber():
    """Dua sumber: nasional dari registry, daerah dari portal terdaftar/simpul."""
    from geoportal_downloader.core import sumber

    registry = Registry()
    nasional = sumber.portal_nasional(registry)
    cek(
        "sumber nasional berisi layanan tingkat nasional",
        bool(nasional) and all(p["tingkat"] == "nasional" for p in nasional),
        str([p["id"] for p in nasional]),
    )

    daftar = registry.wilayah()
    magelang = next(k for p in daftar for k in p["kabupaten"] if k["kode"] == "3371")
    provinsi = next(
        p["nama"] for p in daftar if any(k["kode"] == "3371" for k in p["kabupaten"])
    )
    portal = sumber.portal_wilayah(magelang, provinsi)
    cek(
        "wilayah tanpa portal memakai simpulnya sendiri",
        [p["id"] for p in portal] == ["simpul-3371"],
        str([p["id"] for p in portal]),
    )
    cek(
        "portal simpul memakai URL simpul JIGN",
        bool(portal) and portal[0]["url"] == magelang["url_simpul"],
        str(portal[:1]),
    )
    cek(
        "tipe portal simpul tidak ditebak dari status CSW",
        bool(portal) and portal[0]["tipe"] == "",
        str(portal[:1]),
    )
    cek(
        "portal simpul membawa url_csw wilayah",
        bool(portal) and portal[0]["url_csw"] == magelang.get("url_csw"),
        str(portal[:1]),
    )
    if portal:
        terdeteksi = sumber.terapkan_deteksi(
            portal[0],
            {
                "tipe": "geonode",
                "status": "aktif",
                "versi": "2.0.2",
                "pesan": "Terdeteksi lewat api/v2/datasets?limit=1.",
                "waktu": "2026-12-07",
            },
        )
        cek(
            "hasil deteksi mengisi tipe portal simpul",
            terdeteksi["tipe_efektif"] == "geonode"
            and terdeteksi["status"] == "aktif"
            and terdeteksi["status_diperiksa"] == "2026-12-07",
            str(terdeteksi),
        )
    cek(
        "portal simpul tidak pernah jatuh ke sumber nasional",
        all(p.get("tingkat") != "nasional" for p in portal),
    )

    temanggung = next(k for p in daftar for k in p["kabupaten"] if k["kode"] == "3323")
    terdaftar = sumber.portal_wilayah(temanggung, "Jawa Tengah")
    cek(
        "portal terdaftar menang atas simpul",
        [p["id"] for p in terdaftar] == ["kab-temanggung"],
        str([p["id"] for p in terdaftar]),
    )


def uji_portal_pengguna():
    """Portal pengguna di luar snapshot tetap muncul (tidak hilang diam-diam)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        jalur = os.path.join(folder, "portals_pengguna.json")
        with open(jalur, "w", encoding="utf-8") as berkas:
            json.dump(
                {
                    "versi": 1,
                    "portal": [
                        {
                            "id": "kab-uji",
                            "nama": "Geoportal Kabupaten Uji",
                            "url": "https://contoh.go.id",
                            "tipe": "geonode",
                            "tingkat": "kabupaten",
                            "kode_wilayah": "9999",
                            "provinsi": "Provinsi Uji",
                        }
                    ],
                },
                berkas,
            )
        registry = Registry(jalur_pengguna=jalur)
        daftar = registry.wilayah()
        uji = [
            (p["nama"], k)
            for p in daftar
            for k in p["kabupaten"]
            if k["kode"] == "9999"
        ]
        cek("portal pengguna di luar snapshot tetap masuk dropdown", len(uji) == 1, str(uji))
        if uji:
            cek("wilayah portal pengguna bertanda non-JIGN", uji[0][1]["simpul"] is False)


def main():
    print("== config/simpul.json")
    uji_simpul(baca("simpul.json"))
    print("== config/wilayah.json")
    uji_wilayah(baca("wilayah.json"))
    print("== Registry")
    uji_registry()
    print("== sumber data")
    uji_sumber()
    print("== portal pengguna")
    uji_portal_pengguna()

    print("\n%d lulus, %d gagal" % (len(LULUS), len(GAGAL)))
    return 0 if not GAGAL else 1


if __name__ == "__main__":
    sys.exit(main())
