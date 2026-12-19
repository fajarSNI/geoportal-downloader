"""Adapter BIG — DEMNAS (ArcGIS ImageServer, ``exportImage``).

Raster diambil sesuai bbox AOI, ukuran piksel dibatasi (baku 4000 px per sisi)
supaya satu permintaan tidak membebani server, lalu disimpan sebagai GeoTIFF
dan dipotong ke AOI oleh :mod:`core.raster`. CRS permintaan mengikuti CRS asli
layanan kalau dikenal; bbox selalu dikirim dalam EPSG:4326.
"""

import logging
import math
import re
import time

from qgis.core import QgsProject, QgsRasterLayer

from ..core import raster
from ..core.adapter import BaseAdapter, item, lapor
from ..core.errors import DataTidakValid, KesalahanHttp, KesalahanPlugin

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TIMEOUT_UNDUH = 240
TTL_KATALOG = 7 * 24 * 3600

_POLA_TAG = re.compile(r"<[^>]+>")

TEKS_ATRIBUSI = (
    "DEM Nasional (DEMNAS), resolusi 0,27 arc-second, datum vertikal EGM2008 — "
    "Badan Informasi Geospasial (BIG). Dipotong sesuai AOI pada %s."
)


def _bersih(teks):
    return _POLA_TAG.sub("", str(teks or "")).strip()


