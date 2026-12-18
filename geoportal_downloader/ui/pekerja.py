"""Menjalankan fungsi jaringan di luar thread UI."""

import logging

from qgis.PyQt.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from ..core.errors import pesan_manusiawi

LOG = logging.getLogger(__name__)


class _Tanda(QObject):
    selesai = pyqtSignal(object)
    gagal = pyqtSignal(str)


class Pekerja(QRunnable):
    """Satu tugas latar; hasil dikirim lewat signal (antrean ke thread UI)."""

    def __init__(self, fungsi, *args, **kwargs):
        super().__init__()
        self.fungsi = fungsi
        self.args = args
        self.kwargs = kwargs
        self.tanda = _Tanda()
        self.setAutoDelete(True)

    def run(self):
        try:
            hasil = self.fungsi(*self.args, **self.kwargs)
        except Exception as exc:  # satu kegagalan tidak boleh mematikan panel
            LOG.debug("Pekerja gagal", exc_info=True)
            self.tanda.gagal.emit(pesan_manusiawi(exc))
        else:
            self.tanda.selesai.emit(hasil)


def jalankan(fungsi, selesai, gagal, *args, **kwargs):
    """Jalankan ``fungsi`` di thread pool; hubungkan ke dua slot bound method.

    Pemanggil wajib menyimpan objek ``Pekerja`` yang dikembalikan selama tugas
    berjalan (mis. di list milik widget) supaya ``_Tanda`` tidak habis
    di-garbage-collect sebelum signal terkirim.
    """
    pekerja = Pekerja(fungsi, *args, **kwargs)
    pekerja.tanda.selesai.connect(selesai)
    pekerja.tanda.gagal.connect(gagal)
    QThreadPool.globalInstance().start(pekerja)
    return pekerja
