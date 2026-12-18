"""Kontrak ``BaseAdapter`` dan registry tipe adapter.

Adapter adalah satu-satunya modul yang bicara protokol layanan. Tiap modul di
``adapters/`` wajib mengekspos kelas bernama ``Adapter`` yang mewarisi
``BaseAdapter``. Nama modul dipetakan dari field ``tipe`` portal, bukan dari
domain, sehingga menambah portal baru cukup mengubah data di ``portals.json``.

Modul adapter diimpor secara lambat: pada fase 2 belum ada satu pun adapter,
dan plugin harus tetap jalan (dropdown portal, deteksi, tambah portal) sambil
mengatakan terus terang bahwa katalog untuk tipe tersebut belum tersedia.
"""

import importlib
import logging
from urllib.parse import urlsplit

from . import http as modul_http
from .errors import DataTidakValid, KesalahanPlugin, KonfigurasiTidakValid

LOG = logging.getLogger(__name__)

# tipe portal -> nama modul di paket adapters/
MODUL = {
    "big_rbi": "big_rbi",
    "big_demnas": "big_demnas",
    "geonode": "geonode",
    "arcgis_rest": "arcgis_rest",
    "ogc_generic": "ogc_generic",
    "inageoportal": "inageoportal",
}

# Kunci yang selalu ada pada item hasil cari(), supaya UI tidak perlu menebak.
KUNCI_ITEM = (
    "id",
    "judul",
    "abstrak",
    "tipe",
    "layer_name",
    "crs",
    "skala",
    "tahun",
    "lisensi",
    "bisa_unduh",
    "tema",
)

_KELAS = {}
_TIDAK_ADA = set()


def daftar_tipe():
    """Tipe adapter yang dikenal skema (belum tentu sudah diimplementasikan)."""
    return sorted(MODUL)


def item(**keterangan):
    """Buat satu item katalog dengan semua kunci kontrak terisi."""
    hasil = dict.fromkeys(KUNCI_ITEM)
    hasil["bisa_unduh"] = False
    for kunci, nilai in keterangan.items():
        if nilai is not None:
            hasil[kunci] = nilai
    return hasil


def _akar_paket():
    return (__package__ or "geoportal_downloader.core").split(".")[0]


def kelas_adapter(tipe):
    """Kelas adapter untuk ``tipe``, atau ``None`` kalau modulnya belum ada."""
    tipe = (tipe or "").strip()
    if not tipe:
        return None
    if tipe in _KELAS:
        return _KELAS[tipe]
    if tipe in _TIDAK_ADA:
        return None
    modul = MODUL.get(tipe)
    if not modul:
        _TIDAK_ADA.add(tipe)
        return None
    try:
        mod = importlib.import_module("%s.adapters.%s" % (_akar_paket(), modul))
        kelas = getattr(mod, "Adapter")
    except (ImportError, AttributeError):
        LOG.debug("Adapter '%s' belum tersedia", tipe)
        _TIDAK_ADA.add(tipe)
        return None
    _KELAS[tipe] = kelas
    return kelas


def adapter_tersedia(tipe):
    return kelas_adapter(tipe) is not None


def adapter_untuk(tipe, portal, http=None, cache=None):
    """Bangun instance adapter; ``None`` kalau tipe belum punya implementasi."""
    kelas = kelas_adapter(tipe)
    if kelas is None:
        return None
    return kelas(portal or {}, http, cache)


def lapor(progres, bagian, pesan=""):
    """Panggil callback progres kalau pemanggil menyediakannya (boleh ``None``)."""
    if progres is None:
        return
    try:
        progres(float(bagian), str(pesan or ""))
    except Exception:  # progres tidak boleh menggagalkan unduhan
        LOG.debug("Callback progres gagal", exc_info=True)


