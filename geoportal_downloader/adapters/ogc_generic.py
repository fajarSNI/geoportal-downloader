"""Adapter OGC generik (Geoservis daerah: WMS / WFS / CSW).

Menangani dua bentuk geoportal OGC daerah:

1. Endpoint OWS (baku ``<url>/geoserver/ows``): membaca daftar layer dari WMS
   ``GetCapabilities`` dan mengecek ketersediaan unduhan pada WFS
   ``GetCapabilities``. Jika WFS dimatikan atau membalas ``ExceptionReport``,
   ``bisa_unduh=False`` dan tombol Unduh tetap mati.
2. Endpoint katalog CSW (``<url>/csw``): mengambil record via ``GetRecords``,
   membaca tautan ``OGC:WMS`` / ``OGC:WFS``, lalu memeriksa WFS kalau ada.
"""

import html
import logging
import re
import time

from ..core.adapter import BaseAdapter, item
from ..core.errors import (
    DataTidakValid,
    KesalahanHttp,
    KesalahanJaringan,
    KesalahanPlugin,
)
from . import _ogc

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TTL_KATALOG = 7 * 24 * 3600
CSW_BATCH = 50
MAKS_CSW = 200

_POLA_VERSI = re.compile(
    r"""<[^>]*Capabilities[^>]*?version\s*=\s*["']([0-9]+\.[0-9.]+)["']""", re.IGNORECASE
)
_POLA_TAHUN = re.compile(r"\b(19\d{2}|20\d{2})\b")
_POLA_AKHIR_TAHUN = re.compile(r"[_-](?:19|20)\d{2}$")
_POLA_TAG = re.compile(r"<[^>]+>")
_LISENSI_KOSONG = {
    "",
    "none",
    "null",
    "no conditions apply",
    "no constraints",
    "not_specified",
    "not specified",
}


def _bersih(teks):
    if teks is None:
        return ""
    bersih = _POLA_TAG.sub(" ", html.unescape(str(teks)))
    return re.sub(r"\s+", " ", bersih).strip()


def _versi_xml(teks):
    cocok = _POLA_VERSI.search((teks or "")[:4096])
    return cocok.group(1) if cocok else ""


def _teks_anak(elem, nama):
    for anak in elem:
        if anak.tag.endswith(nama) and anak.text:
            return anak.text.strip()
    return ""


def _iris_bbox(a, b):
    if not a or not b:
        return True
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _bbox_wms_layer(elem):
    for anak in elem:
        if anak.tag.endswith("EX_GeographicBoundingBox"):
            try:
                return (
                    float(_teks_anak(anak, "westBoundLongitude")),
                    float(_teks_anak(anak, "southBoundLatitude")),
                    float(_teks_anak(anak, "eastBoundLongitude")),
                    float(_teks_anak(anak, "northBoundLatitude")),
                )
            except (TypeError, ValueError):
                return None
        if anak.tag.endswith("LatLonBoundingBox"):
            try:
                return (
                    float(anak.attrib["minx"]),
                    float(anak.attrib["miny"]),
                    float(anak.attrib["maxx"]),
                    float(anak.attrib["maxy"]),
                )
            except (KeyError, TypeError, ValueError):
                return None
    return None


def _crs_wms_layer(elem):
    kandidat = []
    for anak in elem:
        if anak.tag.endswith(("CRS", "SRS")) and anak.text:
            sah = _ogc.epsg_sah(anak.text.strip())
            if sah:
                kandidat.append(sah)
    for kode in kandidat:
        if kode != "EPSG:4326":
            return kode
    return kandidat[0] if kandidat else "EPSG:4326"


