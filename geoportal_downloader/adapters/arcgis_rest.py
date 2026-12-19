"""Adapter ArcGIS REST daerah (ArcGIS Enterprise / Hub ``/rest/services``).

Mengenumerasi akar REST -> folder -> service (MapServer / FeatureServer) ->
leaf layer (melewati ``Group Layer`` yang tidak memiliki geometri), lalu
memeriksa ``supportedQueryFormats`` dan ``capabilities`` supaya ``bisa_unduh``
jujur menyatakan apakah query GeoJSON tersedia.
"""

import logging
import time

from qgis.core import QgsProject, QgsVectorLayer

from ..core import geopackage
from ..core.adapter import BaseAdapter, item, lapor
from ..core.errors import (
    DataTidakValid,
    KesalahanHttp,
    KesalahanJaringan,
    KesalahanPlugin,
)
from . import _arcgis

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TIMEOUT_UNDUH = 180
TTL_KATALOG = 7 * 24 * 3600
MAKS_LAYANAN_PERIKSA = 40
MAKS_HASIL = 200
CUPLIKAN_FITUR = 1000
BATCH_QUERY = 1000
MAKS_FITUR = 50000

AKAR_KANDIDAT = ("rest/services", "server/rest/services", "arcgis/rest/services")
FOLDER_SISTEM = {"system", "utilities"}


