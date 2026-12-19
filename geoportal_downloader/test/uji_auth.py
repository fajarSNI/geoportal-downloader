"""Uji offline untuk pengelolaan sesi login via QGIS Auth Manager (Fase 7).

Jalankan tanpa QGIS:  python test/uji_auth.py
"""

import os
import sys
import unittest

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from geoportal_downloader.core.auth import (  # noqa: E402
    ambil_authcfg,
    hapus_konfig_auth,
    kredensial_untuk,
    simpan_konfig_auth,
)
from geoportal_downloader.core.cache import Cache, PenyimpanMemori  # noqa: E402
from geoportal_downloader.core.errors import KonfigurasiTidakValid  # noqa: E402


class AuthConfigPalsu:
    def __init__(self, method="Basic"):
        self._id = ""
        self._name = ""
        self._method = method
        self._map = {}

    def id(self):
        return self._id

    def setId(self, val):  # noqa: N802
        self._id = val

    def name(self):
        return self._name

    def setName(self, val):  # noqa: N802
        self._name = val

    def method(self):
        return self._method

    def setMethod(self, val):  # noqa: N802
        self._method = val

    def configMap(self):  # noqa: N802
        return dict(self._map)

    def setConfig(self, key, val):  # noqa: N802
        self._map[key] = val

    def config(self, key, default=""):
        return self._map.get(key, default)


class AuthManagerPalsu:
    def __init__(self):
        self.simpanan = {}
        self._counter = 0

    def storeAuthenticationConfig(self, cfg, overwrite=False):  # noqa: N802
        if not cfg.id():
            self._counter += 1
            cfg.setId("auth%03d" % self._counter)
        self.simpanan[cfg.id()] = {
            "name": cfg.name(),
            "method": cfg.method(),
            "map": cfg.configMap(),
        }
        return True

    def updateAuthenticationConfig(self, cfg):  # noqa: N802
        if cfg.id() not in self.simpanan:
            return False
        self.simpanan[cfg.id()] = {
            "name": cfg.name(),
            "method": cfg.method(),
            "map": cfg.configMap(),
        }
        return True

    def loadAuthenticationConfig(self, authcfg_id, cfg, full=False):  # noqa: N802
        data = self.simpanan.get(authcfg_id)
        if not data:
            return False
        cfg.setId(authcfg_id)
        cfg.setName(data["name"])
        cfg.setMethod(data["method"])
        if full:
            for k, v in data["map"].items():
                cfg.setConfig(k, v)
        return True

    def removeAuthenticationConfig(self, authcfg_id):  # noqa: N802
        return self.simpanan.pop(authcfg_id, None) is not None


class UjiAuth(unittest.TestCase):
    def setUp(self):
        self.penyimpan = PenyimpanMemori()
        self.cache = Cache(penyimpan=self.penyimpan)
        self.mgr = AuthManagerPalsu()

    def test_simpan_ambil_hapus_tanpa_bocor_password(self):
        cfg_id = simpan_konfig_auth(
            "kab-hsu",
            "operator_hsu",
            "rahasia123",
            nama="HSU",
            cache=self.cache,
            auth_manager=self.mgr,
            kelas_config=AuthConfigPalsu,
        )
        self.assertTrue(cfg_id)
        self.assertEqual(ambil_authcfg("kab-hsu", cache=self.cache), cfg_id)

        # Password TIDAK boleh ada di cache / penyimpan plugin
        isi_cache = str(self.penyimpan._data)
        self.assertNotIn("rahasia123", isi_cache)
        self.assertNotIn("operator_hsu", isi_cache)

        kred = kredensial_untuk(
            "kab-hsu",
            cache=self.cache,
            auth_manager=self.mgr,
            kelas_config=AuthConfigPalsu,
        )
        self.assertEqual(kred, ("operator_hsu", "rahasia123"))

        # Update kredensial memakai authcfg_id yang sama
        cfg_id2 = simpan_konfig_auth(
            "kab-hsu",
            "operator_hsu",
            "baru456",
            cache=self.cache,
            auth_manager=self.mgr,
            kelas_config=AuthConfigPalsu,
        )
        self.assertEqual(cfg_id2, cfg_id)
        self.assertEqual(
            kredensial_untuk(
                "kab-hsu",
                cache=self.cache,
                auth_manager=self.mgr,
                kelas_config=AuthConfigPalsu,
            ),
            ("operator_hsu", "baru456"),
        )

        # Hapus sesi
        self.assertTrue(
            hapus_konfig_auth("kab-hsu", cache=self.cache, auth_manager=self.mgr)
        )
        self.assertEqual(ambil_authcfg("kab-hsu", cache=self.cache), "")
        self.assertIsNone(
            kredensial_untuk(
                "kab-hsu",
                cache=self.cache,
                auth_manager=self.mgr,
                kelas_config=AuthConfigPalsu,
            )
        )

    def test_validasi_masukan(self):
        with self.assertRaises(KonfigurasiTidakValid):
            simpan_konfig_auth(
                "kab-hsu",
                "",
                "x",
                cache=self.cache,
                auth_manager=self.mgr,
                kelas_config=AuthConfigPalsu,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
