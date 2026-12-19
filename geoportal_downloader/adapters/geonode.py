"""Adapter GeoNode / Palapa (ATLAS ATR/BPN + simpul ``*.ina-sdi.or.id``).

Katalog dibaca dari ``/api/v2/datasets``; layer dimuat via WMS GeoServer
(``OGC:WMS``), dan unduhan vektor menggunakan WFS ``GetFeature``
(``outputFormat=application/json``) dalam CRS asli layanan bila EPSG-nya
dikenal, lalu dipotong sesuai poligon AOI ke GeoPackage.

Kejujuran ``bisa_unduh``: GeoNode sering mematikan WFS per layer atau per
layanan sementara WMS tetap hidup. Adapter memeriksa tautan ``OGC:WFS``
pada metadata dataset sekaligus daftar ``FeatureType`` dari WFS
``GetCapabilities``; jika salah satunya tidak tersedia, ``bisa_unduh=False``
dan UI hanya menampilkan tombol Muat.
"""

import html
import logging
import re
import time

from ..core.adapter import BaseAdapter, item
from ..core.errors import DataTidakValid, KesalahanHttp
from . import _ogc

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
PAGE_SIZE = 50
MAKS_HALAMAN = 4

_POLA_TAG = re.compile(r"<[^>]+>")
_POLA_TAHUN = re.compile(r"\b(19\d{2}|20\d{2})\b")
_LISENSI_KOSONG = {"", "none", "null", "not_specified", "not specified"}
_URL_CC = {
    "cc-by": "https://creativecommons.org/licenses/by/4.0/",
    "cc-by-4.0": "https://creativecommons.org/licenses/by/4.0/",
    "cc by 4.0": "https://creativecommons.org/licenses/by/4.0/",
    "cc-by-sa": "https://creativecommons.org/licenses/by-sa/4.0/",
    "cc-by-sa-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "cc by-sa 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
}


def _bersih(teks):
    """Buang tag HTML dan rapikan spasi dari abstrak/batasan GeoNode."""
    if teks is None:
        return ""
    bersih = _POLA_TAG.sub(" ", html.unescape(str(teks)))
    return re.sub(r"\s+", " ", bersih).strip()


def _teks_tahun(ds):
    for kunci in ("date", "created", "last_updated"):
        cocok = _POLA_TAHUN.search(str(ds.get(kunci) or ""))
        if cocok:
            return cocok.group(1)
    return ""


def _tautan_ogc(ds):
    """Ambil URL dasar layanan OGC:WMS dan OGC:WFS dari ``links[]`` dataset."""
    wms = ""
    wfs = ""
    for tautan in ds.get("links") or []:
        if not isinstance(tautan, dict):
            continue
        jenis = str(tautan.get("link_type") or "").upper()
        url = str(tautan.get("url") or "").strip()
        if not url:
            continue
        if jenis == "OGC:WMS" and not wms:
            wms = url.split("?", 1)[0]
        elif jenis == "OGC:WFS" and not wfs:
            wfs = url.split("?", 1)[0]
    return wms, wfs


def _dalam_bbox(ds, bbox):
    """Penyaringan cadangan di sisi klien jika parameter ``extent`` ditolak server."""
    poly = ds.get("ll_bbox_polygon") or ds.get("bbox_polygon")
    if not isinstance(poly, dict):
        return True
    coords = poly.get("coordinates") or []
    xs, ys = [], []
    for cincin in coords:
        if not isinstance(cincin, list):
            continue
        for titik in cincin:
            if isinstance(titik, (list, tuple)) and len(titik) >= 2:
                try:
                    xs.append(float(titik[0]))
                    ys.append(float(titik[1]))
                except (TypeError, ValueError):
                    pass
    if not xs or not ys:
        return True
    minx, miny, maxx, maxy = bbox
    return not (max(xs) < minx or min(xs) > maxx or max(ys) < miny or min(ys) > maxy)


