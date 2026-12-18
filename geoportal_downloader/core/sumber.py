"""Pilihan sumber data: nasional atau geoportal daerah.

Panel menawarkan dua sumber yang tidak saling menimpa:

- ``nasional`` — portal tingkat nasional (BIG RBI, BIG DEMNAS, Atlas ATR/BPN).
- ``daerah`` — geoportal milik kabupaten/kota/provinsi yang dipilih.

Portal daerah bisa berasal dari dua tempat: entri terdaftar di
``portals.json``/berkas pengguna, atau **simpul JIGN** pada ``wilayah.json``
yang belum pernah didaftarkan tangan. Simpul dipakai sebagai portal cadangan
wilayahnya sendiri — bukan diganti sumber nasional — supaya memilih Kota
Magelang menelusuri katalog Magelang, bukan katalog BIG.
"""

from .registry import normalisasi_kode

NASIONAL = "nasional"
DAERAH = "daerah"


def portal_nasional(registry):
    """Portal tingkat nasional, urut seperti di ``portals.json``."""
    return [p for p in registry.semua() if p.get("tingkat") == "nasional"]


def _tingkat_simpul(entri):
    return "kota" if str(entri.get("nama") or "").lower().startswith("kota ") else "kabupaten"


def portal_dari_simpul(entri, provinsi="", tingkat=None, deteksi=None):
    """Bangun entri portal dari simpul JIGN wilayah, atau ``None``.

    Tipe layanan **tidak ditebak** dari status CSW simpul: status ``OK`` hanya
    berarti layanan menjawab, bukan bahwa portalnya GeoNode. Portal simpul
    lahir tanpa ``tipe``; panel mengenalinya dengan ``core.detect`` saat portal
    itu pertama kali dipilih, lalu menyimpan hasilnya ke cache lewat
    ``terapkan_deteksi``. ``url_csw`` tetap dibawa sebagai petunjuk data, bukan
    keputusan.
    """
    entri = entri or {}
    url = str(entri.get("url_simpul") or "").strip()
    kode = normalisasi_kode(entri.get("kode"))
    if not url or not kode:
        return None
    status_csw = str(entri.get("status_simpul") or "").strip().upper()
    portal = {
        "id": "simpul-%s" % kode,
        "nama": "Geoportal %s (simpul JIGN)" % (entri.get("nama") or kode),
        "tingkat": tingkat or _tingkat_simpul(entri),
        "provinsi": str(provinsi or ""),
        "wilayah": str(entri.get("nama") or ""),
        "kode_wilayah": kode,
        "url": url,
        "url_csw": str(entri.get("url_csw") or "").strip(),
        "tipe": "",
        "status": "belum_diperiksa",
        "catatan": "Simpul JIGN, status CSW %s" % (status_csw or "tidak diketahui"),
        "sumber": "simpul",
    }
    return terapkan_deteksi(portal, deteksi)


def terapkan_deteksi(portal, tersimpan):
    """Tempel hasil deteksi tersimpan ke portal simpul.

    ``tersimpan`` adalah dict hasil ``deteksi()``/``periksa_portal()`` yang
    sudah di-cache (``{tipe, status, versi, pesan, waktu}``). Tanpa hasil,
    portal dibiarkan apa adanya: tipe kosong lebih jujur daripada tebakan.
    """
    if not portal or not tersimpan:
        return portal
    portal = dict(portal)
    tipe = str(tersimpan.get("tipe") or "").strip()
    if tipe:
        portal["tipe"] = tipe
        portal["tipe_efektif"] = tipe
    if tersimpan.get("status"):
        portal["status"] = str(tersimpan["status"])
    portal["status_diperiksa"] = str(tersimpan.get("waktu") or "")
    portal["versi_terdeteksi"] = str(tersimpan.get("versi") or "")
    portal["pesan_status"] = str(tersimpan.get("pesan") or "")
    return portal


def portal_wilayah(entri, provinsi="", tingkat=None, deteksi=None):
    """Portal yang bisa dipakai satu entri wilayah.

    Entri terdaftar menang; kalau kosong, simpul JIGN wilayah itu dipakai.
    Kembalikan list kosong kalau keduanya tidak ada — pemanggil wajib
    mengatakannya, bukan diam-diam beralih ke sumber nasional.
    """
    entri = entri or {}
    terdaftar = list(entri.get("portal") or [])
    if terdaftar:
        return terdaftar
    simpul = portal_dari_simpul(entri, provinsi, tingkat=tingkat, deteksi=deteksi)
    return [simpul] if simpul else []