class Adapter(BaseAdapter):
    """DEMNAS lewat ImageServer BIG."""

    nama = "big_demnas"
    label = "BIG — DEMNAS"
    tipe_hasil = "raster"
    PEMILIK = "Badan Informasi Geospasial (BIG)"
    SUFIKS = "[BIG]"

    # DEMNAS: 0,27 arc-second per piksel.
    RESOLUSI_DERAJAT = 0.27 / 3600.0
    MAKS_PIKSEL = 4000

    # Uji jaringan 2026-12-04: exportImage membalas 200 OK berisi piksel tak
    # terinisialisasi (≈±FLT_MAX) untuk piksel keluar lebih halus dari
    # ≈0,00045°. Batas aman dipakai saat resolusi asli ditolak server.
    PIKSEL_AMAN_DERAJAT = 0.0005

    # -- katalog -----------------------------------------------------------
    def _json(self, url, params=None):
        if params is None:
            params = {"f": "json"}
        kunci = "katalog:%s" % url
        if self.cache is not None:
            simpanan = self.cache.ambil(kunci)
            if isinstance(simpanan, dict):
                return simpanan
        data = self.http.ambil_json(url, params=params, timeout=TIMEOUT_KATALOG)
        if not isinstance(data, dict) or data.get("error"):
            raise DataTidakValid("Balasan ImageServer tidak dikenali: %s" % url)
        if self.cache is not None:
            self.cache.simpan(kunci, data, ttl_detik=TTL_KATALOG)
        return data

    def _info(self):
        return self._json(self.url_dasar, params={"f": "json"})

    def cek(self):
        info = self._info()
        return {
            "status": "ok",
            "pesan": "ImageServer DEMNAS menjawab.",
            "versi": str(info.get("currentVersion") or ""),
            "tipe": self.nama,
        }

    def _lisensi(self, info):
        """Hanya ``licenseInfo`` yang dianggap pernyataan lisensi.

        ``copyrightText`` adalah atribusi, bukan lisensi: kalau layanan tidak
        menyebut lisensi, jawabannya ``Tidak dinyatakan``.
        """
        return _bersih(info.get("licenseInfo")) or "Tidak dinyatakan"

    def cari(self, kata="", bbox=None, tema=None):
        """DEMNAS adalah satu layanan; katalog selalu berisi satu item."""
        kata = (kata or "").strip().lower()
        judul = "DEMNAS — DEM Nasional (0,27 arc-second)"
        if kata and kata not in judul.lower() and kata not in "dem demnas elevasi ketinggian":
            return []
        if tema and tema.lower() != "dem":
            return []
        info = self._info()
        resolusi = info.get("pixelSizeX")
        abstrak = (
            "Model elevasi nasional BIG, resolusi 0,27 arc-second (≈8,3 m), "
            "datum vertikal EGM2008."
        )
        if resolusi:
            abstrak += " Ukuran piksel layanan: %s derajat." % resolusi
        abstrak += (
            " Server membatasi ekspor: piksel lebih halus dari ≈0,0005° "
            "(≈55 m) dibalas kosong, jadi unduhan memakai batas itu."
        )
        return [
            item(
                id="demnas",
                judul=judul,
                abstrak=abstrak,
                tipe="raster",
                tema="DEM",
                crs="EPSG:4326",
                lisensi=self._lisensi(info),
                bisa_unduh=True,
            )
        ]

    # -- muat di QGIS -------------------------------------------------------
    def muat(self, entri):
        layer = QgsRasterLayer(
            self.url_dasar, "DEMNAS %s" % self.SUFIKS, "arcgisrest"
        )
        if not layer.isValid():
            raise KesalahanPlugin(
                "QGIS ini tidak bisa memuat ImageServer sebagai layer: provider "
                "raster ArcGIS REST tidak tersedia. Pakai tombol Unduh untuk "
                "mengambil GeoTIFF sesuai AOI."
            )
        self.terapkan_metadata(layer, entri, self._lisensi(self._info()))
        QgsProject.instance().addMapLayer(layer)
        return layer.id()

    # -- unduh --------------------------------------------------------------
    def dukung_unduh(self):
        return True

    def _ukuran(self, bbox, piksel_derajat=None):
        """Ukuran piksel proporsional terhadap bbox, dibatasi ``MAKS_PIKSEL``.

        ``piksel_derajat`` memaksa ukuran piksel keluar minimal sebesar itu
        (dipakai saat server menolak resolusi asli).
        """
        minx, miny, maxx, maxy = bbox
        resolusi = max(float(piksel_derajat or 0.0), self.RESOLUSI_DERAJAT)
        lebar = max(1, int(math.ceil((maxx - minx) / resolusi)))
        tinggi = max(1, int(math.ceil((maxy - miny) / resolusi)))
        skala = min(1.0, self.MAKS_PIKSEL / float(max(lebar, tinggi)))
        if skala < 1.0:
            lebar = max(1, int(lebar * skala))
            tinggi = max(1, int(tinggi * skala))
        return lebar, tinggi, skala < 1.0

    def _image_sr(self, info):
        acuan = info.get("spatialReference") or {}
        for kunci in ("latestWkid", "wkid"):
            try:
                kode = int(acuan.get(kunci))
            except (TypeError, ValueError):
                continue
            if kode > 0:
                return str(kode)
        return "4326"

    def _minta(self, bbox, lebar, tinggi, info):
        params = {
            "bbox": "%.6f,%.6f,%.6f,%.6f" % tuple(bbox),
            "bboxSR": "4326",
            "imageSR": self._image_sr(info),
            "size": "%d,%d" % (lebar, tinggi),
            "format": "tiff",
            "pixelType": "F32",
            "interpolation": "RSP_BilinearInterpolation",
            "f": "image",
        }
        jawab = self.http.ambil(
            "%s/exportImage" % self.url_dasar, params=params, timeout=TIMEOUT_UNDUH
        )
        if not jawab.ok:
            raise KesalahanHttp(
                jawab.kode_status,
                "exportImage ditolak server (HTTP %s). Perkecil AOI lalu coba lagi."
                % jawab.kode_status,
                url=self.url_dasar,
            )
        if not jawab.isi:
            raise DataTidakValid("Server mengirim raster kosong.")
        return jawab

    def tawarkan_aoi(self, entri=None):
        """DEMNAS berskala nasional: tawarkan pilihan AOI opsional saat unduh."""
        return True

    @staticmethod
    def _bbox_penuh(info):
        """Batas seluruh layanan DEMNAS, dipakai saat AOI tidak diisi."""
        for kunci in ("fullExtent", "extent", "initialExtent"):
            ext = info.get(kunci)
            if not isinstance(ext, dict):
                continue
            try:
                return (
                    float(ext["xmin"]),
                    float(ext["ymin"]),
                    float(ext["xmax"]),
                    float(ext["ymax"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
        raise DataTidakValid(
            "Layanan DEMNAS tidak mencantumkan batas wilayah; isi AOI untuk mengunduh."
        )

    def unduh(self, entri, aoi, tujuan, progres=None):
        info = self._info()
        bbox = aoi.bbox() if aoi is not None else self._bbox_penuh(info)
        lebar, tinggi, diperkecil = self._ukuran(bbox)
        lapor(progres, 0.2, "meminta %d×%d piksel" % (lebar, tinggi))
        jawab = self._minta(bbox, lebar, tinggi, info)
        piksel = raster.periksa_isi(jawab.isi)

        dibatasi_server = False
        if piksel["rusak"]:
            # Server membalas 200 OK tanpa piksel sah untuk resolusi halus.
            # Minta ulang pada batas aman supaya pengguna tetap dapat data.
            lapor(
                progres,
                0.45,
                "resolusi asli dibalas kosong; meminta ulang ≈%d m/piksel"
                % int(self.PIKSEL_AMAN_DERAJAT * 111320),
            )
            lebar, tinggi, _ = self._ukuran(bbox, self.PIKSEL_AMAN_DERAJAT)
            jawab = self._minta(bbox, lebar, tinggi, info)
            piksel = raster.periksa_isi(jawab.isi)
            dibatasi_server = True
            if piksel["rusak"]:
                raise DataTidakValid(
                    "Server BIG membalas raster tanpa piksel sah untuk AOI ini "
                    "(nilai ≈±1e38). Coba AOI lebih besar atau unduh langsung dari "
                    "geoportal BIG."
                )

        piksel_derajat = (bbox[2] - bbox[0]) / float(max(1, lebar))
        diresampling = diperkecil or dibatasi_server

        lapor(
            progres,
            0.6,
            "menyimpan dan memotong ke AOI" if aoi is not None else "menyimpan raster",
        )
        lisensi = self._lisensi(info)
        catatan = []
        if diperkecil:
            catatan.append("piksel diresampling ke %d px maksimum" % self.MAKS_PIKSEL)
        if dibatasi_server:
            catatan.append(
                "diresampling ke ≈%d m/piksel karena server mengirim raster kosong "
                "pada resolusi asli" % int(piksel_derajat * 111320)
            )
        batasan = _bersih(info.get("accessInformation"))
        if catatan:
            batasan = "; ".join([bagian for bagian in (batasan, "; ".join(catatan)) if bagian])
        meta = {
            "sumber_judul": entri.get("judul") or "DEMNAS",
            "sumber_pemilik": self.PEMILIK,
            "portal_id": self.portal_id,
            "sumber_url": "%s/exportImage" % self.url_dasar,
            "atribusi_teks": TEKS_ATRIBUSI % time.strftime("%Y-%m-%d"),
            "lisensi": lisensi,
            "lisensi_url": "",
            "batasan": batasan,
            "waktu_unduh": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "aoi_wkt": aoi.wkt if aoi is not None else "",
            "modifikasi": ("dipotong AOI" if aoi is not None else "seluruh layanan tanpa potong AOI")
            + (", piksel diresampling" if diresampling else ""),
        }
        hasil = raster.simpan_geotiff(jawab.isi, tujuan, aoi=aoi, meta=meta)
        lapor(progres, 1.0, "GeoTIFF %d×%d" % (hasil["lebar"], hasil["tinggi"]))
        return hasil["path"]
