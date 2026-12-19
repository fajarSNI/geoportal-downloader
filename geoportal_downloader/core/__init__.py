"""Lapisan alur dan penyimpanan plugin.

Aturan pemisahan: ``core`` tidak boleh mengimpor Qt maupun ``adapters`` secara
langsung (adapter diambil lewat registry di ``core.adapter``), dan ``adapters``
tidak boleh menyentuh widget. Semua modul di sini bisa diimpor tanpa QGIS
kecuali ``core.aoi`` yang memang bekerja dengan geometri PyQGIS.
"""
