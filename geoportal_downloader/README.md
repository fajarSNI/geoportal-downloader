# Geoportal Downloader

Plugin QGIS 3.28+ untuk menelusuri dan mengunduh data geospasial Indonesia dari BIG, ATLAS ATR/BPN, dan geoportal daerah.

## Fitur

- Menelusuri dan mencari katalog data nasional maupun geoportal daerah.
- Memuat pratinjau data ke kanvas QGIS jika layanan mendukungnya.
- Mengunduh data vektor ke GeoPackage dan raster ke GeoTIFF.
- Menyertakan metadata sumber dan atribusi pada hasil unduhan.
- Memotong data dengan AOI hanya untuk unduhan BIG DEMNAS.

## Instalasi

1. Unduh ZIP plugin dari halaman [Releases](https://github.com/fajarSNI/geoportal-downloader/releases).
2. Di QGIS, buka **Plugins** → **Manage and Install Plugins**.
3. Pilih **Install from ZIP**, lalu pilih file ZIP yang diunduh.
4. Klik **Install Plugin** dan aktifkan plugin dari daftar **Installed**.

## Cara menggunakan

1. Buka **Web** → **Geoportal Downloader**.
2. Pilih sumber nasional atau geoportal daerah, lalu pilih portal.
3. Cari dataset yang dibutuhkan.
4. Pilih **Muat** untuk pratinjau bila tersedia, atau **Unduh** untuk menyimpan data.
5. Untuk BIG DEMNAS, pilih apakah unduhan memakai AOI. Sumber lain tidak dipotong dengan AOI.

Data vektor disimpan sebagai GeoPackage dan data raster sebagai GeoTIFF. Metadata sumber, lisensi, dan atribusi mengikuti informasi yang disediakan oleh portal.

## Batasan

Plugin menelusuri data publik. Dukungan pratinjau dan unduhan bergantung pada layanan masing-masing portal. Data yang diunduh tetap tunduk pada ketentuan dan lisensi sumbernya.

## Bantuan

Laporkan masalah atau minta fitur melalui [GitHub Issues](https://github.com/fajarSNI/geoportal-downloader/issues).
