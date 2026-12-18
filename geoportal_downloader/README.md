# Geoportal Downloader (QGIS)

Plugin QGIS 3.28+ untuk menelusuri geoportal Indonesia: pilih sumber data
(nasional atau geoportal daerah), pilih portal, cari dataset, lalu muat atau
unduh. AOI hanya tersedia saat mengunduh BIG DEMNAS; dataset lain diunduh tanpa
pemotongan AOI. Satu kerangka plugin, banyak adapter — identitas portal disimpan
sebagai data di `config/portals.json`, bukan sebagai kode.

Status: **fase 1-7** (kerangka plugin, registry/deteksi, adapter BIG, GeoNode,
ArcGIS REST daerah, OGC generik, harvest daftar simpul, antrean unduhan
`QgsTask`). Keenam adapter (`big_rbi`, `big_demnas`, `geonode`, `arcgis_rest`,
`ogc_generic`, dan `inageoportal`) tersedia.

Daftar wilayah tidak lagi dikurasi tangan: `config/wilayah.json` diturunkan
dari snapshot simpul JIGN (`config/simpul.json`, 479 simpul Ina-GeoID) plus
portal publik yang terdaftar, sehingga 38 provinsi dan ~388 kabupaten/kota
muncul di dropdown. Sesi login QGIS Auth Manager (`core/auth.py`,
`ui/dialog_login.py`) disimpan untuk integrasi portal ber-login, tetapi
belum ditampilkan sebagai tombol di panel.

## Penulis

- Nama: **Fajar SNI**
- Email: fajar09741@gmail.com
- GitHub: <https://github.com/fajarSNI>
- Repositori: <https://github.com/fajarSNI/geoportal-downloader>
- Laporan bug/permintaan fitur: <https://github.com/fajarSNI/geoportal-downloader/issues>
- Dukungan pengembangan (opsional): <https://teer.id/fajarsni>

## Pasang

Cara cepat dari folder ini:

```bash
make install          # zip lalu ekstrak ke profil QGIS default
```

Lokasi profil default yang dipakai:

- Windows: `%APPDATA%/QGIS/QGIS3/profiles/default/python/plugins`
- Linux/macOS: `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins`

Profil lain: `make install PROFIL="/path/ke/profil/python/plugins"`.

Cara manual: buat `dist/geoportal_downloader-<versi>.zip` dengan `make zip`,
lalu pasang lewat **Plugin > Kelola dan Pasang Plugin > Pasang dari ZIP**.

`make` tidak selalu terpasang di Windows (Git Bash tidak membawanya). Kalau
begitu, pakai salah satu jalan ini:

- ekstrak `dist/geoportal_downloader-0.7.2.zip` (kalau ada) langsung ke folder
  `plugins` profil, atau
- buat sendiri dari folder plugin:

  ```bash
  mkdir -p dist/geoportal_downloader
  tar -cf - --exclude='dist' --exclude='__pycache__' --exclude='*.pyc' \
    --exclude='*.log' --exclude='.git' --exclude='test' \
    --exclude='logproses.md' --exclude='Makefile' . \
    | (cd dist/geoportal_downloader && tar -xf -)
  rm -rf dist/geoportal_downloader/dist
  (cd dist && python -m zipfile -c geoportal_downloader-0.7.2.zip geoportal_downloader)
  ```

Pastikan Python yang dipakai Python 3 (`python3` di Git Bash pada mesin ini,
karena `python` bisa menunjuk ke Python 2).

Setelah QGIS dijalankan ulang, aktifkan plugin di **Pengaturan > Plugin >
Terpasang**, lalu buka panel dari menu **Web > Geoportal Downloader**, ikon
toolbar, atau centang aksinya.

## Cara Pakai

1. **Sumber data & wilayah** — pilih sumber nasional (BIG RBI, BIG DEMNAS,
   ATLAS ATR/BPN) atau geoportal daerah (provinsi & kabupaten/kota).
   Untuk unduhan **BIG DEMNAS**, saat klik **Unduh** tersedia pilihan
   **Tanpa batasan AOI** (seluruh Indonesia) atau **Batasi dengan AOI**
   (dari kanvas, layer vektor, atau tempel WKT/GeoJSON, batas bawaan
   0,25 derajat persegi).
   (`config/pengaturan_default.json`).
