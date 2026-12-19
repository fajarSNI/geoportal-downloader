"""Geoportal Downloader — plugin QGIS pengunduh data geoportal Indonesia per AOI.

QGIS memanggil ``classFactory(iface)`` saat plugin dimuat. Import berat
(modul ``plugin`` dan seluruh turunannya, termasuk PyQGIS) sengaja ditunda
sampai fungsi ini dipanggil supaya paket tetap bisa diimpor oleh skrip uji
tanpa QGIS.
"""


def classFactory(iface):  # noqa: N802 - nama wajib dari QGIS
    """Kembalikan instance plugin untuk QGIS."""
    from .plugin import GeoportalDownloaderPlugin

    return GeoportalDownloaderPlugin(iface)