class Adapter(BaseAdapter):
    """ArcGIS Enterprise / Hub lewat REST services."""

    nama = "arcgis_rest"
    label = "ArcGIS REST"
    tipe_hasil = "vektor"
    CUPLIKAN_FITUR = CUPLIKAN_FITUR

    def _sufiks(self):
        if self.portal.get("tingkat") in ("kabupaten", "kota", "provinsi"):
            return "[Pemda]"
        return "[ArcGIS]"

    def _pemilik_baku(self):
        wilayah = str(self.portal.get("wilayah") or "").strip()
        if wilayah:
            return "Pemerintah %s" % wilayah
        provinsi = str(self.portal.get("provinsi") or "").strip()
        if provinsi and self.portal.get("tingkat") == "provinsi":
            return "Pemerintah Provinsi %s" % provinsi
        return str(self.portal.get("nama") or self.portal_id or "Sumber ArcGIS")

    def _json(self, url, params=None):
        if params is None:
            params = {"f": "json"}
        auth = self.auth_sesi()
        kunci = "katalog:%s%s" % (url, ":auth" if auth else "")
        if self.cache is not None:
            simpanan = self.cache.ambil(kunci)
            if isinstance(simpanan, dict):
                return simpanan
        kwargs = {"params": params, "timeout": TIMEOUT_KATALOG}
        if auth is not None:
            kwargs["auth"] = auth
        data = self.http.ambil_json(url, **kwargs)
        if not isinstance(data, dict) or data.get("error"):
            raise DataTidakValid("Balasan katalog ArcGIS tidak dikenali: %s" % url)
        if self.cache is not None:
            self.cache.simpan(kunci, data, ttl_detik=TTL_KATALOG)
        return data

    def _akar_rest(self):
        """Temukan root ``.../rest/services`` untuk portal ArcGIS Enterprise/Hub."""
        dasar = self.url_dasar
        if dasar.lower().endswith("/rest/services"):
            return dasar, self._json(dasar)

        kunci_akar = "arcgis_root:%s" % dasar
        if self.cache is not None:
            tersimpan = self.cache.ambil(kunci_akar)
            if isinstance(tersimpan, str) and tersimpan:
                return tersimpan, self._json(tersimpan)

        perlu_login = False
        for jalur in AKAR_KANDIDAT:
            kandidat = "%s/%s" % (dasar, jalur)
            try:
                jawab = self.http.ambil(
                    kandidat, params={"f": "json"}, timeout=TIMEOUT_KATALOG
                )
            except KesalahanJaringan as exc:
                LOG.debug(
                    "Kandidat akar ArcGIS gagal (%s): %s", kandidat, exc
                )
                continue
            if jawab.kode_status in (401, 403):
                perlu_login = True
                continue
            if not jawab.ok:
                continue
            try:
                data = jawab.json()
            except DataTidakValid as exc:
                LOG.debug(
                    "Kandidat akar ArcGIS bukan JSON sah (%s): %s",
                    kandidat,
                    exc,
                )
                continue
            if isinstance(data, dict) and not data.get("error") and any(
                k in data for k in ("services", "folders", "currentVersion")
            ):
                if self.cache is not None:
                    self.cache.simpan(kunci_akar, kandidat, ttl_detik=TTL_KATALOG)
                    self.cache.simpan("katalog:%s" % kandidat, data, ttl_detik=TTL_KATALOG)
                return kandidat, data

        if perlu_login:
            raise KesalahanHttp(
                401, "Portal ArcGIS REST meminta login (HTTP 401/403).", url=dasar
            )
        raise DataTidakValid(
            "Endpoint /rest/services tidak ditemukan pada %s." % dasar
        )

    def cek(self):
        try:
            akar, data = self._akar_rest()
        except KesalahanHttp as exc:
            if exc.kode_status in (401, 403):
                return {
                    "status": "login",
                    "pesan": "Portal ArcGIS meminta login (HTTP %s)." % exc.kode_status,
                    "versi": "",
                    "tipe": self.nama,
                }
            raise
        folder = [
            f for f in (data.get("folders") or []) if str(f).lower() not in FOLDER_SISTEM
        ]
        layanan = data.get("services") or []
        return {
            "status": "ok",
            "pesan": "%d layanan, %d folder tema terbaca (%s)."
            % (len(layanan), len(folder), akar),
            "versi": str(data.get("currentVersion") or ""),
            "tipe": self.nama,
        }

    def _daftar_layanan(self, akar, data_akar, tema=None):
        """Kumpulkan ``(folder, service_name, service_type)`` dari akar dan folder."""
        kandidat = []
        tema_kecil = (tema or "").strip().lower()

        def _tambah_dari(folder_nama, services):
            pilihan = {}
            for svc in services or []:
                if not isinstance(svc, dict):
                    continue
                nama = str(svc.get("name") or "").strip()
                tipe = str(svc.get("type") or "").strip()
                if not nama or tipe not in ("MapServer", "FeatureServer"):
                    continue
                # Jika ada FeatureServer dan MapServer untuk nama sama, utamakan FeatureServer.
                if nama not in pilihan or tipe == "FeatureServer":
                    pilihan[nama] = (folder_nama, nama, tipe)
            kandidat.extend(pilihan.values())

        if not tema_kecil or tema_kecil == "umum":
            _tambah_dari("Umum", data_akar.get("services"))

        for folder in data_akar.get("folders") or []:
            nama_folder = str(folder)
            if nama_folder.lower() in FOLDER_SISTEM:
                continue
            if tema_kecil and nama_folder.lower() != tema_kecil:
                continue
            try:
                isi = self._json("%s/%s" % (akar, nama_folder))
            except Exception as exc:
                LOG.warning("Folder ArcGIS %s dilewati: %s", nama_folder, exc)
                continue
            _tambah_dari(nama_folder, isi.get("services"))

        return kandidat

    def _lisensi(self, info):
        teks = _arcgis.bersih(info.get("licenseInfo"))
        if teks and teks.lower() not in ("none", "null"):
            return teks
        lis_portal = str(self.lisensi_portal or "").strip()
        if lis_portal:
            return lis_portal
        if str(self.portal.get("status") or "").lower() == "login":
            return "tidak diperiksa (perlu login)"
        return "Tidak dinyatakan"

    def _atribusi(self, info, judul, lisensi):
        hak = _arcgis.bersih(info.get("copyrightText"))
        pemilik = hak if (hak and hak.lower() not in ("none", "null")) else self._pemilik_baku()
        nama_portal = str(self.portal.get("nama") or self.portal_id or "ArcGIS")
        return "%s — %s, %s. Lisensi: %s. Diakses %s." % (
            judul,
            pemilik,
            nama_portal,
            lisensi,
            time.strftime("%Y-%m-%d"),
        ), pemilik

    def cari(self, kata="", bbox=None, tema=None):
        akar, data_akar = self._akar_rest()
        kandidat = self._daftar_layanan(akar, data_akar, tema=tema)
        kata_kecil = (kata or "").strip().lower()

        hasil = []
        diperiksa = 0
        for folder, svc_name, svc_type in kandidat:
            if diperiksa >= MAKS_LAYANAN_PERIKSA or len(hasil) >= MAKS_HASIL:
                break
            diperiksa += 1
            url_svc = "%s/%s/%s" % (akar, svc_name, svc_type)
            try:
                info = self._json(url_svc)
            except Exception as exc:
                LOG.debug("Layanan ArcGIS %s dilewati: %s", url_svc, exc)
                continue

            formats = str(info.get("supportedQueryFormats") or "").lower()
            caps = str(info.get("capabilities") or "").lower()
            bisa_unduh = ("geojson" in formats) and ("query" in caps or not caps)
            crs = _arcgis.epsg_dari_sr(info.get("spatialReference"))
            abstrak = _arcgis.bersih(
                info.get("serviceDescription") or info.get("description")
            )
            if abstrak in (".", "-"):
                abstrak = ""
            lisensi = self._lisensi(info)
            batasan = _arcgis.bersih(info.get("accessInformation"))

            lapisan_daun = [
                lyr
                for lyr in (info.get("layers") or [])
                if isinstance(lyr, dict)
                and lyr.get("id") is not None
                and not lyr.get("subLayerIds")
                and str(lyr.get("type") or "").lower() != "group layer"
            ]
            if not lapisan_daun:
                lapisan_daun = [{"id": 0, "name": _arcgis.judul_dari_nama(svc_name)}]

            judul_svc = _arcgis.judul_dari_nama(svc_name)
            banyak = len(lapisan_daun) > 1
            for lyr in lapisan_daun:
                id_lyr = str(lyr["id"])
                nama_lyr = str(lyr.get("name") or id_lyr).strip()
                judul = (
                    "%s — %s" % (judul_svc, nama_lyr)
                    if banyak and nama_lyr.lower() != judul_svc.lower()
                    else (nama_lyr or judul_svc)
                )
                if kata_kecil:
                    gabung = " ".join((judul, abstrak, svc_name, folder)).lower()
                    if kata_kecil not in gabung:
                        continue
                atribusi, pemilik = self._atribusi(info, judul, lisensi)
                hasil.append(
                    item(
                        id="%s/%s:%s" % (svc_name, svc_type, id_lyr),
                        judul=judul,
                        abstrak=abstrak,
                        tipe="vektor",
                        layer_name=id_lyr,
                        crs=crs or "EPSG:4326",
                        lisensi=lisensi,
                        bisa_unduh=bisa_unduh,
                        tema=folder,
                        service_url=url_svc,
                        service_type=svc_type,
                        pemilik=pemilik,
                        batasan=batasan,
                        atribusi_teks=atribusi,
                    )
                )
                if len(hasil) >= MAKS_HASIL:
                    break

        hasil.sort(key=lambda entri: str(entri.get("judul") or "").lower())
        return hasil

    # -- muat ---------------------------------------------------------------
    def muat(self, entri):
        url_svc = str((entri or {}).get("service_url") or "").strip()
        if not url_svc:
            raise DataTidakValid("Item katalog ArcGIS tidak memiliki URL layanan.")
        if not (entri or {}).get("bisa_unduh"):
            raise KesalahanPlugin(
                "Layanan ArcGIS ini tidak mendukung query GeoJSON untuk dimuat."
            )
        return None

    def siapkan_muat(self, entri):
        url_svc = str((entri or {}).get("service_url") or "").strip()
        id_lyr = str((entri or {}).get("layer_name") or "0").strip()
        judul = str((entri or {}).get("judul") or id_lyr)
        target = "%s/%s/query" % (url_svc, id_lyr)

        params_cuplikan = {
            "f": "geojson",
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": "4326",
            "resultOffset": "0",
            "resultRecordCount": str(self.CUPLIKAN_FITUR),
        }
        try:
            jawab = self.http.ambil(target, params=params_cuplikan, timeout=TIMEOUT_UNDUH)
            data = _arcgis.baca_query(jawab, id_lyr, target)
        except DataTidakValid:
            hitung = self.http.ambil(
                target,
                params={"f": "json", "where": "1=1", "returnCountOnly": "true"},
                timeout=TIMEOUT_KATALOG,
            )
            jumlah = _arcgis.baca_query(hitung, id_lyr, target).get("count")
            if jumlah is not None and int(jumlah) > self.CUPLIKAN_FITUR:
                raise KesalahanPlugin(
                    "QGIS ini tidak bisa memuat layanan ArcGIS sebagai layer, dan %s "
                    "punya %d fitur — terlalu besar untuk cuplikan. Pakai tombol Unduh "
                    "untuk mengambil dataset." % (judul, int(jumlah))
                )
            params_cuplikan.pop("resultOffset", None)
            params_cuplikan.pop("resultRecordCount", None)
            jawab = self.http.ambil(target, params=params_cuplikan, timeout=TIMEOUT_UNDUH)
            data = _arcgis.baca_query(jawab, id_lyr, target)

        fitur = data.get("features") or []
        if not fitur:
            raise KesalahanPlugin("Layanan %s tidak punya fitur untuk dimuat." % judul)
        if len(fitur) > self.CUPLIKAN_FITUR:
            data = dict(data, features=fitur[: self.CUPLIKAN_FITUR])
        return {"judul": judul, "data": data, "url_svc": url_svc}

    def pasang_muat(self, entri, bahan):
        judul = (bahan or {}).get("judul") or (entri or {}).get("judul") or ""
        layer = geopackage.layer_memori(
            (bahan or {}).get("data") or {},
            "%s %s (cuplikan)" % (judul, self._sufiks()),
        )
        if layer.featureCount() <= 0:
            raise KesalahanPlugin("Cuplikan %s tidak menghasilkan fitur." % judul)
        self.terapkan_metadata(
            layer,
            entri,
            str((entri or {}).get("lisensi") or "Tidak dinyatakan"),
            batasan=str((entri or {}).get("batasan") or ""),
            atribusi=str((entri or {}).get("atribusi_teks") or ""),
            url_layanan=str((bahan or {}).get("url_svc") or ""),
        )
        QgsProject.instance().addMapLayer(layer)
        return layer.id()

    # -- unduh --------------------------------------------------------------
    def dukung_unduh(self):
        return True

    def _query_halaman(self, url_svc, id_lyr, bbox, out_sr, offset=0, pakai_paging=True):
        target = "%s/%s/query" % (url_svc, id_lyr)
        params = {
            "f": "geojson",
            "where": "1=1",
            "outFields": "*",
            "returnGeometry": "true",
        }
        if bbox is not None:
            params.update(
                {
                    "geometry": "%.6f,%.6f,%.6f,%.6f" % tuple(bbox),
                    "geometryType": "esriGeometryEnvelope",
                    "inSR": "4326",
                    "spatialRel": "esriSpatialRelIntersects",
                }
            )
        if out_sr:
            params["outSR"] = str(out_sr)
        if pakai_paging:
            params["resultOffset"] = str(offset)
            params["resultRecordCount"] = str(BATCH_QUERY)
        kwargs = {"params": params, "timeout": TIMEOUT_UNDUH}
        auth = self.auth_sesi()
        if auth is not None:
            kwargs["auth"] = auth
        jawab = self.http.ambil(target, **kwargs)
        return _arcgis.baca_query(jawab, id_lyr, target)

    def unduh(self, entri, aoi, tujuan, progres=None):
        if not (entri or {}).get("bisa_unduh"):
            raise KesalahanPlugin(
                "Layanan ArcGIS ini tidak mendukung query GeoJSON."
            )
        url_svc = str((entri or {}).get("service_url") or "").strip()
        id_lyr = str((entri or {}).get("layer_name") or "0").strip()
        if not url_svc:
            raise DataTidakValid("Item katalog ArcGIS tidak memiliki URL layanan.")

        info = self._json(url_svc)
        crs = _arcgis.epsg_dari_sr(info.get("spatialReference"))
        out_sr = None if crs else 4326
        bbox = aoi.bbox() if aoi is not None else None

        semua_fitur = []
        offset = 0
        while len(semua_fitur) < MAKS_FITUR:
            lapor(
                progres,
                min(0.8, 0.1 + 0.7 * (offset / float(MAKS_FITUR))),
                "mengunduh fitur ArcGIS (%d…)" % offset,
            )
            try:
                data = self._query_halaman(url_svc, id_lyr, bbox, out_sr, offset, True)
            except DataTidakValid:
                if offset == 0:
                    data = self._query_halaman(
                        url_svc, id_lyr, bbox, out_sr, 0, False
                    )
                    semua_fitur.extend(data.get("features") or [])
                    break
                raise
            fitur = data.get("features") or []
            if not fitur:
                break
            semua_fitur.extend(fitur)
            if not data.get("exceededTransferLimit") or len(fitur) < BATCH_QUERY:
                break
            offset += len(fitur)

        if not semua_fitur:
            raise DataTidakValid(
                "Tidak ada fitur untuk disimpan%s."
                % (" pada AOI ini" if aoi is not None else "")
            )

        lapor(
            progres,
            0.9,
            "memotong ke AOI dan menulis GeoPackage"
            if aoi is not None
            else "menulis GeoPackage",
        )
        judul = str((entri or {}).get("judul") or id_lyr)
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        atribusi = str((entri or {}).get("atribusi_teks") or "")
        pemilik = str((entri or {}).get("pemilik") or self._pemilik_baku())
        meta = {
            "sumber_judul": judul,
            "sumber_pemilik": pemilik,
            "portal_id": self.portal_id,
            "sumber_url": "%s/%s" % (url_svc, id_lyr),
            "atribusi_teks": atribusi,
            "lisensi": lisensi,
            "lisensi_url": "",
            "batasan": str((entri or {}).get("batasan") or ""),
            "waktu_unduh": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "aoi_wkt": aoi.wkt if aoi is not None else "",
            "modifikasi": (
                "dipotong AOI, %s" % (
                    "CRS asli sumber" if crs else "diproyeksikan ulang ke EPSG:4326"
                )
                if aoi is not None
                else "tanpa pemotongan AOI, %s"
                % ("CRS asli sumber" if crs else "diproyeksikan ulang ke EPSG:4326")
            ),
        }
        hasil = geopackage.tulis_vektor(
            {"type": "FeatureCollection", "features": semua_fitur},
            tujuan,
            geopackage.nama_layer_aman(judul, cadangan="arcgis"),
            crs=crs or "EPSG:4326",
            meta=meta,
            aoi=aoi,
        )
        lapor(progres, 1.0, "%d fitur tersimpan" % hasil["jumlah_fitur"])
        return hasil["path"]