class Adapter(BaseAdapter):
    """GeoNode / Palapa lewat API v2 dan GeoServer WMS/WFS."""

    nama = "geonode"
    label = "GeoNode / Palapa"
    tipe_hasil = "keduanya"

    def _adalah_atlas(self):
        return "atlas" in self.portal_id.lower()

    def _sufiks(self):
        if self._adalah_atlas():
            return "[ATLAS]"
        if self.portal.get("tingkat") in ("kabupaten", "kota", "provinsi"):
            return "[Pemda]"
        return "[GeoNode]"

    def _pemilik_baku(self):
        if self._adalah_atlas():
            return "Kementerian Agraria dan Tata Ruang/Badan Pertanahan Nasional"
        wilayah = str(self.portal.get("wilayah") or "").strip()
        if wilayah:
            return "Pemerintah %s" % wilayah
        provinsi = str(self.portal.get("provinsi") or "").strip()
        if provinsi and self.portal.get("tingkat") == "provinsi":
            return "Pemerintah Provinsi %s" % provinsi
        return str(self.portal.get("nama") or self.portal_id or "Sumber GeoNode")

    # -- katalog & cek -----------------------------------------------------
    def _ambil_datasets(self, params):
        target = "%s/api/v2/datasets" % self.url_dasar
        kwargs = {"params": params, "timeout": TIMEOUT_KATALOG}
        auth = self.auth_sesi()
        if auth is not None:
            kwargs["auth"] = auth
        jawab = self.http.ambil(target, **kwargs)
        if jawab.kode_status in (401, 403):
            raise KesalahanHttp(
                jawab.kode_status,
                "Portal meminta login untuk mengakses katalog (HTTP %s). "
                "Atur sesi lewat tombol Atur login." % jawab.kode_status,
                url=target,
            )
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=target)
        data = jawab.json()
        if not isinstance(data, dict) or "datasets" not in data:
            raise DataTidakValid("Balasan %s tidak berisi daftar 'datasets'." % target)
        return data

    def cek(self):
        target = "%s/api/v2/datasets" % self.url_dasar
        kwargs = {"params": {"page_size": 1}, "timeout": TIMEOUT_KATALOG}
        auth = self.auth_sesi()
        if auth is not None:
            kwargs["auth"] = auth
        jawab = self.http.ambil(target, **kwargs)
        if jawab.kode_status in (401, 403):
            return {
                "status": "login",
                "pesan": "Portal meminta login (HTTP %s)." % jawab.kode_status,
                "versi": "",
                "tipe": self.nama,
            }
        if not jawab.ok:
            raise KesalahanHttp(jawab.kode_status, url=target)
        data = jawab.json()
        if not isinstance(data, dict) or "datasets" not in data:
            raise DataTidakValid("Endpoint %s bukan API GeoNode v2." % target)
        total = data.get("total")
        pesan = (
            "%d dataset terdaftar di katalog GeoNode." % int(total)
            if isinstance(total, int)
            else "Katalog GeoNode merespons."
        )
        return {"status": "ok", "pesan": pesan, "versi": "", "tipe": self.nama}

    def _baca_lisensi(self, ds):
        lis = ds.get("license")
        lisensi = ""
        lisensi_url = ""
        license_id = ""
        if isinstance(lis, dict):
            license_id = str(lis.get("identifier") or "").strip()
            lisensi = str(
                lis.get("title") or lis.get("name") or license_id or ""
            ).strip()
            lisensi_url = str(lis.get("url") or lis.get("license_url") or "").strip()
        elif isinstance(lis, str):
            lisensi = lis.strip()

        if lisensi.lower() in _LISENSI_KOSONG:
            if (
                str(self.portal.get("status") or "").lower() == "login"
                and not self.punya_sesi()
            ):
                return "tidak diperiksa (perlu login)", lisensi_url, license_id
            return "Tidak dinyatakan", lisensi_url, license_id
        if not lisensi_url:
            kunci_cc = (license_id or lisensi).strip().lower()
            lisensi_url = _URL_CC.get(kunci_cc, "")
        return lisensi, lisensi_url, license_id

    def _baca_pemilik(self, ds):
        atribusi = _bersih(ds.get("attribution"))
        if atribusi:
            return atribusi
        pemilik = ds.get("owner")
        if isinstance(pemilik, dict):
            org = str(pemilik.get("organization") or "").strip()
            if org:
                return org
            nama = " ".join(
                bagian
                for bagian in (
                    str(pemilik.get("first_name") or "").strip(),
                    str(pemilik.get("last_name") or "").strip(),
                )
                if bagian
            ).strip()
            if nama:
                return nama
            username = str(pemilik.get("username") or "").strip()
            if username:
                return username
        return self._pemilik_baku()

    def _teks_atribusi(self, judul, pemilik, lisensi):
        tanggal = time.strftime("%Y-%m-%d")
        if self._adalah_atlas():
            return (
                "%s — Kementerian Agraria dan Tata Ruang/Badan Pertanahan Nasional, "
                "ATLAS. Lisensi: %s. Diakses %s." % (judul, lisensi, tanggal)
            )
        nama_portal = str(self.portal.get("nama") or self.portal_id or "GeoNode")
        return "%s — %s, %s. Lisensi: %s. Diakses %s." % (
            judul,
            pemilik,
            nama_portal,
            lisensi,
            tanggal,
        )

    def _ubah_item(self, ds, cache_wfs):
        layer_name = str(ds.get("alternate") or ds.get("name") or "").strip()
        wms_url, wfs_url = _tautan_ogc(ds)
        if not wms_url and layer_name and not ds.get("metadata_only"):
            wms_url = "%s/geoserver/ows" % self.url_dasar
        if ds.get("metadata_only") and not wms_url:
            return None

        subtype = str(ds.get("subtype") or "").strip().lower()
        tipe = (
            "raster"
            if (subtype in ("raster", "mosaic") or ds.get("is_mosaic"))
            else "vektor"
        )
        judul = _bersih(ds.get("title")) or layer_name or str(ds.get("pk") or "Dataset")
        abstrak = _bersih(ds.get("abstract"))
        if abstrak.lower() in ("no abstract provided", "no information provided"):
            abstrak = ""

        kategori = ds.get("category")
        tema = ""
        if isinstance(kategori, dict):
            tema = str(
                kategori.get("gn_description") or kategori.get("identifier") or ""
            ).strip()
        elif isinstance(kategori, str):
            tema = kategori.strip()

        lisensi, lisensi_url, license_id = self._baca_lisensi(ds)
        pemilik = self._baca_pemilik(ds)
        batasan = _bersih(ds.get("constraints_other"))
        skala = ds.get("scale")

        bisa_unduh = False
        if tipe == "vektor" and layer_name and wfs_url:
            if wfs_url not in cache_wfs:
                cache_wfs[wfs_url] = _ogc.layer_wfs_capabilities(
                    self.http,
                    self.cache,
                    wfs_url,
                    timeout=TIMEOUT_KATALOG,
                    auth=self.auth_sesi(),
                )
            daftar_wfs = cache_wfs[wfs_url]
            bisa_unduh = daftar_wfs is not None and _ogc.cocok_layer_wfs(
                layer_name, daftar_wfs
            )

        return item(
            id=str(ds.get("pk") or ds.get("uuid") or layer_name or judul),
            judul=judul,
            abstrak=abstrak,
            tipe=tipe,
            layer_name=layer_name,
            crs=_ogc.epsg_sah(ds.get("srid")) or str(ds.get("srid") or "") or None,
            skala=str(skala) if skala else None,
            tahun=_teks_tahun(ds) or None,
            lisensi=lisensi,
            bisa_unduh=bisa_unduh,
            tema=tema or None,
            wms_url=wms_url,
            wfs_url=wfs_url,
            lisensi_url=lisensi_url,
            license_id=license_id,
            batasan=batasan,
            pemilik=pemilik,
            atribusi_teks=self._teks_atribusi(judul, pemilik, lisensi),
            detail_url=str(ds.get("detail_url") or ""),
        )

    def cari(self, kata="", bbox=None, tema=None):
        kata_bersih = (kata or "").strip()
        kata_kecil = kata_bersih.lower()
        tema_kecil = (tema or "").strip().lower()

        hasil = []
        cache_wfs = {}
        pakai_extent = bbox is not None

        for halaman in range(1, MAKS_HALAMAN + 1):
            params = {"page_size": PAGE_SIZE, "page": halaman}
            if kata_bersih:
                params["search"] = kata_bersih
                params["search_fields"] = ["title", "abstract"]
            if pakai_extent and bbox is not None:
                params["extent"] = "%.6f,%.6f,%.6f,%.6f" % tuple(bbox)

            try:
                data = self._ambil_datasets(params)
            except KesalahanHttp as exc:
                if pakai_extent and exc.kode_status in (400, 500):
                    pakai_extent = False
                    params.pop("extent", None)
                    data = self._ambil_datasets(params)
                else:
                    raise

            datasets = data.get("datasets") or []
            if not isinstance(datasets, list) or not datasets:
                break

            for ds in datasets:
                if not isinstance(ds, dict):
                    continue
                if not pakai_extent and bbox is not None and not _dalam_bbox(ds, bbox):
                    continue
                entri = self._ubah_item(ds, cache_wfs)
                if entri is None:
                    continue
                if tema_kecil and str(entri.get("tema") or "").lower() != tema_kecil:
                    continue
                if kata_kecil:
                    gabung = " ".join(
                        str(entri.get(k) or "") for k in ("judul", "abstrak", "layer_name")
                    ).lower()
                    if kata_kecil not in gabung:
                        continue
                hasil.append(entri)

            links = data.get("links") if isinstance(data.get("links"), dict) else {}
            if not links.get("next"):
                break

        hasil.sort(key=lambda entri: str(entri.get("judul") or "").lower())
        return hasil

    # -- muat & unduh -------------------------------------------------------
    def muat(self, entri):
        layer_name = str((entri or {}).get("layer_name") or "").strip()
        if not layer_name:
            raise DataTidakValid("Item katalog GeoNode tidak memiliki nama layer.")
        return None

    def siapkan_muat(self, entri):
        wms_url = (entri or {}).get("wms_url") or ("%s/geoserver/ows" % self.url_dasar)
        return _ogc.siapkan_wms(
            self.http,
            wms_url,
            (entri or {}).get("layer_name"),
            timeout=TIMEOUT_KATALOG,
            auth=self.auth_sesi(),
        )

    def pasang_muat(self, entri, bahan):
        wms_url = (bahan or {}).get("wms_url") or (entri or {}).get("wms_url") or (
            "%s/geoserver/ows" % self.url_dasar
        )
        judul = str((entri or {}).get("judul") or (entri or {}).get("layer_name") or "")
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        atribusi = str(
            (entri or {}).get("atribusi_teks")
            or self._teks_atribusi(judul, self._pemilik_baku(), lisensi)
        )
        return _ogc.muat_wms(
            self,
            entri,
            wms_url,
            self._sufiks(),
            atribusi=atribusi,
            authcfg=self.authcfg_id(),
        )

    def dukung_unduh(self):
        return True

    def unduh(self, entri, aoi, tujuan, progres=None):
        wfs_url = (entri or {}).get("wfs_url") or ("%s/geoserver/ows" % self.url_dasar)
        judul = str((entri or {}).get("judul") or (entri or {}).get("layer_name") or "")
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        pemilik = str((entri or {}).get("pemilik") or self._pemilik_baku())
        atribusi = str(
            (entri or {}).get("atribusi_teks")
            or self._teks_atribusi(judul, pemilik, lisensi)
        )
        return _ogc.unduh_wfs(
            self.http,
            self.portal_id,
            entri,
            aoi,
            tujuan,
            wfs_url,
            pemilik,
            atribusi,
            cadangan_nama="geonode",
            progres=progres,
            auth=self.auth_sesi(),
        )
