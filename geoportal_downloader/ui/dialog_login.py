"""Dialog sesi login portal memakai QGIS Auth Manager (Fase 7).

Kredensial disimpan terenkripsi oleh QGIS Auth Manager; plugin hanya menyimpan
``authcfg_id`` di cache dan tidak pernah menulis password ke berkas plugin.
"""

import html

from qgis.PyQt.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core.auth import ambil_authcfg, hapus_konfig_auth, simpan_konfig_auth
from ..core.errors import pesan_manusiawi


class DialogLogin(QDialog):
    """Simpan atau hapus kredensial portal pada QGIS Auth Manager."""

    def __init__(
        self,
        portal,
        cache=None,
        auth_manager=None,
        kelas_config=None,
        parent=None,
    ):
        super().__init__(parent)
        self.portal = dict(portal or {})
        self.cache = cache
        self._auth_manager = auth_manager
        self._kelas_config = kelas_config
        self.authcfg_id = ambil_authcfg(self.portal.get("id"), cache=self.cache)
        self.perubahan = False

        self.setWindowTitle("Sesi login portal (QGIS Auth)")
        self.setMinimumWidth(380)
        self._bangun()

    def _bangun(self):
        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        nama_portal = html.escape(
            str(self.portal.get("nama") or self.portal.get("id") or "Portal")
        )
        info = QLabel(
            "<b>%s</b><br>"
            "Kredensial disimpan terenkripsi oleh <b>QGIS Auth Manager</b>, "
            "bukan di berkas plugin." % nama_portal
        )
        info.setWordWrap(True)
        info.setMinimumWidth(0)
        tata.addWidget(info)

        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 4)
        form.setSpacing(4)

        self.entri_user = QLineEdit()
        self.entri_user.setMinimumWidth(0)
        self.entri_user.setPlaceholderText("Username akun geoportal")
        self.entri_user.setToolTip("Masukkan username akun Anda pada portal ini")
        form.addRow("Username", self.entri_user)

        self.entri_password = QLineEdit()
        self.entri_password.setMinimumWidth(0)
        self.entri_password.setEchoMode(QLineEdit.Password)
        self.entri_password.setPlaceholderText("Password akun geoportal")
        self.entri_password.setToolTip("Password disimpan terenkripsi di QGIS Auth Manager")
        form.addRow("Password", self.entri_password)
        tata.addLayout(form)

        status_teks = (
            "Sesi tersimpan (authcfg: %s)." % self.authcfg_id
            if self.authcfg_id
            else "Belum ada sesi QGIS Auth untuk portal ini."
        )
        self.lbl_status = QLabel(status_teks)
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setMinimumWidth(0)
        self.lbl_status.setStyleSheet("color: palette(mid);")
        tata.addWidget(self.lbl_status)

        tombol = QHBoxLayout()
        tombol.setContentsMargins(0, 4, 0, 0)
        tombol.setSpacing(4)

        self.btn_hapus = QPushButton("Hapus sesi")
        self.btn_hapus.setEnabled(bool(self.authcfg_id))
        self.btn_hapus.setToolTip("Hapus konfigurasi login portal ini dari QGIS Auth Manager")
        self.btn_hapus.clicked.connect(self._hapus)

        self.btn_batal = QPushButton("Batal")
        self.btn_batal.setToolTip("Tutup dialog tanpa menyimpan perubahan")
        self.btn_batal.clicked.connect(self.reject)

        self.btn_simpan = QPushButton("Simpan ke QGIS Auth")
        self.btn_simpan.setDefault(True)
        self.btn_simpan.setToolTip("Simpan username dan password ke QGIS Auth Manager")
        self.btn_simpan.clicked.connect(self._simpan)

        tombol.addWidget(self.btn_hapus)
        tombol.addStretch(1)
        tombol.addWidget(self.btn_batal)
        tombol.addWidget(self.btn_simpan)
        tata.addLayout(tombol)

    def _simpan(self):
        try:
            self.authcfg_id = simpan_konfig_auth(
                self.portal.get("id"),
                self.entri_user.text().strip(),
                self.entri_password.text(),
                nama="Geoportal: %s" % (self.portal.get("nama") or self.portal.get("id")),
                cache=self.cache,
                auth_manager=self._auth_manager,
                kelas_config=self._kelas_config,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Sesi login tidak sah", pesan_manusiawi(exc))
            return
        self.perubahan = True
        self.accept()

    def _hapus(self):
        hapus_konfig_auth(
            self.portal.get("id"),
            cache=self.cache,
            auth_manager=self._auth_manager,
        )
        self.authcfg_id = ""
        self.perubahan = True
        self.accept()
