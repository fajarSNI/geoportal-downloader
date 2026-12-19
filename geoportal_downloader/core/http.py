"""Klien HTTP tunggal untuk seluruh plugin.

Satu sesi ``requests`` dengan User-Agent jelas, timeout, dan jeda antar
permintaan (300 ms baku) supaya tidak membanjiri server daerah.

``ambil()`` mengembalikan ``Respons`` tanpa melempar untuk status 4xx/5xx;
hanya kegagalan jaringan dan timeout yang menjadi exception. Pemanggil yang
ingin status diperiksa memakai ``ambil_json``/``ambil_teks``.
"""

import json
import logging
import threading
import time
from urllib.parse import urlsplit

from .errors import (
    DataTidakValid,
    KesalahanHttp,
    KesalahanJaringan,
    KonfigurasiTidakValid,
    WaktuHabis,
)

LOG = logging.getLogger(__name__)


class Respons:
    """Balasan HTTP minimal yang dipakai adapter dan modul deteksi."""

    def __init__(self, url, kode_status, teks="", headers=None, isi=None):
        self.url = url or ""
        self.kode_status = int(kode_status)
        self.teks = teks or ""
        self.headers = dict(headers or {})
        self.isi = isi if isi is not None else self.teks.encode("utf-8", "replace")

    @property
    def ok(self):
        return 200 <= self.kode_status < 300

    def json(self):
        try:
            return json.loads(self.teks)
        except (TypeError, ValueError) as exc:
            raise DataTidakValid(
                "Balasan server bukan JSON yang sah.", detail=str(exc)
            )

    def __repr__(self):
        return "<Respons %s %s>" % (self.kode_status, self.url)


def _petakan_exception(exc):
    """Ubah exception library HTTP menjadi error plugin."""
    jenis = type(exc).__name__.lower()
    if "timeout" in jenis:
        return WaktuHabis("Server tidak merespons dalam batas waktu.", detail=str(exc))
    return KesalahanJaringan("Gagal menghubungi server: %s" % exc, detail=str(exc))