2. **Sumber data** — dua pilihan yang tidak saling menggantikan:
   - **Nasional** — layanan Ina-GeoID, BIG (RBI, DEMNAS), dan Atlas ATR/BPN.
     Pilihan provinsi/kabupaten disembunyikan karena tidak dipakai.
   - **Kabupaten/kota** — geoportal daerah yang dipilih. Pilih provinsi lalu
     kabupaten/kota; portal yang ditawarkan hanya milik wilayah itu. Kalau
     wilayah belum punya portal terdaftar, simpul JIGN-nya sendiri dipakai
     sebagai portal (ditandai `[simpul]`), **bukan** diganti data nasional.
   Tipe layanan portal simpul tidak ditebak dari status CSW: saat portal itu
   pertama kali dipilih, panel mendeteksinya (`core/detect.py`) lalu menyimpan
   hasilnya di cache. `url_csw` simpul ikut tersimpan di `wilayah.json` sebagai
   petunjuk, bukan penentu tipe.

   Daftar wilayah berasal dari snapshot simpul JIGN Ina-GeoID ditambah portal
   publik terdaftar. Tiap entri diberi penanda sumber (`portal terdaftar`,
   `simpul JIGN`, atau `tanpa portal`) dan status portalnya:
   - `aktif` — domain menjawab layanan standar
   - `login` — layanan ada, unduhan butuh akun (pengelolaan sesi belum di panel)
   - `offline` — terdaftar tetapi tidak menjawab (entri tidak dihapus)
   - `belum_diperiksa` — nilai awal berkas bawaan

   Provinsi yang punya portal sendiri (mis. DKI Jakarta lewat Jakarta Satu)
   muncul sebagai item **Provinsi <nama> · portal provinsi** di puncak dropdown
   kabupaten. Baris kecil di bawah dropdown menampilkan jumlah simpul dan
   tanggal snapshot yang dipakai.

   Snapshot diperbarui lewat skrip dev-time (bukan runtime plugin):

   ```bash
   python3 tools/snapshot_simpul.py    # ambil ulang daftar simpul dari Ina-GeoID
   python3 tools/render_wilayah.py     # turunkan config/wilayah.json
   ```
3. **Portal** — pilih portal, lalu **Periksa status** untuk menjalankan deteksi
   (empat tanda tangan: GeoNode API, GeoServer WMS, ArcGIS REST, CSW). Hasilnya
   masuk cache per domain (7 hari) dan status per portal (30 hari).
4. **Tambah portal** — isi nama/URL, tekan **Deteksi** untuk mengenali tipe,
   lalu Simpan. Entri pengguna disimpan di
   `<profil QGIS>/geoportal_downloader/portals_pengguna.json`, terpisah dari
   berkas bawaan plugin, jadi tidak hilang saat plugin diperbarui.

Tab **Katalog** menampilkan hasil untuk portal yang memiliki adapter (`big_rbi`,
`big_demnas`, `geonode`, `arcgis_rest`, `ogc_generic`). Tombol **Unduh** hanya
aktif bila sumber jujur menyatakan dukungan unduhan (mis. WFS aktif atau
`geoJSON` didukung pada ArcGIS REST). Tab **Antrean** mengelola hingga 2
unduhan paralel lewat `QgsTask` (jeda 300 ms, retry otomatis untuk gangguan
jaringan sementara, dan penguncian per berkas `.gpkg`). Tombol **Perbarui
simpul** mengambil pembaruan daftar simpul terstruktur (JIGN / remote services
provinsi) dan menggabungkannya tanpa menimpa portal yang sudah dikurasi. Portal
yang ditemukan untuk wilayah di luar snapshot tetap disimpan dan ikut muncul di
dropdown dengan penanda `non-JIGN`.

Unduhan vektor masuk ke satu GeoPackage per portal dan sesi: unduhan berikutnya
dari portal yang sama menambahkan layer baru ke berkas itu, bukan menimpanya.
Setiap hasil membawa tabel `_meta_unduhan` (sumber, lisensi, atribusi, AOI bila
dipakai untuk DEMNAS, waktu, modifikasi, jumlah fitur) dan berkas `atribusi.txt`
di folder yang sama. Raster DEMNAS disimpan sebagai GeoTIFF di CRS sumber dan
dipotong ke AOI bila dipilih; tanpa AOI, unduhan memakai cakupan seluruh layanan
dengan batas ukuran piksel.

## Pengembangan

```bash
make uji      # uji offline: registry, deteksi, cache, error (tanpa QGIS)
make smoke    # periksa semua portal bawaan lewat jaringan, cetak ringkasan
make zip      # paket siap pasang
```

Uji headless memakai PyQGIS yang benar-benar terpasang, tanpa membuka jendela
QGIS. Di Windows (Git Bash), sesuaikan folder QGIS bila versinya berbeda:

```bash
QT_QPA_PLATFORM=offscreen \
  "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/smoke_headless.py
```

