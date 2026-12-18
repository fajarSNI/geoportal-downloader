"""Kelas error plugin dan penerjemahnya ke pesan manusiawi.

Satu tempat untuk semua kegagalan supaya UI tidak pernah menampilkan traceback
mentah dan adapter tidak perlu tahu cara memformat pesan.
"""


class KesalahanPlugin(Exception):
    """Dasar semua error plugin."""

    baku = "Terjadi kesalahan pada plugin."

    def __init__(self, pesan=None, detail=None):
        self.pesan = pesan or self.baku
        self.detail = detail or ""
        super().__init__(self.pesan)

    def __str__(self):
        return self.pesan


class KesalahanJaringan(KesalahanPlugin):
    baku = "Tidak dapat menghubungi server."


class WaktuHabis(KesalahanJaringan):
    baku = "Server tidak merespons dalam batas waktu."


class KesalahanHttp(KesalahanPlugin):
    baku = "Server menolak permintaan."

    def __init__(self, kode_status, pesan=None, url=None, detail=None):
        self.kode_status = int(kode_status)
        self.url = url or ""
        super().__init__(
            pesan or "Server menolak permintaan (HTTP %s)." % self.kode_status,
            detail=detail,
        )


class DataTidakValid(KesalahanPlugin):
    baku = "Data dari server tidak sesuai bentuk yang diharapkan."


class BatasTerlampaui(KesalahanPlugin):
    baku = "Permintaan melewati batas yang diizinkan."


class KonfigurasiTidakValid(KesalahanPlugin):
    baku = "Konfigurasi plugin tidak sah."


class PortalTidakDikenal(KesalahanPlugin):
    baku = "Portal tidak ditemukan di registry."


def pesan_manusiawi(kesalahan):
    """Pesan siap tampil untuk pengguna; tidak pernah mengembalikan traceback."""
    if isinstance(kesalahan, KesalahanPlugin):
        return kesalahan.pesan
    return "Kesalahan tak terduga: %s" % kesalahan


def status_dari_kesalahan(kesalahan):
    """Petakan error ke status adapter: ``login`` | ``timeout`` | ``gagal``."""
    if isinstance(kesalahan, KesalahanHttp) and kesalahan.kode_status in (401, 403):
        return "login"
    if isinstance(kesalahan, WaktuHabis):
        return "timeout"
    return "gagal"


def status_wilayah(status_adapter):
    """Petakan status adapter ke status portal di registry (bagian 8 rencana)."""
    return {
        "ok": "aktif",
        "login": "login",
        "timeout": "offline",
        "gagal": "offline",
    }.get(status_adapter, "offline")