class HttpClient:
    """Sesi HTTP bersama dengan jeda antar-permintaan."""

    USER_AGENT = (
        "GeoportalDownloader-QGIS/0.7.3 (+https://github.com/fajarSNI/geoportal-downloader)"
    )

    def __init__(self, timeout=60.0, jeda_detik=0.3, sesi=None, user_agent=None):
        self.timeout = float(timeout)
        self.jeda_detik = max(0.0, float(jeda_detik))
        self.user_agent = user_agent or self.USER_AGENT
        # Sesi yang disuntikkan pemanggil (uji) dipakai apa adanya; kalau tidak,
        # setiap thread punya sesi sendiri.
        self._sesi_tetap = sesi
        self._lokal = threading.local()
        self._daftar = []
        self._kunci = threading.Lock()
        self._kunci_daftar = threading.Lock()
        self._terakhir = 0.0

    def _buat_sesi(self):
        try:
            import requests
        except ImportError as exc:  # pragma: no cover - QGIS selalu menyediakannya
            raise KesalahanJaringan(
                "Modul requests tidak tersedia di Python QGIS.", detail=str(exc)
            )
        sesi = requests.Session()
        sesi.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "application/json, application/xml, text/xml, */*",
            }
        )
        with self._kunci_daftar:
            self._daftar.append(sesi)
        return sesi

    @property
    def sesi(self):
        """Sesi milik thread pemanggil.

        ``requests.Session`` tidak dirancang dipakai bersama antar-thread. Uji
        GUI 2026-12-04 sempat menghasilkan ``SSLError: invalid key length``
        ketika sesi yang dipakai thread pekerja dipakai lagi dari thread UI,
        jadi tiap thread memakai sesinya sendiri (koneksi tetap dipakai ulang
        di dalam thread itu).
        """
        if self._sesi_tetap is not None:
            return self._sesi_tetap
        sesi = getattr(self._lokal, "sesi", None)
        if sesi is None:
            sesi = self._buat_sesi()
            self._lokal.sesi = sesi
        return sesi

    def _tunggu_jeda(self):
        if self.jeda_detik <= 0:
            return
        with self._kunci:
            selisih = self.jeda_detik - (time.monotonic() - self._terakhir)
            if selisih > 0:
                time.sleep(selisih)
            self._terakhir = time.monotonic()

    def _reset_sesi_lokal(self):
        sesi = getattr(self._lokal, "sesi", None)
        if sesi is None:
            return
        self._lokal.sesi = None
        with self._kunci_daftar:
            if sesi in self._daftar:
                self._daftar.remove(sesi)
        try:
            sesi.close()
        except Exception:
            LOG.debug("Gagal menutup sesi HTTP lama", exc_info=True)

    @staticmethod
    def _bisa_ulang_ssl(exc):
        teks = str(exc)
        if "CERTIFICATE_VERIFY_FAILED" in teks:
            return False
        return "sslerror" in type(exc).__name__.lower() or "SSLError" in teks

    def ambil(
        self,
        url,
        params=None,
        timeout=None,
        headers=None,
        metode="GET",
        data=None,
        auth=None,
    ):
        """Lakukan permintaan; status 4xx/5xx tetap dikembalikan, bukan dilempar."""
        if auth is not None and urlsplit(str(url or "")).scheme.lower() != "https":
            raise KonfigurasiTidakValid(
                "Kredensial login hanya dikirim lewat HTTPS; portal ini memakai HTTP biasa."
            )
        self._tunggu_jeda()
        tenggat = self.timeout if timeout is None else float(timeout)
        try:
            jawab = self.sesi.request(
                metode,
                url,
                params=params,
                headers=headers,
                data=data,
                timeout=tenggat,
                auth=auth,
            )
        except Exception as exc:
            if self._sesi_tetap is None and self._bisa_ulang_ssl(exc):
                # Koneksi keep-alive di Windows/QGIS bisa rusak setelah provider
                # C++ QGIS (WMS/WFS) memakai OpenSSL; coba ulang sekali dengan sesi baru.
                self._reset_sesi_lokal()
                try:
                    jawab = self.sesi.request(
                        metode,
                        url,
                        params=params,
                        headers=headers,
                        data=data,
                        timeout=tenggat,
                        auth=auth,
                    )
                except Exception as exc2:
                    raise _petakan_exception(exc2) from exc2
            else:
                raise _petakan_exception(exc) from exc
        return Respons(
            getattr(jawab, "url", url),
            jawab.status_code,
            jawab.text,
            jawab.headers,
            getattr(jawab, "content", None),
        )

    def ambil_json(self, url, params=None, timeout=None, headers=None, auth=None):
        jawab = self.ambil(
            url, params=params, timeout=timeout, headers=headers, auth=auth
        )
        self._pastikan_ok(jawab, url)
        return jawab.json()

    def ambil_teks(self, url, params=None, timeout=None, headers=None, auth=None):
        jawab = self.ambil(
            url, params=params, timeout=timeout, headers=headers, auth=auth
        )
        self._pastikan_ok(jawab, url)
        return jawab.teks

    def ambil_bytes(self, url, params=None, timeout=None, headers=None, auth=None):
        jawab = self.ambil(
            url, params=params, timeout=timeout, headers=headers, auth=auth
        )
        self._pastikan_ok(jawab, url)
        return jawab.isi

    @staticmethod
    def _pastikan_ok(jawab, url):
        if jawab.kode_status in (401, 403):
            raise KesalahanHttp(
                jawab.kode_status,
                "Server meminta login (HTTP %s)." % jawab.kode_status,
                url=url,
            )
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=url)

    def tutup(self):
        with self._kunci_daftar:
            daftar = self._daftar
            self._daftar = []
            tetap, self._sesi_tetap = self._sesi_tetap, None
        if tetap is not None:
            daftar = daftar + [tetap]
        for sesi in daftar:
            try:
                sesi.close()
            except Exception:
                LOG.debug("Gagal menutup sesi HTTP", exc_info=True)
        self._lokal.sesi = None
