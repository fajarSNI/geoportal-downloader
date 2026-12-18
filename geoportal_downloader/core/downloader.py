"""Antrean unduhan paralel berbasis ``QgsTask`` (Fase 6).

Mengatur:
- Maksimal ``permintaan_paralel`` tugas aktif bersamaan (baku 2).
- Jeda minimal ``jeda_ms`` antar mulai tugas (baku 300 ms).
- Pemeriksaan batas AOI (``aoi_maks_derajat_persegi``) sebelum masuk antrean.
- Retry otomatis 1x hanya untuk kesalahan jaringan/timeout sementara
  (``WaktuHabis``, ``KesalahanJaringan``), tidak untuk ``DataTidakValid``,
  ``BatasTerlampaui``, atau ``KesalahanHttp``.
- Pembaruan UI sepenuhnya lewat sinyal Qt di main thread — tidak pernah
  menyentuh widget dari dalam ``QgsTask.run()``.
"""

import logging
import math
import threading
import time
import uuid
from dataclasses import dataclass

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import QObject, Qt, QTimer, pyqtSignal

from .errors import (
    BatasTerlampaui,
    KesalahanJaringan,
    WaktuHabis,
    pesan_manusiawi,
)

LOG = logging.getLogger(__name__)


class _TugasDibatalkan(Exception):
    """Sentinel internal untuk memutus proses unduhan saat ``QgsTask`` dibatalkan."""


@dataclass
class TugasUnduh:
    """Satu item antrean unduhan."""

    id: str
    portal_id: str
    portal_nama: str
    judul: str
    adapter: object
    item: dict
    aoi: object
    tujuan: str
    status: str = "antre"  # antre | berjalan | membatalkan | selesai | gagal | batal
    progres: float = 0.0
    pesan: str = "Menunggu antrean"
    percobaan: int = 0
    hasil_path: str = ""
    lisensi: str = ""
    atribusi_teks: str = ""
    auto_muat: bool = False

    def ringkas(self):
        return {
            "id": self.id,
            "portal_id": self.portal_id,
            "portal_nama": self.portal_nama,
            "judul": self.judul,
            "tujuan": self.tujuan,
            "status": self.status,
            "progres": self.progres,
            "pesan": self.pesan,
            "percobaan": self.percobaan,
            "hasil_path": self.hasil_path,
            "lisensi": self.lisensi,
            "atribusi_teks": self.atribusi_teks,
            "auto_muat": self.auto_muat,
        }


def _bisa_diulang(exc):
    """True hanya untuk kegagalan jaringan/timeout sementara."""
    return isinstance(exc, (WaktuHabis, KesalahanJaringan))


class _TugasQgs(QgsTask):
    """Pekerja ``QgsTask``; ``run()`` tidak menyentuh widget Qt apa pun."""

    def __init__(self, tugas, selesai_cb):
        super().__init__(
            "Unduh %s" % tugas.judul,
            QgsTask.CanCancel,
        )
        self.tugas_id = tugas.id
        self._adapter = tugas.adapter
        self._item = dict(tugas.item or {})
        self._aoi = tugas.aoi
        self._tujuan = tugas.tujuan
        self._selesai_cb = selesai_cb
        self._kunci = threading.Lock()
        self._pesan_terakhir = ""
        self._bagian_terakhir = 0.0
        self.hasil_path = ""
        self.kesalahan = None

    def _lapor_aman(self, bagian, pesan=""):
        if self.isCanceled():
            raise _TugasDibatalkan()
        nilai = max(0.0, min(1.0, float(bagian or 0.0)))
        with self._kunci:
            self._bagian_terakhir = nilai
            self._pesan_terakhir = str(pesan or "")
        self.setProgress(nilai * 100.0)

    def progres_terakhir(self):
        with self._kunci:
            return self._bagian_terakhir, self._pesan_terakhir

    def run(self):
        if self.isCanceled():
            return False
        try:
            self.hasil_path = str(
                self._adapter.unduh(
                    self._item,
                    self._aoi,
                    self._tujuan,
                    progres=self._lapor_aman,
                )
                or ""
            )
        except _TugasDibatalkan:
            return False
        except Exception as exc:
            self.kesalahan = exc
            LOG.debug("Tugas unduh %s gagal", self.tugas_id, exc_info=True)
            return False
        return not self.isCanceled()

    def finished(self, result):
        # Dipanggil oleh QgsTaskManager di thread utama Qt.
        if self._selesai_cb is not None:
            self._selesai_cb(self, bool(result))


