"""Pengelolaan sesi login melalui QGIS Auth Manager (Fase 7).

Plugin TIDAK pernah menyimpan username atau password di ``portals.json``,
``portals_pengguna.json``, ataupun berkas cache plugin. Hanya ``authcfg_id``
milik QGIS Auth Manager yang disimpan di ``Cache`` / ``QgsSettings`` per
``portal_id``; kredensial terenkripsi dikelola sepenuhnya oleh QGIS.
"""

import logging

from .cache import Cache
from .errors import KesalahanPlugin, KonfigurasiTidakValid

LOG = logging.getLogger(__name__)

TTL_AUTHCFG = 365 * 24 * 3600


def _kunci(portal_id):
    return "authcfg:%s" % str(portal_id or "").strip()


def _qgis_auth(auth_manager=None, kelas_config=None):
    if auth_manager is not None and kelas_config is not None:
        return auth_manager, kelas_config
    try:
        from qgis.core import QgsApplication, QgsAuthMethodConfig
    except ImportError as exc:
        raise KesalahanPlugin(
            "QGIS Auth Manager tidak tersedia di luar lingkungan QGIS.",
            detail=str(exc),
        )
    mgr = auth_manager if auth_manager is not None else QgsApplication.authManager()
    if mgr is None:
        raise KesalahanPlugin("QGIS Auth Manager belum diinisialisasi.")
    return mgr, (kelas_config or QgsAuthMethodConfig)


def ambil_authcfg(portal_id, cache=None):
    """Kembalikan ``authcfg_id`` tersimpan untuk ``portal_id``, atau ``""``."""
    pid = str(portal_id or "").strip()
    if not pid:
        return ""
    cache = cache if cache is not None else Cache()
    nilai = cache.ambil(_kunci(pid))
    return str(nilai or "").strip()


def simpan_konfig_auth(
    portal_id,
    username,
    password,
    nama="",
    cache=None,
    auth_manager=None,
    kelas_config=None,
):
    """Simpan atau perbarui kredensial ``Basic`` di QGIS Auth Manager.

    Mengembalikan ``authcfg_id``; hanya ID tersebut yang dicatat di cache.
    """
    pid = str(portal_id or "").strip()
    user = str(username or "").strip()
    pwd = str(password or "")
    if not pid:
        raise KonfigurasiTidakValid("ID portal wajib ada untuk menyimpan sesi login.")
    if not user or not pwd:
        raise KonfigurasiTidakValid("Username dan password wajib diisi.")

    cache = cache if cache is not None else Cache()
    mgr, cls_cfg = _qgis_auth(auth_manager, kelas_config)

    lama_id = ambil_authcfg(pid, cache=cache)
    cfg = cls_cfg()
    cfg.setName(str(nama or ("Geoportal Downloader: %s" % pid)))
    cfg.setMethod("Basic")
    cfg.setConfig("username", user)
    cfg.setConfig("password", pwd)

    if lama_id:
        uji = cls_cfg()
        if mgr.loadAuthenticationConfig(lama_id, uji, False):
            cfg.setId(lama_id)
            if not mgr.updateAuthenticationConfig(cfg):
                raise KesalahanPlugin("Gagal memperbarui konfigurasi QGIS Auth.")
            cache.simpan(_kunci(pid), cfg.id(), ttl_detik=TTL_AUTHCFG)
            return str(cfg.id())

    if not mgr.storeAuthenticationConfig(cfg):
        raise KesalahanPlugin("Gagal menyimpan konfigurasi ke QGIS Auth Manager.")
    authcfg_id = str(cfg.id() or "")
    if not authcfg_id:
        raise KesalahanPlugin("QGIS Auth Manager tidak mengembalikan authcfg ID.")
    cache.simpan(_kunci(pid), authcfg_id, ttl_detik=TTL_AUTHCFG)
    return authcfg_id


def hapus_konfig_auth(portal_id, cache=None, auth_manager=None):
    """Hapus pemetaan dan konfigurasi autentikasi untuk ``portal_id``."""
    pid = str(portal_id or "").strip()
    if not pid:
        return False
    cache = cache if cache is not None else Cache()
    authcfg_id = ambil_authcfg(pid, cache=cache)
    cache.hapus(_kunci(pid))
    if not authcfg_id:
        return False
    try:
        mgr, _ = _qgis_auth(auth_manager, object)
        return bool(mgr.removeAuthenticationConfig(authcfg_id))
    except Exception:
        LOG.debug("Gagal menghapus authcfg %s dari QGIS Auth", authcfg_id, exc_info=True)
        return False


def kredensial_untuk(portal_id, cache=None, auth_manager=None, kelas_config=None):
    """Ambil ``(username, password)`` dari QGIS Auth Manager, atau ``None``."""
    authcfg_id = ambil_authcfg(portal_id, cache=cache)
    if not authcfg_id:
        return None
    try:
        mgr, cls_cfg = _qgis_auth(auth_manager, kelas_config)
    except KesalahanPlugin:
        return None
    cfg = cls_cfg()
    if not mgr.loadAuthenticationConfig(authcfg_id, cfg, True):
        return None
    user = str(cfg.config("username", "") or "").strip()
    pwd = str(cfg.config("password", "") or "")
    if not user:
        return None
    return (user, pwd)
