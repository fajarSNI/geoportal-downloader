"""Cache kecil dengan masa berlaku (TTL).

Dipakai untuk hasil deteksi portal dan status terakhir ``cek()`` supaya panel
tidak lambat saat dibuka. Penyimpanan baku memakai ``QgsSettings``; untuk uji
dan skrip tanpa QGIS tersedia ``PenyimpanMemori``.
"""

import json
import logging
import threading
import time

from .errors import KonfigurasiTidakValid

TTL_BAKU = 7 * 24 * 3600

LOG = logging.getLogger(__name__)


class PenyimpanMemori:
    """Penyimpan sementara di memori proses (untuk uji dan skrip)."""

    def __init__(self):
        self._data = {}

    def baca(self, kunci):
        return self._data.get(kunci)

    def tulis(self, kunci, teks):
        self._data[kunci] = teks

    def hapus(self, kunci):
        self._data.pop(kunci, None)


class PenyimpanQgs:
    """Penyimpan di ``QgsSettings``, satu kunci per entri cache."""

    NAMESPACE = "geoportal_downloader"

    def __init__(self):
        self._pengaturan = None
        self._kunci = threading.Lock()

    def _ambil_pengaturan(self):
        if self._pengaturan is None:
            from qgis.core import QgsSettings

            self._pengaturan = QgsSettings()
        return self._pengaturan

    @property
    def pengaturan(self):
        with self._kunci:
            return self._ambil_pengaturan()

    def _jalur(self, kunci):
        return "%s/%s" % (self.NAMESPACE, kunci)

    def baca(self, kunci):
        jalur = self._jalur(kunci)
        with self._kunci:
            try:
                pengaturan = self._ambil_pengaturan()
                if not pengaturan.contains(jalur):
                    return None
                nilai = pengaturan.value(jalur)
            except Exception:  # QgsSettings bisa melempar saat profil belum siap
                LOG.debug("Gagal membaca cache %s", jalur, exc_info=True)
                return None
        return nilai if isinstance(nilai, str) and nilai else None

    def tulis(self, kunci, teks):
        with self._kunci:
            self._ambil_pengaturan().setValue(self._jalur(kunci), teks)

    def hapus(self, kunci):
        with self._kunci:
            try:
                self._ambil_pengaturan().remove(self._jalur(kunci))
            except Exception:
                LOG.debug("Gagal menghapus cache %s", kunci, exc_info=True)


class Cache:
    """Ambil/simpan nilai apa pun dengan batas waktu."""

    def __init__(self, ttl_detik=TTL_BAKU, penyimpan=None):
        self.ttl_detik = float(ttl_detik)
        self.penyimpan = penyimpan if penyimpan is not None else PenyimpanQgs()

    def ambil(self, kunci):
        mentah = self.penyimpan.baca(kunci)
        if not mentah:
            return None
        try:
            bungkus = json.loads(mentah)
            waktu = float(bungkus.get("waktu", 0))
            ttl = float(bungkus.get("ttl", self.ttl_detik))
        except (TypeError, ValueError, AttributeError):
            self.hapus(kunci)
            return None
        if (time.time() - waktu) > ttl:
            self.hapus(kunci)
            return None
        return bungkus.get("nilai")

    def simpan(self, kunci, nilai, ttl_detik=None):
        ttl = self.ttl_detik if ttl_detik is None else float(ttl_detik)
        bungkus = {"waktu": time.time(), "ttl": ttl, "nilai": nilai}
        try:
            teks = json.dumps(bungkus, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise KonfigurasiTidakValid(
                "Nilai cache tidak bisa disimpan sebagai JSON.", detail=str(exc)
            )
        self.penyimpan.tulis(kunci, teks)

    def hapus(self, kunci):
        try:
            self.penyimpan.hapus(kunci)
        except Exception:
            LOG.debug("Gagal menghapus cache %s", kunci, exc_info=True)