class AntreanUnduh(QObject):
    """Pengelola antrean unduhan paralel berbasis ``QgsTaskManager``."""

    antrean_berubah = pyqtSignal()
    tugas_diperbarui = pyqtSignal(dict)
    tugas_selesai = pyqtSignal(str, str)
    tugas_gagal = pyqtSignal(str, str)

    def __init__(self, pengaturan=None, task_manager=None, maks_percobaan=2, parent=None):
        super().__init__(parent)
        cfg = dict(pengaturan or {})
        self._maks_paralel = max(1, int(cfg.get("permintaan_paralel", 2)))
        self._jeda_detik = max(0.0, float(cfg.get("jeda_ms", 300)) / 1000.0)
        self._batas_aoi = float(cfg.get("aoi_maks_derajat_persegi", 0.25))
        self._maks_percobaan = max(1, int(maks_percobaan))
        self._task_manager = (
            task_manager if task_manager is not None else QgsApplication.taskManager()
        )
        self._tugas = {}
        self._urutan = []
        self._berjalan = {}
        self._terakhir_mulai = 0.0
        self._dimatikan = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._jadwalkan)

    # -- baca --------------------------------------------------------------
    def daftar(self):
        return [self._tugas[tid].ringkas() for tid in self._urutan if tid in self._tugas]

    def per_id(self, tugas_id):
        tugas = self._tugas.get(tugas_id)
        return tugas.ringkas() if tugas is not None else None

    def jumlah_aktif(self):
        return sum(
            1
            for tid in self._urutan
            if tid in self._tugas
            and self._tugas[tid].status in ("antre", "berjalan", "membatalkan")
        )

    # -- kendali -----------------------------------------------------------
    def tambah(self, adapter, item, aoi, tujuan, auto_muat=False):
        if aoi is not None and aoi.melebihi(self._batas_aoi):
            raise BatasTerlampaui(
                "AOI %.4f°² melewati batas %.2f°². Perkecil AOI sebelum mengunduh."
                % (aoi.luas_derajat(), self._batas_aoi)
            )
        portal = getattr(adapter, "portal", None) or {}
        item_dict = dict(item or {})
        tugas_id = uuid.uuid4().hex[:10]
        tugas = TugasUnduh(
            id=tugas_id,
            portal_id=str(getattr(adapter, "portal_id", "") or portal.get("id") or ""),
            portal_nama=str(portal.get("nama") or portal.get("id") or "-"),
            judul=str(item_dict.get("judul") or item_dict.get("id") or "Dataset"),
            adapter=adapter,
            item=item_dict,
            aoi=aoi,
            tujuan=str(tujuan),
            lisensi=str(item_dict.get("lisensi") or "Tidak dinyatakan"),
            atribusi_teks=str(item_dict.get("atribusi_teks") or ""),
            auto_muat=bool(auto_muat),
        )
        self._tugas[tugas_id] = tugas
        self._urutan.append(tugas_id)
        self.antrean_berubah.emit()
        self.tugas_diperbarui.emit(tugas.ringkas())
        self._jadwalkan()
        return tugas_id

    def batal(self, tugas_id):
        tugas = self._tugas.get(tugas_id)
        if tugas is None:
            return False
        if tugas.status == "antre":
            tugas.status = "batal"
            tugas.pesan = "Dibatalkan"
            self.tugas_diperbarui.emit(tugas.ringkas())
            self.antrean_berubah.emit()
            return True
        if tugas.status == "berjalan":
            tugas.status = "membatalkan"
            tugas.pesan = "Membatalkan…"
            qgs_task = self._berjalan.get(tugas_id)
            if qgs_task is not None:
                qgs_task.cancel()
            self.tugas_diperbarui.emit(tugas.ringkas())
            self.antrean_berubah.emit()
            return True
        return False

    def ulangi(self, tugas_id):
        tugas = self._tugas.get(tugas_id)
        if tugas is None or tugas_id in self._berjalan:
            return False
        if tugas.status not in ("gagal", "batal"):
            return False
        tugas.status = "antre"
        tugas.progres = 0.0
        tugas.percobaan = 0
        tugas.pesan = "Menunggu antrean"
        self.tugas_diperbarui.emit(tugas.ringkas())
        self.antrean_berubah.emit()
        self._jadwalkan()
        return True

    def bersihkan_selesai(self):
        hapus = [
            tid
            for tid in self._urutan
            if tid in self._tugas
            and self._tugas[tid].status in ("selesai", "gagal", "batal")
        ]
        for tid in hapus:
            self._urutan.remove(tid)
            self._tugas.pop(tid, None)
        if hapus:
            self.antrean_berubah.emit()

    def matikan(self):
        self._dimatikan = True
        self._timer.stop()
        for tid in list(self._urutan):
            tugas = self._tugas.get(tid)
            if tugas and tugas.status == "antre":
                tugas.status = "batal"
        for qgs_task in list(self._berjalan.values()):
            try:
                qgs_task.cancel()
            except Exception:
                LOG.debug("Gagal membatalkan QgsTask saat shutdown", exc_info=True)

    # -- penjadwalan internal (thread utama Qt) ----------------------------
    def _jadwalkan(self):
        if self._dimatikan:
            return
        while len(self._berjalan) < self._maks_paralel:
            berikut = self._tugas_berikutnya()
            if berikut is None:
                break
            selisih = self._jeda_detik - (time.monotonic() - self._terakhir_mulai)
            if selisih > 0 and self._terakhir_mulai > 0:
                ms = max(1, int(math.ceil(selisih * 1000)))
                if not self._timer.isActive():
                    self._timer.start(ms)
                break
            self._luncurkan(berikut)

    def _tugas_berikutnya(self):
        for tid in self._urutan:
            tugas = self._tugas.get(tid)
            if tugas is not None and tugas.status == "antre":
                return tugas
        return None

    def _luncurkan(self, tugas):
        tugas.status = "berjalan"
        tugas.percobaan += 1
        tugas.progres = 0.0
        tugas.pesan = (
            "Mengunduh…"
            if tugas.percobaan == 1
            else "Mengulang (%d/%d)…" % (tugas.percobaan, self._maks_percobaan)
        )
        self._terakhir_mulai = time.monotonic()

        qgs_task = _TugasQgs(tugas, self._pada_selesai)
        qgs_task.progressChanged.connect(
            self._pada_progres_sinyal, Qt.QueuedConnection
        )
        self._berjalan[tugas.id] = qgs_task
        self.tugas_diperbarui.emit(tugas.ringkas())
        self.antrean_berubah.emit()
        self._task_manager.addTask(qgs_task)

    def _pada_progres_sinyal(self, nilai):
        if self._dimatikan:
            return
        qgs_task = self.sender()
        if not isinstance(qgs_task, _TugasQgs):
            return
        tid = qgs_task.tugas_id
        if self._berjalan.get(tid) is not qgs_task:
            return
        tugas = self._tugas.get(tid)
        if tugas is None or tugas.status != "berjalan":
            return
        bagian, pesan = qgs_task.progres_terakhir()
        tugas.progres = max(bagian, float(nilai or 0.0) / 100.0)
        if pesan:
            tugas.pesan = pesan
        self.tugas_diperbarui.emit(tugas.ringkas())

    def _pada_selesai(self, qgs_task, berhasil):
        tid = qgs_task.tugas_id
        if self._berjalan.get(tid) is qgs_task:
            self._berjalan.pop(tid, None)
        if self._dimatikan:
            return

        tugas = self._tugas.get(tid)
        if tugas is None:
            self._jadwalkan()
            return

        if tugas.status in ("batal", "membatalkan") or qgs_task.isCanceled():
            tugas.status = "batal"
            tugas.pesan = "Dibatalkan"
            self.tugas_diperbarui.emit(tugas.ringkas())
            self.antrean_berubah.emit()
            self._jadwalkan()
            return

        if berhasil and qgs_task.kesalahan is None:
            tugas.status = "selesai"
            tugas.progres = 1.0
            tugas.hasil_path = qgs_task.hasil_path or tugas.tujuan
            tugas.pesan = "Selesai: %s" % tugas.hasil_path
            self.tugas_diperbarui.emit(tugas.ringkas())
            self.tugas_selesai.emit(tid, tugas.hasil_path)
            self.antrean_berubah.emit()
            self._jadwalkan()
            return

        exc = qgs_task.kesalahan
        if exc is not None and _bisa_diulang(exc) and tugas.percobaan < self._maks_percobaan:
            tugas.status = "antre"
            tugas.progres = 0.0
            tugas.pesan = "Gagal sementara (%s); dijadwalkan ulang" % pesan_manusiawi(exc)
            self.tugas_diperbarui.emit(tugas.ringkas())
            self.antrean_berubah.emit()
            self._jadwalkan()
            return

        pesan = pesan_manusiawi(exc) if exc is not None else "Unduhan gagal."
        tugas.status = "gagal"
        tugas.pesan = pesan
        self.tugas_diperbarui.emit(tugas.ringkas())
        self.tugas_gagal.emit(tid, pesan)
        self.antrean_berubah.emit()
        self._jadwalkan()
