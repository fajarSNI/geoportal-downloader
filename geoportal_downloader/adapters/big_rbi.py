"""Adapter BIG — RBI tematik (ArcGIS REST MapServer).

Katalog dibaca dari endpoint yang terdaftar di ``portals.json`` (bukan domain
hardcode): akar layanan memberi daftar folder tema, tiap folder memberi daftar
service. Satu item katalog = satu service; pencarian kata kunci dan tema
menyaring daftar itu sebelum tampil.

Unduhan memakai ``/query`` per layer untuk mengambil data layanan. Geometri
dikembalikan dalam CRS asli layanan kalau EPSG-nya dikenal; kalau tidak,
permintaan diulang dengan ``outSR=4326`` supaya CRS yang ditulis tidak bohong.
Tidak ada akun, tidak ada halaman ber-login.
"""

import logging
import re
import time

from qgis.core import QgsProject, QgsVectorLayer

from ..core import geopackage
from ..core.adapter import BaseAdapter, item, lapor
from ..core.errors import DataTidakValid, KesalahanHttp, KesalahanPlugin

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TIMEOUT_UNDUH = 180
TTL_KATALOG = 7 * 24 * 3600
MAKS_LAYER = 32
# Batas cuplikan tanpa AOI kecil saja: layanan RBI menolak pagination, jadi satu
# query menarik seluruh layer (puluhan detik untuk ratusan fitur).
CUPLIKAN_FITUR = 1000

_POLA_TAG = re.compile(r"<[^>]+>")

TEKS_ATRIBUSI = (
    "Peta Rupabumi Indonesia — Badan Informasi Geospasial (BIG). Diakses via "
    "geoservices.big.go.id pada %s."
)


def _bersih(teks):
    """Buang tag HTML dari copyrightText/accessInformation server BIG."""
    return _POLA_TAG.sub("", str(teks or "")).strip()


def _judul(nama):
    akhir = str(nama or "").split("/")[-1]
    return akhir.replace("_", " ").strip().title() or str(nama)


def _epsg(spatial_reference):
    """Auth ID EPSG dari ``spatialReference``, atau ``None`` kalau bukan EPSG.

    Hanya kode EPSG yang diterima. WKID gaya ESRI (mis. 102100) sengaja
    ditolak supaya CRS hasil tidak salah label; adapter lalu meminta server
    mengembalikan geometri dalam EPSG:4326.
    """
    if not isinstance(spatial_reference, dict):
        return None
    from qgis.core import QgsCoordinateReferenceSystem

    for kunci in ("latestWkid", "wkid"):
        try:
            kode = int(spatial_reference.get(kunci))
        except (TypeError, ValueError):
            continue
        authid = "EPSG:%d" % kode
        if kode > 0 and QgsCoordinateReferenceSystem(authid).isValid():
            return authid
    return None


