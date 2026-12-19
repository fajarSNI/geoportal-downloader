"""Deteksi jenis layanan sebuah portal (bagian 7 rencana).

Empat tanda tangan dicoba berurutan dengan timeout 8 detik, berhenti di yang
pertama cocok:

1. ``<url>/api/v2/datasets?limit=1``                    -> ``geonode``
2. ``<url>/geoserver/ows?...GetCapabilities``           -> ``ogc_generic``
3. ``<url>/rest/services?f=json``                       -> ``arcgis_rest``
4. ``<url>/csw?service=CSW&request=GetCapabilities``    -> ``ogc_generic`` (katalog)

Kalau ada adapter untuk tipe portal tersebut, ``periksa_portal`` memakai
``cek()`` adapter; kalau belum ada (fase 2), status diturunkan dari hasil
probe di sini. Hasil disimpan di cache per domain selama 7 hari.
"""

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from .adapter import adapter_untuk
from .errors import (
    DataTidakValid,
    KesalahanJaringan,
    KesalahanPlugin,
    KonfigurasiTidakValid,
    WaktuHabis,
    pesan_manusiawi,
    status_dari_kesalahan,
    status_wilayah,
)
from .http import HttpClient

LOG = logging.getLogger(__name__)

TIMEOUT_DETEKSI = 8.0

URUTAN = (
    ("geonode", "api/v2/datasets?limit=1", "json"),
    ("ogc_generic", "geoserver/ows?service=WMS&request=GetCapabilities", "xml"),
    ("arcgis_rest", "rest/services?f=json", "json"),
    ("arcgis_rest", "server/rest/services?f=json", "json"),
    ("arcgis_rest", "arcgis/rest/services?f=json", "json"),
    ("ogc_generic", "csw?service=CSW&request=GetCapabilities", "xml"),
)

# Versi dibaca dari elemen *Capabilities, bukan dari deklarasi <?xml version="1.0"?>.
_POLA_VERSI = re.compile(
    r"""<[^>]*Capabilities[^>]*?version\s*=\s*["']([0-9]+\.[0-9.]+)["']""", re.IGNORECASE
)


def sekarang():
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class HasilDeteksi:
    """Hasil satu kali pemeriksaan portal."""

    url: str
    tipe: str = ""
    status: str = "gagal"  # ok | login | timeout | gagal
    pesan: str = ""
    versi: str = ""
    diperiksa_pada: str = ""
    dari_cache: bool = False

    @property
    def dikenali(self):
        return bool(self.tipe)

    @property
    def status_wilayah(self):
        return status_wilayah(self.status)

    def sebagai_kamus(self):
        return {
            "url": self.url,
            "tipe": self.tipe,
            "status": self.status,
            "pesan": self.pesan,
            "versi": self.versi,
            "diperiksa_pada": self.diperiksa_pada,
        }


def domain(url):
    bagian = urlsplit((url or "").strip())
    return bagian.netloc.lower()


def _gabung(url, jalur):
    return url.rstrip("/") + "/" + jalur.lstrip("/")


def _versi_xml(teks):
    cocok = _POLA_VERSI.search(teks[:4096])
    return cocok.group(1) if cocok else ""


def _periksa_json(tipe, jawab):
    """Kembalikan versi kalau balasan cocok dengan tanda tangan JSON tipe ini."""
    try:
        data = jawab.json()
    except DataTidakValid:
        return None
    if not isinstance(data, dict) or "error" in data:
        return None
    if tipe == "geonode" and "datasets" in data:
        return ""
    if tipe == "arcgis_rest" and any(
        kunci in data for kunci in ("services", "folders", "currentVersion")
    ):
        return str(data.get("currentVersion") or "")
    return None


def _periksa_xml(tipe, teks):
    """Kembalikan versi kalau balasan XML cocok dengan Capabilities OGC."""
    if not teks:
        return None
    potongan = teks[:20000].lower()
    if "capabilities" not in potongan:
        return None
    if tipe == "ogc_generic":
        if "wms_capabilities" in potongan or "wmt_ms_capabilities" in potongan:
            return _versi_xml(teks)
        if "csw" in potongan and "getcapabilities" in potongan:
            return _versi_xml(teks)
    return None