class BaseAdapter:
    """Kontrak semua adapter.

    ``cek()``  -> {status: 'ok'|'login'|'timeout'|'gagal', pesan, versi}
    ``cari()`` -> daftar item dengan kunci :data:`KUNCI_ITEM`
    ``muat()`` -> id layer QGIS yang ditambahkan
    ``unduh()``-> path berkas hasil (GPKG/GeoTIFF)

    ``bisa_unduh`` pada setiap item wajib jujur. Kalau WFS/WCS tidak tersedia,
    nilainya ``False`` dan UI hanya menampilkan tombol Muat.
    """

    nama = ""
    label = ""
    tipe_hasil = "vektor"  # "vektor" | "raster" | "keduanya"

    def __init__(self, portal, http=None, cache=None):
        self.portal = dict(portal or {})
        self.http = http if http is not None else modul_http.HttpClient()
        self.cache = cache

    # -- identitas ---------------------------------------------------------
    @property
    def portal_id(self):
        return str(self.portal.get("id") or "")

    @property
    def lisensi_portal(self):
        return str(self.portal.get("lisensi") or "")

    @property
    def url_dasar(self):
        url = str(self.portal.get("url") or "").strip()
        if not url:
            raise DataTidakValid("Portal '%s' tidak punya URL." % self.portal_id)
        bagian = urlsplit(url)
        if bagian.scheme not in ("http", "https") or not bagian.netloc:
            raise KonfigurasiTidakValid(
                "URL portal harus diawali http:// atau https:// dan berisi domain."
            )
        return url.rstrip("/")

    # -- kontrak -----------------------------------------------------------
    def cek(self):
        """Kembalikan status layanan portal ini."""
        raise KesalahanPlugin(
            "Adapter '%s' belum mengimplementasikan cek()." % (self.nama or self.portal_id)
        )

    def cari(self, kata="", bbox=None, tema=None):
        """Telusuri katalog. Selalu kembalikan list, boleh kosong."""
        return []

    def muat(self, item):
        """Tambah layer ke QGIS dan kembalikan id layer.

        Kembalikan ``None`` kalau layer butuh data server yang lambat: panel
        lalu menjalankan :meth:`siapkan_muat` di thread pekerja dan
        :meth:`pasang_muat` di thread UI, supaya jendela QGIS tidak membeku.
        """
        raise KesalahanPlugin("Adapter ini belum bisa memuat layer ke QGIS.")

    def siapkan_muat(self, item):
        """Ambil bahan :meth:`muat` dari server; berjalan di thread pekerja.

        Tidak boleh membuat atau menyentuh objek QGIS (layer, proyek).
        """
        raise KesalahanPlugin(
            "Adapter '%s' tidak memakai pemuatan dua tahap." % (self.nama or self.portal_id)
        )

    def pasang_muat(self, item, bahan):
        """Bangun layer dari ``bahan`` hasil :meth:`siapkan_muat` (thread UI)."""
        raise KesalahanPlugin(
            "Adapter '%s' tidak memakai pemuatan dua tahap." % (self.nama or self.portal_id)
        )

    def unduh(self, item, aoi, tujuan, progres=None):
        """Tulis hasil ke GPKG/GeoTIFF dan kembalikan path-nya."""
        raise KesalahanPlugin("Adapter ini belum menyediakan unduhan.")

    def dukung_unduh(self):
        """True kalau adapter punya jalur unduh sama sekali."""
        return False

    def tawarkan_aoi(self, entri=None):
        """True kalau UI perlu menawarkan pilihan AOI opsional saat unduh."""
        return False

    # -- sesi login (QGIS Auth Manager) ------------------------------------
    def authcfg_id(self):
        """ID konfigurasi QGIS Auth untuk portal ini, atau ``""``."""
        from .auth import ambil_authcfg

        return ambil_authcfg(self.portal_id, cache=self.cache)

    def punya_sesi(self):
        return bool(self.authcfg_id())

    def auth_sesi(self):
        """Pasangan ``(username, password)`` dari QGIS Auth, atau ``None``."""
        from .auth import kredensial_untuk

        if not self.authcfg_id():
            return None
        return kredensial_untuk(self.portal_id, cache=self.cache)

    # -- bantuan bersama ---------------------------------------------------
    def terapkan_metadata(
        self,
        layer,
        item,
        lisensi,
        lisensi_url="",
        batasan="",
        atribusi="",
        url_layanan="",
    ):
        """Tempel metadata sumber ke layer QGIS (bagian 10 rencana).

        Impor QGIS ditunda supaya ``core.adapter`` tetap bisa diuji tanpa QGIS.
        """
        import time

        judul = str(item.get("judul") or "")
        sumber = str(item.get("layer_name") or item.get("id") or "")
        hak = lisensi or "Tidak dinyatakan"
        hak_teks = "%s (%s)" % (hak, lisensi_url) if lisensi_url else hak
        sumber_teks = atribusi or hak

        bagian_abstrak = []
        abstrak_item = str(item.get("abstrak") or "").strip()
        if abstrak_item:
            bagian_abstrak.append(abstrak_item)
        elif judul:
            bagian_abstrak.append(judul)
        bagian_abstrak.append("Sumber: %s" % sumber_teks)
        if batasan:
            bagian_abstrak.append("Batasan: %s" % batasan)

        metadata = layer.metadata()
        metadata.setTitle(judul)
        metadata.setIdentifier(
            "%s:%s" % (url_layanan or self.portal_id, sumber)
        )
        metadata.setAbstract("\n".join(bagian_abstrak))
        metadata.setRights([hak_teks])
        metadata.setKeywords(
            {
                "sumber": [str(self.portal.get("nama") or self.portal_id)],
                "lisensi": [hak],
                "tanggal_unduh": [time.strftime("%Y-%m-%d")],
            }
        )
        if lisensi_url:
            metadata.setLicenses([lisensi_url])
        if hasattr(metadata, "setHistory"):
            metadata.setHistory(
                [
                    "Diakses via Geoportal Downloader pada %s"
                    % time.strftime("%Y-%m-%dT%H:%M:%S")
                ]
            )
        layer.setMetadata(metadata)

        tautan = str(item.get("detail_url") or url_layanan or "").strip()
        props = layer.serverProperties() if hasattr(layer, "serverProperties") else None
        if atribusi:
            if props is not None and hasattr(props, "setAttribution"):
                props.setAttribution(str(atribusi))
            elif hasattr(layer, "setAttribution"):
                layer.setAttribution(str(atribusi))
        if tautan:
            if props is not None and hasattr(props, "setAttributionUrl"):
                props.setAttributionUrl(tautan)
            elif hasattr(layer, "setAttributionUrl"):
                layer.setAttributionUrl(tautan)