def _parse_wms_capabilities(xml_teks):
    akar = _ogc.parse_xml_aman(xml_teks)
    lisensi = ""
    pemilik = ""
    for elem in akar.iter():
        if elem.tag.endswith("Service"):
            hak = _bersih(_teks_anak(elem, "AccessConstraints"))
            biaya = _bersih(_teks_anak(elem, "Fees"))
            if hak and hak.lower() not in _LISENSI_KOSONG:
                lisensi = hak
            elif biaya and biaya.lower() not in _LISENSI_KOSONG:
                lisensi = biaya
            for anak in elem:
                if anak.tag.endswith("ContactInformation"):
                    for sub in anak.iter():
                        if sub.tag.endswith("ContactOrganization") and sub.text:
                            pemilik = sub.text.strip()
                            break
            break

    hasil = []
    sudah = set()
    for elem in akar.iter():
        if not elem.tag.endswith("Layer"):
            continue
        name = _teks_anak(elem, "Name")
        if not name or name in sudah:
            continue
        sudah.add(name)
        title = _bersih(_teks_anak(elem, "Title")) or name
        abstract = _bersih(_teks_anak(elem, "Abstract"))
        keywords = []
        for anak in elem:
            if anak.tag.endswith("KeywordList"):
                for kw in anak:
                    if kw.tag.endswith("Keyword") and kw.text:
                        keywords.append(kw.text.strip())
        hasil.append(
            {
                "name": name,
                "title": title,
                "abstract": abstract,
                "tema": keywords[0] if keywords else "",
                "crs": _crs_wms_layer(elem),
                "bbox": _bbox_wms_layer(elem),
            }
        )
    return {"lisensi": lisensi, "pemilik": pemilik, "layers": hasil}


