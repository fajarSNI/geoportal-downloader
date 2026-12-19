"""Registrasi plugin: ikon toolbar, menu, dan panel dock."""

import logging
import os

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from .core.cache import Cache
from .core.http import HttpClient
from .core.pengaturan import muat as muat_pengaturan
from .core.registry import Registry
from .ui.dock import PanelGeoportal

NAMA_MENU = "&Geoportal Downloader"
LOG = logging.getLogger("geoportal_downloader")


class GeoportalDownloaderPlugin:
    """Titik masuk plugin; satu panel dock, satu aksi menu/toolbar."""

    def __init__(self, iface):
        self.iface = iface
        self.panel = None
        self.aksi = None
        self.http = None
        self.registry = None
        self.pengaturan = {}

    def initGui(self):  # noqa: N802 - nama wajib dari QGIS
        self.pengaturan = muat_pengaturan()
        cache = Cache(ttl_detik=self.pengaturan.get("cache_hari", 7) * 86400)
        self.registry = Registry(cache=cache)
        self.http = HttpClient(
            timeout=self.pengaturan.get("timeout_detik", 60),
            jeda_detik=self.pengaturan.get("jeda_ms", 300) / 1000.0,
        )

        self.aksi = QAction(
            QIcon(self._jalur_ikon()), "Geoportal Downloader", self.iface.mainWindow()
        )
        self.aksi.setObjectName("geoportalDownloaderAksi")
        self.aksi.setCheckable(True)
        self.aksi.setToolTip("Telusuri geoportal Indonesia dan muat/unduh data per AOI")
        self.aksi.triggered.connect(self._tampilkan)

        self.iface.addToolBarIcon(self.aksi)
        self.iface.addPluginToWebMenu(NAMA_MENU, self.aksi)

    def _jalur_ikon(self):
        jalur = os.path.join(os.path.dirname(__file__), "resources", "icon.png")
        if os.path.exists(jalur):
            return jalur
        return QgsApplication.getThemeIcon("mActionAdd.svg")

    def _tampilkan(self, dicentang=True):
        if dicentang:
            self._buka_panel()
        elif self.panel is not None:
            self.panel.hide()

    def _buka_panel(self):
        if self.panel is None:
            self.panel = PanelGeoportal(
                self.iface, self.registry, self.http, self.pengaturan
            )
            self.iface.mainWindow().addDockWidget(
                Qt.RightDockWidgetArea, self.panel
            )
            self.panel.visibilityChanged.connect(self._panel_terlihat)
            self.panel.destroyed.connect(self._panel_dimusnahkan)
        self.panel.show()
        self.panel.raise_()

    def _panel_terlihat(self, terlihat):
        if self.aksi is not None and self.aksi.isChecked() != bool(terlihat):
            self.aksi.setChecked(bool(terlihat))

    def _panel_dimusnahkan(self, *_):
        self.panel = None

    def unload(self):
        if self.panel is not None:
            try:
                self.panel.bersihkan()
            except Exception:
                LOG.debug("Gagal membersihkan panel", exc_info=True)
            self.iface.mainWindow().removeDockWidget(self.panel)
            self.panel.deleteLater()
            self.panel = None
        if self.aksi is not None:
            self.iface.removePluginWebMenu(NAMA_MENU, self.aksi)
            self.iface.removeToolBarIcon(self.aksi)
            self.aksi.deleteLater()
            self.aksi = None
        if self.http is not None:
            self.http.tutup()
            self.http = None
