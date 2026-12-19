"""Harvest daftar simpul jaringan JIGN & remote services provinsi (Fase 6).

Hanya membaca API/katalog terstruktur (JSON / OGC XML); tidak pernah melakukan
scraping HTML. Setiap kandidat yang dipanen diberi ``status="belum_diperiksa"``
dan digabungkan lewat :meth:`Registry.gabung_harvest` tanpa menimpa kurasi.
"""

import ipaddress
import logging
import re
from urllib.parse import urlsplit, urlunsplit

from .adapter import daftar_tipe, lapor
from .errors import DataTidakValid, KesalahanPlugin
from .registry import normalisasi_kode

LOG = logging.getLogger(__name__)

TIMEOUT_HARVEST = 12.0


def _adalah_host_lokal(host):
    host = (host or "").strip().lower().split(":")[0]
    if not host or host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return "." not in host


def normalisasi_url(url):
    """Rapikan URL portal (http/https sah, host publik, lowercase netloc, tanpa trailing /)."""
    teks = str(url or "").strip()
    if not teks:
        return ""
    bagian = urlsplit(teks)
    if bagian.scheme.lower() not in ("http", "https") or not bagian.netloc:
        return ""
    if _adalah_host_lokal(bagian.hostname):
        return ""
    jalur = bagian.path.rstrip("/")
    return urlunsplit((bagian.scheme.lower(), bagian.netloc.lower(), jalur, "", ""))


def _indeks_wilayah(daftar_wilayah):
    """Bangun peta nama/kode wilayah BPS dari keluaran ``Registry.wilayah()``."""
    per_kode = {}
    per_nama = {}
    provinsi_per_kode = {}
    for prov in daftar_wilayah or []:
        if not isinstance(prov, dict):
            continue
        nama_prov = str(prov.get("nama") or "").strip()
        kode_prov = normalisasi_kode(prov.get("kode"))
        if kode_prov:
            provinsi_per_kode[kode_prov] = nama_prov
            if nama_prov:
                per_nama[_normalisasi_nama_wilayah(nama_prov)] = (kode_prov, nama_prov, "provinsi", nama_prov)
        for kab in prov.get("kabupaten") or []:
            if not isinstance(kab, dict):
                continue
            nama_kab = str(kab.get("nama") or "").strip()
            kode_kab = normalisasi_kode(kab.get("kode"))
            if not kode_kab:
                continue
            tingkat = "kota" if nama_kab.lower().startswith("kota ") else "kabupaten"
            info = (kode_kab, nama_kab, tingkat, nama_prov)
            per_kode[kode_kab] = info
            if nama_kab:
                per_nama[_normalisasi_nama_wilayah(nama_kab)] = info
                pendek = re.sub(r"^(kabupaten|kota|kab\.?)\s+", "", nama_kab.lower()).strip()
                if pendek:
                    per_nama.setdefault(pendek, info)
    return per_kode, per_nama, provinsi_per_kode


def _normalisasi_nama_wilayah(teks):
    bersih = re.sub(r"[^a-z0-9]+", " ", str(teks or "").lower()).strip()
    bersih = re.sub(r"^kab\.?\s+", "kabupaten ", bersih)
    return bersih


def _tebak_tipe(url, tipe_mentah=""):
    sah = set(daftar_tipe())
    mentah = str(tipe_mentah or "").strip().lower()
    if mentah in sah:
        return mentah
    kecil = url.lower()
    if "/rest/services" in kecil:
        return "arcgis_rest"
    if "/geoserver" in kecil or kecil.endswith(("/ows", "/wms", "/wfs", "/csw")):
        return "ogc_generic"
    if "ina-sdi.or.id" in kecil:
        return "geonode"
    return "ogc_generic"