class Adapter(BaseAdapter):
    """RBI tematik BIG lewat MapServer ArcGIS REST."""

    nama = "big_rbi"
    label = "BIG — RBI Tematik"
    tipe_hasil = "vektor"
    PEMILIK = "Badan Informasi Geospasial (BIG)"
    SUFIKS = "[BIG]"

    # -- katalog -----------------------------------------------------------
    def _json(self, url, params=None):
        # Tanpa f=json ArcGIS membalas halaman HTML, bukan JSON.
        if params is None:
            params = {"f": "json"}
        kunci = "katalog:%s" % url
        if self.cache is not None:
            simpanan = self.cache.ambil(kunci)
            if isinstance(simpanan, dict):
                return simpanan
        data = self.http.ambil_json(url, params=params, timeout=TIMEOUT_KATALOG)
        if not isinstance(data, dict) or data.get("error"):
            raise DataTidakValid("Balasan katalog ArcGIS tidak dikenali: %s" % url)
        if self.cache is not None:
            self.cache.simpan(kunci, data, ttl_detik=TTL_KATALOG)
        return data

    def cek(self):
        akar = self._json(self.url_dasar, params={"f": "json"})
        folder = [str(f) for f in (akar.get("folders") or [])]
        return {
            "status": "ok",
            "pesan": "%d folder tema terbaca." % len(folder),
            "versi": str(akar.get("currentVersion") or ""),
            "tipe": self.nama,
        }

    def _layanan(self, folder):
        data = self._json("%s/%s" % (self.url_dasar, folder), params={"f": "json"})
        return [
            str(service.get("name"))
            for service in (data.get("services") or [])
            if str(service.get("type") or "").lower().startswith("mapserver")
            and service.get("name")
        ]

    def cari(self, kata="", bbox=None, tema=None):
        """Daftar service RBI; ``bbox`` tidak dipakai karena filter AOI terjadi saat unduh."""
        kata = (kata or "").strip().lower()
        akar = self._json(self.url_dasar, params={"f": "json"})
        hasil = []
        gagal = 0
        for folder in akar.get("folders") or []:
            if tema and str(folder) != str(tema):
                continue
            try:
                daftar = self._layanan(folder)
            except Exception as exc:
                # Uji jaringan 2026-12-04: sebagian folder (mis. DATABASE)
                # membalas selain JSON; satu folder rusak tidak boleh
                # mengosongkan seluruh katalog.
                gagal += 1
                LOG.warning("Folder katalog %s dilewati: %s", folder, exc)
                continue
            for nama in daftar:
                judul = _judul(nama)
                if kata and kata not in judul.lower() and kata not in nama.lower():
                    continue
                hasil.append(
                    item(
                        id="rbi:%s" % nama,
                        judul=judul,
                        tipe="vektor",
                        tema=str(folder),
                        lisensi=self.lisensi_portal or None,
                        bisa_unduh=True,
                    )
                )
        if gagal and not hasil:
            raise DataTidakValid(
                "Tidak ada folder katalog RBI yang bisa dibaca (%d gagal)." % gagal
            )
        hasil.sort(key=lambda entri: entri["judul"])
        return hasil

    # -- muat di QGIS -------------------------------------------------------
    def _nama_layanan(self, entri):
        return str((entri or {}).get("id") or "").split(":", 1)[-1]

    def _url_layanan(self, nama):
        return "%s/%s/MapServer" % (self.url_dasar, nama)

    @staticmethod
    def _layer_pertama(info):
        for layer in info.get("layers") or []:
            if layer.get("id") is not None:
                return str(layer["id"])
        return "0"

    def muat(self, entri):
        nama = self._nama_layanan(entri)
        if not nama:
            raise DataTidakValid("Item katalog tidak memuat nama layanan RBI.")
        return None  # hindari pemblokiran UI: ambil data di thread pekerja

    def siapkan_muat(self, entri):
        """(thread pekerja) ambil cuplikan fitur layer pertama, tanpa objek QGIS."""
        nama = self._nama_layanan(entri)
        if not nama:
            raise DataTidakValid("Item katalog tidak memuat nama layanan RBI.")
        url = self._url_layanan(nama)
        info = self._json(url)
        judul = entri.get("judul") or nama
        id_layer = self._layer_pertama(info)

        jumlah = self._jumlah_fitur(url, id_layer)
        if jumlah is None or jumlah > CUPLIKAN_FITUR:
            raise KesalahanPlugin(
                "QGIS ini tidak bisa memuat layanan ArcGIS sebagai layer, dan %s "
                "punya %s fitur — terlalu besar untuk dimuat sebagai cuplikan. "
                "Pakai tombol Unduh untuk mengambil dataset."
                % (judul, "%d" % jumlah if jumlah is not None else "banyak")
            )
        data = self._query_semua(url, id_layer)
        if not data.get("features"):
            raise KesalahanPlugin(
                "Layanan %s tidak bisa dimuat sebagai layer dan tidak punya fitur "
                "untuk dijadikan cuplikan." % judul
            )
        return {"judul": judul, "data": data}

    def pasang_muat(self, entri, bahan):
        """(thread UI) bangun layer memori dari cuplikan, lalu pasang ke proyek."""
        judul = (bahan or {}).get("judul") or entri.get("judul") or ""
        layer = geopackage.layer_memori(
            (bahan or {}).get("data") or {},
            "%s %s (cuplikan)" % (judul, self.SUFIKS),
        )
        if layer.featureCount() <= 0:
            raise KesalahanPlugin("Cuplikan %s tidak menghasilkan fitur." % judul)
        self.terapkan_metadata(
            layer, entri, entri.get("lisensi") or "Tidak dinyatakan"
        )
        QgsProject.instance().addMapLayer(layer)
        return layer.id()

    # -- unduh --------------------------------------------------------------
    def dukung_unduh(self):
        return True

    def _baca_query(self, jawab, id_layer, target):
        if not jawab.ok:
            raise KesalahanHttp(
                jawab.kode_status,
                "Query layer %s ditolak server (HTTP %s)."
                % (id_layer, jawab.kode_status),
                url=target,
            )
        data = jawab.json()
        if not isinstance(data, dict):
            raise DataTidakValid("Balasan query bukan objek GeoJSON.")
        if data.get("error"):
            galat = data["error"]
            pesan = galat.get("message") if isinstance(galat, dict) else str(galat)
            raise DataTidakValid("Server menolak query: %s" % (pesan or galat))
        return data

    def _query(self, url, id_layer, bbox, out_sr):
        params = {
            "f": "geojson",
            "where": "1=1",
            "geometry": "%.6f,%.6f,%.6f,%.6f" % tuple(bbox),
            "geometryType": "esriGeometryEnvelope",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "*",
            "returnGeometry": "true",
        }
        if out_sr:
            params["outSR"] = str(out_sr)
        target = "%s/%s/query" % (url, id_layer)
        jawab = self.http.ambil(target, params=params, timeout=TIMEOUT_UNDUH)
        return self._baca_query(jawab, id_layer, target)

    def _jumlah_fitur(self, url, id_layer):
        target = "%s/%s/query" % (url, id_layer)
        jawab = self.http.ambil(
            target,
            params={"f": "json", "where": "1=1", "returnCountOnly": "true"},
            timeout=TIMEOUT_KATALOG,
        )
        return self._baca_query(jawab, id_layer, target).get("count")

    def _query_semua(self, url, id_layer, batas=CUPLIKAN_FITUR, out_sr="4326"):
        # ``resultRecordCount`` menuntut pagination; layanan RBI menolaknya
        # ("Pagination is not supported"), jadi batas dipotong di sisi klien.
        # Geometri disederhanakan supaya layanan nasional tidak menggantung.
        params = {
            "f": "geojson",
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            "maxAllowableOffset": "0.005",
        }
        if out_sr:
            params["outSR"] = str(out_sr)
        target = "%s/%s/query" % (url, id_layer)
        jawab = self.http.ambil(target, params=params, timeout=TIMEOUT_UNDUH)
        data = self._baca_query(jawab, id_layer, target)
        fitur = data.get("features") or []
        if len(fitur) > batas:
            data = dict(data, features=fitur[:batas])
            data["exceededTransferLimit"] = True
        return data

    def _atribusi(self, info, entri):
        hak = _bersih(info.get("copyrightText"))
        lisensi = str(entri.get("lisensi") or "").strip()
        if not lisensi:
            lisensi = hak or "Tidak dinyatakan"
        if hak and hak.lower() not in ("none", "null"):
            teks = (
                "%s. Diakses via geoservices.big.go.id pada %s."
                % (hak, time.strftime("%Y-%m-%d"))
            )
        else:
            teks = TEKS_ATRIBUSI % time.strftime("%Y-%m-%d")
        return lisensi, teks

    def unduh(self, entri, aoi, tujuan, progres=None):
        nama = self._nama_layanan(entri)
        if not nama:
            raise DataTidakValid("Item katalog tidak memuat nama layanan RBI.")
        url = self._url_layanan(nama)
        info = self._json(url)

        crs = _epsg(info.get("spatialReference"))
        out_sr = None if crs else 4326
        semua_layer = [
            str(layer.get("id"))
            for layer in (info.get("layers") or [])
            if layer.get("id") is not None
        ] or ["0"]
        dipakai = semua_layer[:MAKS_LAYER]

        fitur = []
        for posisi, id_layer in enumerate(dipakai):
            lapor(
                progres,
                posisi / float(len(dipakai)),
                "query layer %s (%d/%d)" % (id_layer, posisi + 1, len(dipakai)),
            )
            if aoi is None:
                data = self._query_semua(url, id_layer, out_sr=out_sr)
            else:
                data = self._query(url, id_layer, aoi.bbox(), out_sr)
            fitur.extend(data.get("features") or [])
        if not fitur:
            raise DataTidakValid(
                "Tidak ada fitur untuk disimpan%s."
                % (" pada AOI ini" if aoi is not None else "")
            )

        lapor(progres, 0.9, "menulis GeoPackage")
        lisensi, atribusi = self._atribusi(info, entri)
        batasan = _bersih(info.get("accessInformation"))
        if len(semua_layer) > len(dipakai):
            catatan = "layer %d pertama dari %d" % (len(dipakai), len(semua_layer))
            batasan = ("%s; %s" % (batasan, catatan)).strip("; ")

        meta = {
            "sumber_judul": entri.get("judul") or nama,
            "sumber_pemilik": self.PEMILIK,
            "portal_id": self.portal_id,
            "sumber_url": url,
            "atribusi_teks": atribusi,
            "lisensi": lisensi,
            "lisensi_url": "",
            "batasan": batasan,
            "waktu_unduh": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "aoi_wkt": aoi.wkt if aoi is not None else "",
            "modifikasi": (
                "disaring AOI (envelope), %s"
                % ("CRS asli sumber" if crs else "diproyeksikan ulang ke EPSG:4326")
                if aoi is not None
                else "seluruh layanan tanpa saringan AOI, %s"
                % ("CRS asli sumber" if crs else "diproyeksikan ulang ke EPSG:4326")
            ),
        }
        hasil = geopackage.tulis_vektor(
            {"type": "FeatureCollection", "features": fitur},
            tujuan,
            geopackage.nama_layer_aman(entri.get("judul") or nama, cadangan="rbi"),
            crs=crs or "EPSG:4326",
            aoi=aoi,
            meta=meta,
        )
        lapor(progres, 1.0, "%d fitur tersimpan" % hasil["jumlah_fitur"])
        return hasil["path"]
