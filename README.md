# Geoportal Downloader

Plugin QGIS 3.28+ untuk menelusuri dan mengunduh data geospasial dari BIG,
ATLAS ATR/BPN, dan geoportal daerah. Data vektor disimpan sebagai GeoPackage,
sedangkan data raster disimpan sebagai GeoTIFF, beserta metadata sumber dan
atribusi.

Kode plugin berada di folder [`geoportal_downloader`](geoportal_downloader/).
Panduan instalasi, penggunaan, dan pengembangan ada di
[`geoportal_downloader/README.md`](geoportal_downloader/README.md).

## Pemeriksaan dan pembuatan paket

Di Windows, jalankan dari folder utama repo:

```powershell
.\tools\pasang.ps1 -TanpaPasang
```

Perintah itu menjalankan pemeriksaan otomatis dan membuat ZIP di
`geoportal_downloader/dist/` tanpa memasang plugin ke profil QGIS.

## Lisensi

Kode plugin menggunakan GNU GPL versi 3.0. Lihat berkas
[`LICENSE`](LICENSE). Data yang diunduh tetap tunduk pada lisensi masing-masing
sumber.

## Kontak

- **Author:** Fajar SNI
- **Email:** [fajar0971@gmail.com](mailto:fajar0971@gmail.com)
- **Bug Report:** [GitHub Issues](https://github.com/fajarSNI/geoportal-downloader/issues)
- **Traktir Kopi:** [teer.id/fajarsni](https://teer.id/fajarsni)