def _cocokkan_wilayah(entri, indeks):
    per_kode, per_nama, provinsi_per_kode = indeks
    kode = normalisasi_kode(
        entri.get("kode_wilayah") or entri.get("kode_bps") or entri.get("kode")
    )
    if kode in per_kode:
        kode_resmi, wilayah, tingkat, prov = per_kode[kode]
        return kode_resmi, wilayah, tingkat, prov

    tingkat_asal = str(entri.get("tingkat") or "").strip().lower()
    if kode in provinsi_per_kode:
        nama_prov = provinsi_per_kode[kode]
        return kode, nama_prov, "provinsi", nama_prov

    for kunci in ("wilayah", "nama_wilayah", "nama", "name", "title"):
        teks = str(entri.get(kunci) or "").strip()
        if not teks:
            continue
        norm = _normalisasi_nama_wilayah(teks)
        if norm in per_nama:
            return per_nama[norm]
        # Coba buang awalan "Geoportal " / "Geoservis " / "Simpul "
        tanpa_awalan = re.sub(
            r"^(geoportal|geoservis|simpul jaringan|simpul|portal)\s+", "", norm
        ).strip()
        if tanpa_awalan in per_nama:
            return per_nama[tanpa_awalan]

    provinsi = str(entri.get("provinsi") or "").strip()
    tingkat = tingkat_asal if tingkat_asal in ("nasional", "provinsi", "kabupaten", "kota") else "kabupaten"
    wilayah = str(entri.get("wilayah") or entri.get("nama") or entri.get("name") or "").strip()
    return kode, wilayah, tingkat, provinsi


def _bangun_kandidat(entri, indeks, asal_catatan=""):
    if not isinstance(entri, dict):
        return None
    url = normalisasi_url(
        entri.get("url")
        or entri.get("base_url")
        or entri.get("service_url")
        or entri.get("domain")
    )
    if not url:
        return None

    nama = str(
        entri.get("nama") or entri.get("name") or entri.get("title") or ""
    ).strip()
    if not nama:
        nama = urlsplit(url).netloc

    kode, wilayah, tingkat, provinsi = _cocokkan_wilayah(entri, indeks)
    if tingkat in ("kabupaten", "kota") and not kode:
        return None

    return {
        "nama": nama,
        "url": url,
        "tipe": _tebak_tipe(url, entri.get("tipe") or entri.get("platform")),
        "tingkat": tingkat,
        "provinsi": provinsi,
        "wilayah": wilayah or nama,
        "kode_wilayah": kode,
        "lisensi": str(entri.get("lisensi") or "").strip(),
        "catatan": str(entri.get("catatan") or asal_catatan).strip(),
        "status": "belum_diperiksa",
        "status_diperiksa": None,
    }