class Adapter(BaseAdapter):
    """Geoservis / OGC generik (WMS + WFS opsional + CSW)."""

    nama = "ogc_generic"
    label = "OGC Generik (WMS/WFS/CSW)"
    tipe_hasil = "keduanya"

    def _sufiks(self):
        if self.portal.get("tingkat") in ("kabupaten", "kota", "provinsi"):
            return "[Pemda]"
        return "[OGC]"

    def _pemilik_baku(self):
        wilayah = str(self.portal.get("wilayah") or "").strip()
        if wilayah:
            return "Pemerintah %s" % wilayah
        provinsi = str(self.portal.get("provinsi") or "").strip()
        if provinsi and self.portal.get("tingkat") == "provinsi":
            return "Pemerintah Provinsi %s" % provinsi
        return str(self.portal.get("nama") or self.portal_id or "Sumber OGC")

    def _kandidat_ows(self):
        dasar = self.url_dasar
        kandidat = []
        kecil = dasar.lower()
        if any(kecil.endswith(akh) for akh in ("/ows", "/wms", "/wfs")):
            kandidat.append(dasar)
        else:
            kandidat.append("%s/geoserver/ows" % dasar)
            kandidat.append("%s/ows" % dasar)
        return kandidat

    def _kandidat_csw(self):
        dasar = self.url_dasar
        if dasar.lower().endswith("/csw"):
            return [dasar]
        return ["%s/csw" % dasar, "%s/catalogue/csw" % dasar]

    def _temukan_layanan(self):
        """Kembalikan ``('wms', url, xml_teks)`` atau ``('csw', url, xml_teks)``."""
        auth = self.auth_sesi()
        perlu_login = False
        for url in self._kandidat_ows():
            try:
                kwargs = {"params": {"service": "WMS", "request": "GetCapabilities"}, "timeout": TIMEOUT_KATALOG}
                if auth is not None:
                    kwargs["auth"] = auth
                jawab = self.http.ambil(url, **kwargs)
            except KesalahanJaringan as exc:
                LOG.debug("Kandidat WMS gagal (%s): %s", url, exc)
                continue
            if jawab.kode_status in (401, 403):
                perlu_login = True
                continue
            if jawab.ok:
                pot = jawab.teks[:20000].lower()
                if "wms_capabilities" in pot or "wmt_ms_capabilities" in pot:
                    return "wms", url, jawab.teks

        for url in self._kandidat_csw():
            try:
                kwargs = {"params": {"service": "CSW", "request": "GetCapabilities"}, "timeout": TIMEOUT_KATALOG}
                if auth is not None:
                    kwargs["auth"] = auth
                jawab = self.http.ambil(url, **kwargs)
            except KesalahanJaringan as exc:
                LOG.debug("Kandidat CSW gagal (%s): %s", url, exc)
                continue
            if jawab.kode_status in (401, 403):
                perlu_login = True
                continue
            if jawab.ok:
                pot = jawab.teks[:20000].lower()
                if "csw" in pot and "capabilities" in pot:
                    return "csw", url, jawab.teks

        if perlu_login:
            raise KesalahanHttp(
                401,
                "Portal OGC meminta login (HTTP 401/403).",
                url=self.url_dasar,
            )
        raise DataTidakValid(
            "Layanan WMS maupun CSW tidak merespons di %s." % self.url_dasar
        )

    def _lisensi_akhir(self, teks):
        bersih = _bersih(teks)
        if bersih and bersih.lower() not in _LISENSI_KOSONG:
            return bersih
        lis_portal = str(self.lisensi_portal or "").strip()
        if lis_portal:
            return lis_portal
        if (
            str(self.portal.get("status") or "").lower() == "login"
            and not self.punya_sesi()
        ):
            return "tidak diperiksa (perlu login)"
        return "Tidak dinyatakan"

    def _atribusi(self, judul, pemilik, lisensi):
        nama_portal = str(self.portal.get("nama") or self.portal_id or "Geoservis")
        return "%s — %s, %s. Lisensi: %s. Diakses %s." % (
            judul,
            pemilik,
            nama_portal,
            lisensi,
            time.strftime("%Y-%m-%d"),
        )

    # -- cek & cari ---------------------------------------------------------
    def cek(self):
        try:
            mode, url, xml_teks = self._temukan_layanan()
        except KesalahanHttp as exc:
            if exc.kode_status in (401, 403):
                return {
                    "status": "login",
                    "pesan": "Portal OGC meminta login (HTTP %s)." % exc.kode_status,
                    "versi": "",
                    "tipe": self.nama,
                }
            raise

        versi = _versi_xml(xml_teks)
        if mode == "wms":
            try:
                info = _parse_wms_capabilities(xml_teks)
                n_layer = len(info["layers"])
            except _ogc.XmlParseError:
                n_layer = 0
            wfs = _ogc.layer_wfs_capabilities(
                self.http,
                self.cache,
                url,
                timeout=TIMEOUT_KATALOG,
                auth=self.auth_sesi(),
            )
            ket_wfs = "WFS aktif" if wfs else "WFS tidak aktif (hanya Muat)"
            return {
                "status": "ok",
                "pesan": "%d layer WMS terbaca · %s." % (n_layer, ket_wfs),
                "versi": versi,
                "tipe": self.nama,
            }
        return {
            "status": "ok",
            "pesan": "Katalog CSW merespons (%s)." % url,
            "versi": versi,
            "tipe": self.nama,
        }

    def _cari_wms(self, url, xml_teks, kata_kecil, bbox, tema_kecil):
        try:
            info = _parse_wms_capabilities(xml_teks)
        except _ogc.XmlParseError as exc:
            raise DataTidakValid("XML WMS GetCapabilities tidak sah.", detail=str(exc))

        wfs_layers = _ogc.layer_wfs_capabilities(
            self.http,
            self.cache,
            url,
            timeout=TIMEOUT_KATALOG,
            auth=self.auth_sesi(),
        )
        lisensi = self._lisensi_akhir(info.get("lisensi"))
        pemilik = info.get("pemilik") or self._pemilik_baku()

        hasil = []
        for lyr in info["layers"]:
            if bbox is not None and not _iris_bbox(lyr.get("bbox"), bbox):
                continue
            tema_item = lyr.get("tema") or ""
            if tema_kecil and tema_item.lower() != tema_kecil:
                continue
            judul = lyr["title"]
            abstrak = lyr["abstract"]
            if kata_kecil:
                gabung = " ".join((judul, abstrak, lyr["name"])).lower()
                if kata_kecil not in gabung:
                    continue
            bisa_unduh = wfs_layers is not None and _ogc.cocok_layer_wfs(
                lyr["name"], wfs_layers
            )
            hasil.append(
                item(
                    id=lyr["name"],
                    judul=judul,
                    abstrak=abstrak,
                    tipe="vektor",
                    layer_name=lyr["name"],
                    crs=lyr["crs"],
                    lisensi=lisensi,
                    bisa_unduh=bisa_unduh,
                    tema=tema_item or None,
                    wms_url=url,
                    wfs_url=url if bisa_unduh else "",
                    pemilik=pemilik,
                    atribusi_teks=self._atribusi(judul, pemilik, lisensi),
                )
            )
        hasil.sort(key=lambda entri: str(entri.get("judul") or "").lower())
        return hasil

    def _daftar_layer_wms_url(self, wms_url, cache_wms):
        dasar = str(wms_url or "").split("?", 1)[0].strip()
        if not dasar:
            return []
        if dasar in cache_wms:
            return cache_wms[dasar]
        kunci = "wms_layers:%s" % dasar
        if self.cache is not None:
            simpanan = self.cache.ambil(kunci)
            if isinstance(simpanan, list):
                cache_wms[dasar] = simpanan
                return simpanan
        try:
            jawab = self.http.ambil(
                dasar,
                params={"service": "WMS", "request": "GetCapabilities"},
                timeout=TIMEOUT_KATALOG,
            )
            if jawab.ok and "capabilities" in jawab.teks[:20000].lower():
                nama = [lyr["name"] for lyr in _parse_wms_capabilities(jawab.teks)["layers"]]
                if self.cache is not None:
                    self.cache.simpan(kunci, nama, ttl_detik=TTL_KATALOG)
                cache_wms[dasar] = nama
                return nama
        except Exception:
            LOG.debug("WMS GetCapabilities untuk CSW gagal (%s)", dasar, exc_info=True)
        cache_wms[dasar] = []
        return []

    @staticmethod
    def _cocokkan_layer_wms(ident, wms_layers):
        """Cocokkan ``dc:identifier`` CSW ke ``Name`` asli di WMS GetCapabilities."""
        if not ident or not wms_layers:
            return ident
        if ident in wms_layers:
            return ident
        peta_pendek = {n.split(":", 1)[-1].lower(): n for n in wms_layers}
        kandidat = [ident, _POLA_AKHIR_TAHUN.sub("", ident)]
        for k in kandidat:
            cocok = peta_pendek.get(k.lower())
            if cocok:
                return cocok
        for pendek, asli in peta_pendek.items():
            if ident.lower().startswith(pendek) or pendek.startswith(kandidat[-1].lower()):
                return asli
        return ident

    def _cari_csw(self, url, kata_kecil, bbox, tema_kecil):
        hasil = []
        cache_wfs = {}
        cache_wms = {}
        start = 1
        while len(hasil) < MAKS_CSW:
            params = {
                "service": "CSW",
                "version": "2.0.2",
                "request": "GetRecords",
                "resultType": "results",
                "maxRecords": str(CSW_BATCH),
                "startPosition": str(start),
                "outputSchema": "http://www.opengis.net/cat/csw/2.0.2",
                "ElementSetName": "full",
                "typeNames": "csw:Record",
            }
            jawab = self.http.ambil(url, params=params, timeout=TIMEOUT_KATALOG)
            if jawab.kode_status in (401, 403):
                raise KesalahanHttp(
                    jawab.kode_status,
                    "Katalog CSW meminta login (HTTP %s)." % jawab.kode_status,
                    url=url,
                )
            if not jawab.ok:
                raise KesalahanHttp(jawab.kode_status, url=url)
            try:
                akar = _ogc.parse_xml_aman(jawab.teks)
            except _ogc.XmlParseError as exc:
                raise DataTidakValid("Balasan CSW bukan XML yang sah.", detail=str(exc))

            records = [e for e in akar.iter() if e.tag.endswith("Record")]
            if not records:
                break

            for rec in records:
                ident = _teks_anak(rec, "identifier")
                judul = _bersih(_teks_anak(rec, "title")) or ident
                abstrak = _bersih(_teks_anak(rec, "abstract") or _teks_anak(rec, "description"))
                modif = _teks_anak(rec, "modified")
                cocok_th = _POLA_TAHUN.search(modif)
                tahun = cocok_th.group(1) if cocok_th else ""
                hak = _teks_anak(rec, "rights") or _teks_anak(rec, "license")
                lisensi = self._lisensi_akhir(hak)

                subjek = [
                    sub.text.strip()
                    for sub in rec
                    if sub.tag.endswith("subject") and sub.text and sub.text.strip()
                ]
                tema_item = subjek[-1] if subjek else ""

                wms_url = ""
                wfs_url = ""
                for sub in rec:
                    if sub.tag.endswith("references") and sub.text:
                        skema = str(sub.attrib.get("scheme") or "").upper()
                        tautan = sub.text.strip()
                        if "WMS" in skema and not wms_url:
                            wms_url = tautan.split("?", 1)[0]
                        elif "WFS" in skema and not wfs_url:
                            wfs_url = tautan.split("?", 1)[0]

                if tema_kecil and tema_item.lower() != tema_kecil:
                    continue
                if kata_kecil:
                    gabung = " ".join((judul, abstrak, ident)).lower()
                    if kata_kecil not in gabung:
                        continue

                layer_name = ident
                if wms_url and ident:
                    wms_layers = self._daftar_layer_wms_url(wms_url, cache_wms)
                    layer_name = self._cocokkan_layer_wms(ident, wms_layers)
                bisa_unduh = False
                if wfs_url and layer_name:
                    if wfs_url not in cache_wfs:
                        cache_wfs[wfs_url] = _ogc.layer_wfs_capabilities(
                            self.http, self.cache, wfs_url, timeout=TIMEOUT_KATALOG
                        )
                    wfs_layers = cache_wfs[wfs_url]
                    bisa_unduh = wfs_layers is not None and _ogc.cocok_layer_wfs(
                        layer_name, wfs_layers
                    )

                pemilik = self._pemilik_baku()
                hasil.append(
                    item(
                        id=ident or judul,
                        judul=judul,
                        abstrak=abstrak,
                        tipe="vektor",
                        layer_name=layer_name,
                        crs="EPSG:4326",
                        tahun=tahun or None,
                        lisensi=lisensi,
                        bisa_unduh=bisa_unduh,
                        tema=tema_item or None,
                        wms_url=wms_url,
                        wfs_url=wfs_url if bisa_unduh else "",
                        pemilik=pemilik,
                        atribusi_teks=self._atribusi(judul, pemilik, lisensi),
                    )
                )

            next_rec = 0
            for elem in akar.iter():
                if elem.tag.endswith("SearchResults"):
                    try:
                        next_rec = int(elem.attrib.get("nextRecord") or 0)
                    except ValueError:
                        next_rec = 0
                    break
            if next_rec <= start:
                break
            start = next_rec

        hasil.sort(key=lambda entri: str(entri.get("judul") or "").lower())
        return hasil

    def cari(self, kata="", bbox=None, tema=None):
        mode, url, xml_teks = self._temukan_layanan()
        kata_kecil = (kata or "").strip().lower()
        tema_kecil = (tema or "").strip().lower()
        if mode == "wms":
            return self._cari_wms(url, xml_teks, kata_kecil, bbox, tema_kecil)
        return self._cari_csw(url, kata_kecil, bbox, tema_kecil)

    # -- muat & unduh -------------------------------------------------------
    def muat(self, entri):
        wms_url = str((entri or {}).get("wms_url") or "").strip()
        if not wms_url:
            raise KesalahanPlugin(
                "Record katalog ini tidak menyertakan tautan layanan OGC:WMS."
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
        wms_url = str((bahan or {}).get("wms_url") or (entri or {}).get("wms_url") or "").strip()
        judul = str((entri or {}).get("judul") or (entri or {}).get("layer_name") or "")
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        pemilik = str((entri or {}).get("pemilik") or self._pemilik_baku())
        atribusi = str(
            (entri or {}).get("atribusi_teks")
            or self._atribusi(judul, pemilik, lisensi)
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
        wfs_url = str((entri or {}).get("wfs_url") or "").strip()
        judul = str((entri or {}).get("judul") or (entri or {}).get("layer_name") or "")
        lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
        pemilik = str((entri or {}).get("pemilik") or self._pemilik_baku())
        atribusi = str(
            (entri or {}).get("atribusi_teks")
            or self._atribusi(judul, pemilik, lisensi)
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
            cadangan_nama="ogc",
            progres=progres,
            auth=self.auth_sesi(),
        )
