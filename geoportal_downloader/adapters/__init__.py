"""Adapter protokol layanan.

Setiap modul di folder ini mengekspos kelas ``Adapter`` turunan
``core.adapter.BaseAdapter``:

    big_rbi.py       -> Adapter   (fase 3, tersedia)
    big_demnas.py    -> Adapter   (fase 3, tersedia)
    geonode.py       -> Adapter   (fase 4, tersedia)
    arcgis_rest.py   -> Adapter   (fase 5, tersedia)
    ogc_generic.py   -> Adapter   (fase 5, tersedia)
    inageoportal.py  -> Adapter   (fase 7, tersedia)

Adapter diimpor secara lambat: ``core.adapter.adapter_untuk`` mengembalikan
``None`` untuk modul yang belum ada, dan UI mengatakannya terus terang alih-alih
menampilkan tombol yang tidak berfungsi. Keenam adapter (``big_rbi``,
``big_demnas``, ``geonode``, ``arcgis_rest``, ``ogc_generic``, dan
``inageoportal``) kini tersedia.

Larangan yang berlaku untuk semua adapter:

- Tidak boleh ada ``requests`` langsung; pakai ``self.http``.
- Tidak boleh menyentuh widget/Qt; tidak boleh memanggil ``QgsMessageBar``.
- Tidak boleh mengarang lisensi. Kalau layanan tidak menyatakan, tulis
  "Tidak dinyatakan" atau "tidak diperiksa (perlu login)".
- Nilai ``bisa_unduh`` pada item harus jujur.
"""