Di Linux/macOS cukup `QT_QPA_PLATFORM=offscreen python3 test/smoke_headless.py`
kalau modul `qgis` bisa diimpor dari Python sistem. Skrip ini memeriksa plugin,
panel, dropdown wilayah, dialog AOI DEMNAS, dialog portal, dan menulis berkas
portal di folder temp (profil QGIS tidak disentuh). Keluaran berakhir dengan baris
`N lulus, M gagal`, dan kode keluarnya 0 hanya kalau tidak ada kegagalan.

Uji jaringan sungguhan mengunduh RBI tanpa AOI dan DEMNAS dengan AOI kecil
`test/data/aoi_kecil.geojson`:

```bash
QT_QPA_PLATFORM=offscreen \
  "/c/Program Files/QGIS 3.44.13/bin/python-qgis-ltr.bat" test/uji_live_big.py
```

Skrip menjalankan `cek()`, `cari()`, `unduh()`, dan `muat()` untuk `big_rbi` dan
`big_demnas` ke `geoservices.big.go.id`, lalu memeriksa berkas hasilnya dengan
OGR/GDAL. Opsi: `--lewati-rbi`, `--lewati-demnas`, `--layanan NAMA`,
`--folder DIR`. Hasil ditulis ke folder temp; kode keluar 1 kalau ada langkah
gagal.

Dua perilaku server BIG yang ditemukan uji 2026-12-04 dan sudah ditangani
adapter:

- `exportImage` DEMNAS membalas 200 OK berisi piksel tak terinisialisasi
  (±≈1e38, bukan nilai elevasi) bila piksel keluar lebih halus dari ≈0,00045°.
  Adapter memeriksa nilai piksel (`core/raster.periksa_isi`), meminta ulang pada
  ≈0,0005° (≈54 m), lalu mencatat batas itu di tag `RESTRICTION`/`MODIFIED`.
  Resolusi asli 0,27 arc-second belum bisa diambil selama server begitu.
- Folder katalog RBI yang membalas HTML/bukan JSON dilewati, bukan menggagalkan
  seluruh katalog.

`muat()` BIG bergantung pada provider QGIS: `arcgismapserver` (vektor) dan
`arcgisrest` (raster). Pada QGIS 3.44.13 di mesin uji, provider raster
`arcgisrest` tidak terpasang dan `arcgismapserver` gagal memuat layanan apa pun
(termasuk server contoh Esri), jadi RBI dimuat sebagai cuplikan `/query` layer
pertama saja. Layanan RBI menolak pagination, jadi satu query menarik seluruh
layer (ratusan fitur, puluhan detik); karena itu cuplikan dibatasi 1000 fitur dan
layer yang lebih besar ditolak dengan pesan yang menyuruh memakai tombol Unduh
untuk mengambil dataset. DEMNAS hanya bisa diunduh — `muat()` menyebutkan alasannya, bukan
gagal diam-diam.

Pemuatan cuplikan RBI dijalankan dua tahap: `muat()` mencoba provider langsung
(tanpa jaringan) dan mengembalikan `None` kalau butuh data server; panel lalu
menjalankan `siapkan_muat()` di thread pekerja dan `pasang_muat()` di thread UI,
sehingga jendela QGIS tidak membeku 25 detik. `HttpClient` memakai satu
`requests.Session` per thread, bukan satu sesi bersama, agar tidak muncul
`SSLError: invalid key length` saat sesi dipakai dari thread berbeda.

Pemisahan lapisan:

- `adapters/` hanya bicara protokol layanan (tidak ada Qt, tidak ada `requests`
  langsung — pakai `self.http`)
- `core/` hanya bicara alur dan penyimpanan (`adapter.py`, `detect.py`,
  `registry.py`, `http.py`, `cache.py`, `aoi.py`, `errors.py`)
- `ui/` hanya bicara Qt (tidak ada `requests`, tidak ada `QgsMessageBar` di adapter)

Menambah dukungan portal baru: ubah `config/portals.json` (atau tambah lewat
dialog). Jangan menebak domain untuk wilayah tanpa simpul.

## Batas dan lisensi data

- Hanya data publik. Tidak ada data persil/bidang tanah BPN beserta atribut
  pemilik, tidak ada penembusan halaman ber-login, tidak ada scraping HTML,
  bypass rate limit, atau penyimpanan ulang basis data portal.
- Plugin tidak pernah menetapkan lisensi sendiri. Lisensi dan atribusi dibaca
  dari layanan sumber; kalau tidak dinyatakan, ditulis `Tidak dinyatakan`.
- Alat bantu analisis, bukan alat bukti hukum.
- Kode plugin: GNU GPL versi 3.0 (lihat `LICENSE`). Data yang diunduh tetap milik sumbernya
  dan tunduk pada lisensi masing-masing portal.
