"""Adapter Ina-Geoportal — unduh ber-sesi login (Fase 7).

Memakai sesi login pengguna dari QGIS Auth Manager (``core/auth.py``).
Tidak pernah menyimpan password di berkas plugin dan tidak melakukan scraping
HTML: hanya mengakses endpoint JSON/OGC terstruktur.
"""

import logging
import time

from ..core import geopackage
from ..core.adapter import BaseAdapter, item, lapor
from ..core.errors import DataTidakValid, KesalahanHttp, KesalahanPlugin
from . import _ogc

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TIMEOUT_UNDUH = 180


class Adapter(BaseAdapter):
    """Ina-Geoportal dengan autentikasi QGIS Auth Manager."""

    nama = "inageoportal"
    label = "Ina-Geoportal (QGIS Auth)"
    tipe_hasil = "keduanya"
    PEMILIK = "Badan Informasi Geospasial (BIG) — Ina-Geoportal"
    SUFIKS = "[BIG]"

    def _endpoint_katalog(self):
        dasar = self.url_dasar
        if dasar.lower().endswith(".json") or "/api/" in dasar.lower():
            return dasar
        return "%s/api/datasets" % dasar

    def cek(self):
        target = self._endpoint_katalog()
        auth = self.auth_sesi()
        jawab = self.http.ambil(target, timeout=TIMEOUT_KATALOG, auth=auth)
        if jawab.kode_status in (401, 403) or not self.punya_sesi():
            return {
                "status": "login",
                "pesan": "Ina-Geoportal membutuhkan sesi login (tombol Atur login).",
                "versi": "",
                "tipe": self.nama,
            }
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=target)
        data = jawab.json()
        if not isinstance(data, (dict, list)):
            raise DataTidakValid("Balasan Ina-Geoportal bukan JSON terstruktur.")
        return {
            "status": "ok",
            "pesan": "Sesi Ina-Geoportal aktif.",
            "versi": str(data.get("versi") or "") if isinstance(data, dict) else "",
            "tipe": self.nama,
        }

    def cari(self, kata="", bbox=None, tema=None):
        target = self._endpoint_katalog()
        params = {}
        if kata:
            params["q"] = kata.strip()
        if bbox is not None:
            params["bbox"] = "%.6f,%.6f,%.6f,%.6f" % tuple(bbox)

        jawab = self.http.ambil(
            target, params=params or None, timeout=TIMEOUT_KATALOG, auth=self.auth_sesi()
        )
        if jawab.kode_status in (401, 403):
            raise KesalahanHttp(
                jawab.kode_status,
                "Ina-Geoportal meminta login (HTTP %s). Atur sesi lewat tombol Atur login."
                % jawab.kode_status,
                url=target,
            )
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=target)

        data = jawab.json()
        daftar = data.get("datasets") if isinstance(data, dict) else data
        if not isinstance(daftar, list):
            raise DataTidakValid("Katalog Ina-Geoportal tidak berisi daftar dataset.")

        kata_kecil = (kata or "").strip().lower()
        tema_kecil = (tema or "").strip().lower()
        sudah_login = self.punya_sesi()

        hasil = []
        for ds in daftar:
            if not isinstance(ds, dict):
                continue
            judul = str(ds.get("judul") or ds.get("title") or ds.get("nama") or "").strip()
            if not judul:
                continue
            abstrak = str(ds.get("abstrak") or ds.get("abstract") or "").strip()
            tema_item = str(ds.get("tema") or ds.get("category") or "").strip()
            if tema_kecil and tema_item.lower() != tema_kecil:
                continue
            if kata_kecil and kata_kecil not in judul.lower() and kata_kecil not in abstrak.lower():
                continue

            lisensi = str(ds.get("lisensi") or ds.get("license") or "").strip()
            if not lisensi:
                lisensi = (
                    "Tidak dinyatakan"
                    if sudah_login
                    else "tidak diperiksa (perlu login)"
                )

            unduh_url = str(ds.get("unduh_url") or ds.get("download_url") or "").strip()
            wms_url = str(ds.get("wms_url") or "").strip()
            layer_name = str(ds.get("layer_name") or ds.get("id") or judul).strip()
            bisa_unduh = bool(sudah_login and unduh_url)

            hasil.append(
                item(
                    id=str(ds.get("id") or layer_name),
                    judul=judul,
                    abstrak=abstrak,
                    tipe="vektor",
                    layer_name=layer_name,
                    crs=str(ds.get("crs") or "EPSG:4326"),
                    tahun=str(ds.get("tahun") or "") or None,
                    lisensi=lisensi,
                    bisa_unduh=bisa_unduh,
                    tema=tema_item or None,
                    wms_url=wms_url,
                    unduh_url=unduh_url,
                    atribusi_teks="%s — %s. Lisensi: %s. Diakses %s."
                    % (judul, self.PEMILIK, lisensi, time.strftime("%Y-%m-%d")),
                )
            )
        return hasil

    def muat(self, entri):
        wms_url = str((entri or {}).get("wms_url") or "").strip()
        if not wms_url:
            raise KesalahanPlugin(
                "Dataset Ina-Geoportal ini tidak menyediakan layanan WMS; gunakan tombol Unduh setelah login."
            )
        return None

    def siapkan_muat(self, entri):
        wms_url = str((entri or {}).get("wms_url") or "").strip()
        return _ogc.siapkan_wms(
            self.http,
            wms_url,
            (entri or {}).get("layer_name"),
            timeout=TIMEOUT_KATALOG,
            auth=self.auth_sesi(),
        )

    def pasang_muat(self, entri, bahan):
        wms_url = str((bahan or {}).get("wms_url") or (entri or {}).get("wms_url") or "")
        return _ogc.muat_wms(
            self,
            entri,
            wms_url,
            self.SUFIKS,
            atribusi=str((entri or {}).get("atribusi_teks") or ""),
            authcfg=self.authcfg_id(),
        )

    def dukung_unduh(self):
        return True

    def unduh(self, entri, aoi, tujuan, progres=None):
        if not self.punya_sesi():
            raise KesalahanHttp(
                401,
                "Unduhan Ina-Geoportal memerlukan sesi login. Simpan akun lewat tombol Atur login (QGIS Auth).",
                url=self.url_dasar,
            )
        unduh_url = str((entri or {}).get("unduh_url") or "").strip()
        if not unduh_url or not (entri or {}).get("bisa_unduh"):
            raise KesalahanPlugin("Item ini tidak memiliki endpoint unduhan terstruktur.")

        lapor(progres, 0.25, "mengunduh data ber-sesi Ina-Geoportal")
        params = {}
        if aoi is not None:
            minx, miny, maxx, maxy = aoi.bbox()
            params["bbox"] = "%.6f,%.6f,%.6f,%.6f" % (minx, miny, maxx, maxy)
        jawab = self.http.ambil(
            unduh_url,
            params=params or None,
            timeout=TIMEOUT_UNDUH,
            auth=self.auth_sesi(),
        )
        if jawab.kode_status in (401, 403):
            raise KesalahanHttp(
                jawab.kode_status,
                "Sesi login ditolak oleh server (HTTP %s). Perbarui akun lewat tombol Atur login."
                % jawab.kode_status,
                url=unduh_url,
            )
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=unduh_url)
        geojson = jawab.json()
        if not isinstance(geojson, dict) or "features" not in geojson:
            raise DataTidakValid("Balasan Ina-Geoportal bukan GeoJSON FeatureCollection.")

        lapor(
            progres,
            0.8,
            "memotong ke AOI dan menulis GeoPackage"
            if aoi is not None
            else "menulis GeoPackage",
        )
        judul = str((entri or {}).get("judul") or "InaGeoportal")
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        meta = {
            "sumber_judul": judul,
            "sumber_pemilik": self.PEMILIK,
            "portal_id": self.portal_id,
            "sumber_url": unduh_url,
            "atribusi_teks": str((entri or {}).get("atribusi_teks") or ""),
            "lisensi": lisensi,
            "lisensi_url": "",
            "batasan": "",
            "waktu_unduh": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "aoi_wkt": aoi.wkt if aoi is not None else "",
            "modifikasi": (
                "dipotong AOI, EPSG:4326"
                if aoi is not None
                else "tanpa pemotongan AOI, EPSG:4326"
            ),
        }
        hasil = geopackage.tulis_vektor(
            geojson,
            tujuan,
            geopackage.nama_layer_aman(judul, cadangan="inageoportal"),
            crs="EPSG:4326",
            meta=meta,
            aoi=aoi,
        )
        lapor(progres, 1.0, "%d fitur tersimpan" % hasil["jumlah_fitur"])
        return hasil["path"]