def _probe(url, http, timeout):
    """Jalankan empat tanda tangan; kembalikan HasilDeteksi."""
    catatan = []
    perlu_login = False
    waktu_habis = False

    for tipe, jalur, jenis in URUTAN:
        target = _gabung(url, jalur)
        try:
            jawab = http.ambil(target, timeout=timeout)
        except WaktuHabis:
            waktu_habis = True
            continue
        except KesalahanJaringan:
            continue
        except Exception:  # sertifikat rusak, DNS aneh, dsb.
            LOG.debug("Probe %s gagal tak terduga", target, exc_info=True)
            continue

        if jawab.kode_status in (401, 403):
            perlu_login = True
            continue
        if not jawab.ok:
            catatan.append("%s: HTTP %s" % (jalur, jawab.kode_status))
            continue

        versi = (
            _periksa_json(tipe, jawab)
            if jenis == "json"
            else _periksa_xml(tipe, jawab.teks)
        )
        if versi is not None:
            return HasilDeteksi(
                url=url,
                tipe=tipe,
                status="ok",
                pesan="Terdeteksi lewat %s." % jalur,
                versi=versi,
                diperiksa_pada=sekarang(),
            )

    if perlu_login:
        return HasilDeteksi(
            url=url,
            status="login",
            pesan="Layanan merespons tetapi meminta login (HTTP 401/403).",
            diperiksa_pada=sekarang(),
        )
    if waktu_habis:
        return HasilDeteksi(
            url=url,
            status="timeout",
            pesan="Domain tidak merespons dalam %d detik." % int(timeout),
            diperiksa_pada=sekarang(),
        )
    rincian = (" Rincian: %s." % "; ".join(catatan[:3])) if catatan else ""
    return HasilDeteksi(
        url=url,
        status="gagal",
        pesan="Domain tidak merespons atau bukan layanan standar." + rincian,
        diperiksa_pada=sekarang(),
    )


def deteksi(url, http=None, cache=None, paksa=False, timeout=TIMEOUT_DETEKSI):
    """Deteksi tipe layanan sebuah URL portal, dengan cache per domain."""
    url = (url or "").strip()
    bagian = urlsplit(url)
    if bagian.scheme not in ("http", "https") or not bagian.netloc:
        raise KonfigurasiTidakValid(
            "URL portal harus diawali http:// atau https:// dan berisi domain."
        )

    http = http if http is not None else HttpClient()
    kunci = "deteksi:%s" % bagian.netloc.lower()

    if cache is not None and not paksa:
        simpanan = cache.ambil(kunci)
        if isinstance(simpanan, dict):
            return HasilDeteksi(
                url=simpanan.get("url") or url,
                tipe=simpanan.get("tipe") or "",
                status=simpanan.get("status") or "gagal",
                pesan=simpanan.get("pesan") or "",
                versi=simpanan.get("versi") or "",
                diperiksa_pada=simpanan.get("diperiksa_pada") or "",
                dari_cache=True,
            )

    hasil = _probe(url, http, float(timeout))
    if cache is not None:
        cache.simpan(kunci, hasil.sebagai_kamus())
    return hasil


def periksa_portal(portal, http=None, cache=None, paksa=False):
    """Periksa satu portal dan kembalikan status siap simpan di registry.

    Memakai ``cek()`` adapter kalau tersedia; kalau belum, jatuh ke
    :func:`deteksi`. Keluaran:

    ``{portal_id, kode_wilayah, tipe, status, status_adapter, pesan, versi, waktu}``
    dengan ``status`` salah satu dari ``aktif`` | ``login`` | ``offline``.
    """
    portal = dict(portal or {})
    http = http if http is not None else HttpClient()
    tipe = str(portal.get("tipe") or "").strip()
    versi = ""
    pesan = ""
    status_adapter = "gagal"

    adapter = adapter_untuk(tipe, portal, http, cache)
    if adapter is not None:
        try:
            keluaran = adapter.cek() or {}
            status_adapter = str(keluaran.get("status") or "gagal")
            versi = str(keluaran.get("versi") or "")
            pesan = str(keluaran.get("pesan") or "")
            if keluaran.get("tipe"):
                tipe = str(keluaran["tipe"])
        except KesalahanPlugin as exc:
            status_adapter = status_dari_kesalahan(exc)
            pesan = pesan_manusiawi(exc)
        except Exception as exc:  # adapter tidak boleh menjatuhkan panel
            LOG.debug("cek() adapter %s gagal", tipe, exc_info=True)
            status_adapter = "gagal"
            pesan = "Adapter gagal memeriksa portal: %s" % exc
    else:
        try:
            hasil = deteksi(portal.get("url", ""), http=http, cache=cache, paksa=paksa)
        except KesalahanPlugin as exc:
            status_adapter = status_dari_kesalahan(exc)
            pesan = pesan_manusiawi(exc)
        else:
            status_adapter = hasil.status
            versi = hasil.versi
            pesan = hasil.pesan
            if hasil.tipe:
                tipe = hasil.tipe

    return {
        "portal_id": str(portal.get("id") or ""),
        "kode_wilayah": str(portal.get("kode_wilayah") or ""),
        "tipe": tipe,
        "status": status_wilayah(status_adapter),
        "status_adapter": status_adapter,
        "pesan": pesan,
        "versi": versi,
        "waktu": sekarang(),
    }