def _ekstrak_daftar(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for kunci in ("simpul", "nodes", "data", "results", "services", "portal", "items"):
            nilai = data.get(kunci)
            if isinstance(nilai, list):
                return nilai
    return None


def ambil_jign(http, url_sumber, daftar_wilayah, galat=None):
    """Ambil daftar simpul dari endpoint JSON JIGN terstruktur."""
    url = str(url_sumber or "").strip()
    if not url:
        return []
    indeks = _indeks_wilayah(daftar_wilayah)
    try:
        jawab = http.ambil(url, timeout=TIMEOUT_HARVEST)
    except Exception as exc:
        pesan = "Harvest JIGN gagal (%s): %s" % (url, exc)
        LOG.warning(pesan)
        if galat is not None:
            galat.append(pesan)
        return []

    if not jawab.ok:
        pesan = "Harvest JIGN ditolak server (%s: HTTP %s)." % (url, jawab.kode_status)
        if galat is not None:
            galat.append(pesan)
        return []

    try:
        data = jawab.json()
    except (DataTidakValid, ValueError, TypeError):
        pesan = "Harvest JIGN (%s) bukan JSON yang sah." % url
        if galat is not None:
            galat.append(pesan)
        return []

    daftar = _ekstrak_daftar(data)
    if daftar is None:
        pesan = "Format JSON JIGN (%s) tidak dikenali." % url
        if galat is not None:
            galat.append(pesan)
        return []

    hasil = []
    for entri in daftar:
        kandidat = _bangun_kandidat(entri, indeks, asal_catatan="Hasil harvest JIGN")
        if kandidat is not None:
            hasil.append(kandidat)
    return hasil


def ambil_remote_provinsi(http, portal_provinsi, daftar_wilayah, galat=None):
    """Ambil daftar layanan eksternal dari endpoint ``/api/v2/services`` portal provinsi."""
    indeks = _indeks_wilayah(daftar_wilayah)
    hasil = []
    for prov in portal_provinsi or []:
        url_prov = normalisasi_url(prov.get("url"))
        if not url_prov:
            continue
        host_prov = urlsplit(url_prov).netloc
        target = "%s/api/v2/services" % url_prov
        try:
            jawab = http.ambil(target, params={"page_size": 50}, timeout=TIMEOUT_HARVEST)
        except Exception as exc:
            pesan = "Remote services %s gagal: %s" % (prov.get("nama") or url_prov, exc)
            LOG.debug(pesan)
            if galat is not None:
                galat.append(pesan)
            continue

        if not jawab.ok:
            pesan = "Remote services %s membalas HTTP %s." % (
                prov.get("nama") or url_prov,
                jawab.kode_status,
            )
            LOG.debug(pesan)
            if galat is not None:
                galat.append(pesan)
            continue
        try:
            data = jawab.json()
        except (DataTidakValid, ValueError, TypeError):
            pesan = "Remote services %s bukan JSON yang sah." % (
                prov.get("nama") or url_prov
            )
            LOG.debug(pesan)
            if galat is not None:
                galat.append(pesan)
            continue
        daftar = _ekstrak_daftar(data) or []
        for svc in daftar:
            if not isinstance(svc, dict):
                continue
            url_layanan = normalisasi_url(
                svc.get("base_url") or svc.get("service_url") or svc.get("url")
            )
            if not url_layanan or urlsplit(url_layanan).netloc == host_prov:
                continue
            mentah = dict(svc)
            mentah.setdefault("provinsi", prov.get("provinsi") or prov.get("wilayah") or "")
            kandidat = _bangun_kandidat(
                mentah,
                indeks,
                asal_catatan="Hasil harvest remote services %s" % (prov.get("nama") or host_prov),
            )
            if kandidat is not None:
                hasil.append(kandidat)
    return hasil


def kumpulkan_kandidat(http, daftar_wilayah, portal_provinsi, sumber_jign="", progres=None):
    """Kumpulkan kandidat simpul dari sumber JIGN + provinsi tanpa menyentuh Registry.

    Aman dijalankan di thread pekerja menggunakan snapshot ``daftar_wilayah``
    dan ``portal_provinsi`` dari thread utama.
    """
    galat = []
    kandidat = []
    sumber_jign = str(sumber_jign or "").strip()
    portal_provinsi = list(portal_provinsi or [])

    if not sumber_jign and not portal_provinsi:
        galat.append(
            "Belum ada sumber harvest (jign_harvest_url kosong dan belum ada portal "
            "tingkat provinsi terdaftar)."
        )
        return {"kandidat": [], "galat": galat}

    lapor(progres, 0.1, "mengambil daftar simpul JIGN")
    if sumber_jign:
        kandidat.extend(ambil_jign(http, sumber_jign, daftar_wilayah, galat=galat))

    lapor(progres, 0.5, "memeriksa remote services provinsi")
    if portal_provinsi:
        kandidat.extend(
            ambil_remote_provinsi(http, portal_provinsi, daftar_wilayah, galat=galat)
        )

    lapor(progres, 0.9, "menggabungkan kandidat")
    return {"kandidat": kandidat, "galat": galat}


def harvest_semua(http, registry, sumber_jign="", progres=None):
    """Jalankan harvest JIGN + remote services provinsi, lalu gabungkan ke Registry."""
    paket = kumpulkan_kandidat(
        http,
        registry.wilayah(),
        registry.portal_tingkat("provinsi"),
        sumber_jign=sumber_jign,
        progres=progres,
    )
    ringkas_gabung = registry.gabung_harvest(paket["kandidat"])
    lapor(progres, 1.0, "harvest selesai")
    return {
        "kandidat": paket["kandidat"],
        "ditambah": ringkas_gabung["ditambah"],
        "diperbarui": ringkas_gabung["diperbarui"],
        "dilewati": ringkas_gabung["dilewati"],
        "galat": paket["galat"],
    }
