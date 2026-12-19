"""Helper protokol OGC (WMS & WFS) bersama untuk adapter GeoNode dan OGC generik."""

import logging
import time
import xml.etree.ElementTree as ET  # nosec B405 - input dibatasi dan DTD ditolak sebelum parse.

from qgis.core import QgsCoordinateReferenceSystem, QgsDataSourceUri, QgsProject, QgsRasterLayer

from ..core import geopackage
from ..core.adapter import lapor
from ..core.errors import DataTidakValid, KesalahanHttp, KesalahanPlugin

LOG = logging.getLogger(__name__)

TIMEOUT_KATALOG = 20
TIMEOUT_UNDUH = 180
TTL_KATALOG = 7 * 24 * 3600
WFS_BATCH = 1000
MAKS_FITUR_WFS = 50000
MAKS_XML_BYTES = 20 * 1024 * 1024

XmlParseError = ET.ParseError


def epsg_sah(nilai):
    """Kembalikan authid ``EPSG:...`` jika sah di QGIS, selain itu ``None``."""
    teks = str(nilai or "").strip().upper()
    if not teks:
        return None
    if teks.isdigit():
        teks = "EPSG:%s" % teks
    if not teks.startswith("EPSG:"):
        return None
    return teks if QgsCoordinateReferenceSystem(teks).isValid() else None


def parse_xml_aman(teks):
    """Parse XML portal setelah menolak DTD/entity dan membatasi ukuran input."""
    if isinstance(teks, bytes):
        if len(teks) > MAKS_XML_BYTES:
            raise ET.ParseError("Dokumen XML melewati batas ukuran.")
        # Deklarasi ASCII tetap terbaca setelah NUL dibuang dari UTF-16/32.
        pemeriksaan = teks.replace(b"\x00", b"").lower()
        deklarasi_terlarang = (b"<!doctype", b"<!entity")
    else:
        teks = str(teks or "")
        if len(teks.encode("utf-8", "replace")) > MAKS_XML_BYTES:
            raise ET.ParseError("Dokumen XML melewati batas ukuran.")
        pemeriksaan = teks.lower()
        deklarasi_terlarang = ("<!doctype", "<!entity")
    if any(token in pemeriksaan for token in deklarasi_terlarang):
        raise ET.ParseError("Deklarasi DTD/ENTITY XML tidak diizinkan.")
    # Bandit B314 tidak mengenali guard DTD/entity dan batas ukuran di atas.
    return ET.fromstring(teks)  # nosec B314


def baca_exception_xml(teks):
    """Ambil pesan dari ServiceExceptionReport / ExceptionReport OGC jika ada."""
    if not teks or "<" not in teks:
        return ""
    try:
        akar = parse_xml_aman(teks)
    except ET.ParseError:
        return ""
    bagian = []
    for elem in akar.iter():
        if elem.tag.endswith(("ExceptionText", "ServiceException")) and elem.text:
            potongan = elem.text.strip()
            if potongan:
                bagian.append(potongan)
    return "; ".join(bagian)


def cocok_layer_wfs(layer_name, daftar_wfs):
    """Cocokkan ``workspace:layer`` atau nama tanpa workspace di WFS GetCapabilities."""
    if not layer_name or not daftar_wfs:
        return False
    if layer_name in daftar_wfs:
        return True
    pendek = layer_name.split(":", 1)[-1]
    return any(nama == pendek or nama.split(":", 1)[-1] == pendek for nama in daftar_wfs)


def layer_wfs_capabilities(http, cache, wfs_url, timeout=TIMEOUT_KATALOG, auth=None):
    """Daftar ``FeatureType/Name`` dari WFS GetCapabilities, atau ``None`` kalau mati."""
    dasar = str(wfs_url or "").split("?", 1)[0].strip()
    if not dasar:
        return None
    kunci = "wfs_layers:%s%s" % (dasar, ":auth" if auth else "")
    if cache is not None:
        simpanan = cache.ambil(kunci)
        if isinstance(simpanan, dict):
            return set(simpanan.get("layers") or []) if simpanan.get("ok") else None

    try:
        kwargs = {"params": {"service": "WFS", "request": "GetCapabilities"}, "timeout": timeout}
        if auth is not None:
            kwargs["auth"] = auth
        jawab = http.ambil(dasar, **kwargs)
    except Exception as exc:
        LOG.debug("WFS GetCapabilities gagal untuk %s: %s", dasar, exc)
        return None

    if not jawab.ok or "wfs_capabilities" not in jawab.teks[:20000].lower():
        if cache is not None:
            cache.simpan(kunci, {"ok": False, "layers": []}, ttl_detik=TTL_KATALOG)
        return None

    try:
        akar = parse_xml_aman(jawab.teks)
    except ET.ParseError:
        LOG.debug("XML WFS GetCapabilities tidak sah untuk %s", dasar)
        return None

    daftar = set()
    for elem in akar.iter():
        if elem.tag.endswith("FeatureType"):
            for anak in elem:
                if anak.tag.endswith("Name") and anak.text:
                    daftar.add(anak.text.strip())
    if cache is not None:
        cache.simpan(
            kunci, {"ok": True, "layers": sorted(daftar)}, ttl_detik=TTL_KATALOG
        )
    return daftar


def siapkan_wms(http, wms_url, layer_name, timeout=TIMEOUT_KATALOG, auth=None):
    """(thread pekerja) validasi layanan WMS sebelum layer dipasang di thread UI."""
    nama = str(layer_name or "").strip()
    if not nama:
        raise DataTidakValid("Item katalog tidak memiliki nama layer WMS.")
    dasar = str(wms_url or "").split("?", 1)[0].strip()
    if not dasar:
        raise DataTidakValid("Item katalog tidak memiliki URL layanan WMS.")
    kwargs = {"params": {"service": "WMS", "request": "GetCapabilities"}, "timeout": timeout}
    if auth is not None:
        kwargs["auth"] = auth
    jawab = http.ambil(dasar, **kwargs)
    if jawab.kode_status in (401, 403):
        raise KesalahanHttp(
            jawab.kode_status,
            "Layanan WMS meminta login (HTTP %s). Atur sesi lewat tombol Atur login."
            % jawab.kode_status,
            url=dasar,
        )
    if not jawab.ok:
        raise KesalahanHttp(jawab.kode_status, url=dasar)
    pot = jawab.teks[:20000].lower()
    if "capabilities" not in pot:
        raise DataTidakValid("Endpoint %s tidak membalas WMS GetCapabilities yang sah." % dasar)
    return {"wms_url": dasar, "layer_name": nama}


def muat_wms(adapter, entri, wms_url, sufiks, atribusi="", authcfg=""):
    """Muat layer WMS ke proyek QGIS beserta metadata sumbernya."""
    layer_name = str((entri or {}).get("layer_name") or "").strip()
    if not layer_name:
        raise DataTidakValid("Item katalog tidak memiliki nama layer WMS.")
    dasar = str(wms_url or "").split("?", 1)[0].strip()
    if not dasar:
        raise DataTidakValid("Item katalog tidak memiliki URL layanan WMS.")
    judul = str((entri or {}).get("judul") or layer_name)

    uri = QgsDataSourceUri()
    uri.setParam("url", dasar)
    uri.setParam("layers", layer_name)
    uri.setParam("styles", "")
    uri.setParam("format", "image/png")
    uri.setParam("crs", "EPSG:4326")
    if authcfg:
        uri.setParam("authcfg", str(authcfg))

    layer = QgsRasterLayer(
        bytes(uri.encodedUri()).decode("utf-8"),
        "%s %s" % (judul, sufiks),
        "wms",
    )
    if not layer.isValid():
        galat = layer.error().message() if hasattr(layer, "error") else ""
        raise KesalahanPlugin(
            "Layer WMS '%s' gagal dimuat dari %s%s."
            % (judul, dasar, (": " + galat) if galat else "")
        )

    lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
    adapter.terapkan_metadata(
        layer,
        entri,
        lisensi,
        lisensi_url=str((entri or {}).get("lisensi_url") or ""),
        batasan=str((entri or {}).get("batasan") or ""),
        atribusi=atribusi,
        url_layanan=dasar,
    )
    QgsProject.instance().addMapLayer(layer)
    return layer.id()


def _minta_wfs(
    http, wfs_url, layer_name, bbox, srs_name, start_index, crs_bbox="CRS:84", auth=None
):
    params = {
        "service": "WFS",
        "version": "1.1.0",
        "request": "GetFeature",
        "typeName": layer_name,
        "outputFormat": "application/json",
        "srsName": srs_name,
        "maxFeatures": str(WFS_BATCH),
        "startIndex": str(start_index),
    }
    if bbox is not None:
        params["bbox"] = "%.6f,%.6f,%.6f,%.6f,%s" % (
            bbox[0],
            bbox[1],
            bbox[2],
            bbox[3],
            crs_bbox,
        )
    kwargs = {"params": params, "timeout": TIMEOUT_UNDUH}
    if auth is not None:
        kwargs["auth"] = auth
    jawab = http.ambil(wfs_url, **kwargs)
    if jawab.kode_status in (401, 403):
        raise KesalahanHttp(
            jawab.kode_status,
            "Unduhan WFS membutuhkan login pada portal ini (HTTP %s)."
            % jawab.kode_status,
            url=wfs_url,
        )
    if not jawab.ok:
        pesan_xml = baca_exception_xml(jawab.teks)
        raise KesalahanHttp(
            jawab.kode_status,
            "Server WFS menolak permintaan: %s" % pesan_xml if pesan_xml else None,
            url=wfs_url,
        )
    pesan_xml = baca_exception_xml(jawab.teks)
    if pesan_xml:
        raise DataTidakValid("Server WFS menolak query: %s" % pesan_xml)
    data = jawab.json()
    if not isinstance(data, dict) or "features" not in data:
        raise DataTidakValid("Balasan WFS bukan GeoJSON FeatureCollection.")
    return data


def unduh_wfs(
    http,
    portal_id,
    entri,
    aoi,
    tujuan,
    wfs_url,
    pemilik,
    atribusi,
    cadangan_nama="wfs",
    progres=None,
    auth=None,
):
    """Unduh layer vektor WFS ke GeoPackage + metadata.

    ``aoi`` boleh ``None``: tanpa AOI seluruh dataset diunduh tanpa pemotongan.
    """
    if not (entri or {}).get("bisa_unduh"):
        raise KesalahanPlugin(
            "Dataset ini tidak menyediakan unduhan WFS; hanya bisa dimuat sebagai WMS."
        )
    layer_name = str((entri or {}).get("layer_name") or "").strip()
    if not layer_name:
        raise DataTidakValid("Item katalog tidak memiliki nama layer WFS.")

    dasar = str(wfs_url or "").split("?", 1)[0].strip()
    if not dasar:
        raise DataTidakValid("Item katalog tidak memiliki URL layanan WFS.")
    crs_asli = epsg_sah((entri or {}).get("crs"))
    srs_name = crs_asli or "EPSG:4326"
    bbox = aoi.bbox() if aoi is not None else None

    semua_fitur = []
    id_pertama_lalu = None
    crs_bbox = "CRS:84"
    for langkah in range(MAKS_FITUR_WFS // WFS_BATCH):
        start_index = langkah * WFS_BATCH
        lapor(
            progres,
            min(0.8, 0.1 + 0.7 * (start_index / float(MAKS_FITUR_WFS))),
            "mengunduh fitur WFS (%d…)" % start_index,
        )
        try:
            data = _minta_wfs(
                http,
                dasar,
                layer_name,
                bbox,
                srs_name,
                start_index,
                crs_bbox=crs_bbox,
                auth=auth,
            )
        except DataTidakValid:
            if langkah == 0 and crs_bbox == "CRS:84":
                crs_bbox = "EPSG:4326"
                data = _minta_wfs(
                    http,
                    dasar,
                    layer_name,
                    bbox,
                    srs_name,
                    start_index,
                    crs_bbox=crs_bbox,
                    auth=auth,
                )
            else:
                raise

        fitur = data.get("features") or []
        if not fitur:
            break
        id_pertama = fitur[0].get("id")
        if langkah > 0 and id_pertama is not None and id_pertama == id_pertama_lalu:
            break
        id_pertama_lalu = id_pertama
        semua_fitur.extend(fitur)

        total = data.get("totalFeatures")
        if isinstance(total, int) and len(semua_fitur) >= total:
            break
        if len(fitur) < WFS_BATCH:
            break

    if not semua_fitur:
        raise DataTidakValid(
            "Tidak ada fitur untuk disimpan%s."
            % (" pada AOI ini" if aoi is not None else "")
        )

    lapor(
        progres,
        0.85,
        "memotong ke AOI dan menulis GeoPackage"
        if aoi is not None
        else "menulis GeoPackage",
    )
    judul = str((entri or {}).get("judul") or layer_name)
    lisensi = str((entri or {}).get("lisensi") or "Tidak dinyatakan")
    if aoi is not None:
        modifikasi = "dipotong AOI, %s" % (
            "CRS asli sumber" if crs_asli else "diproyeksikan ulang ke EPSG:4326"
        )
    else:
        modifikasi = "tanpa pemotongan AOI, %s" % (
            "CRS asli sumber" if crs_asli else "diproyeksikan ulang ke EPSG:4326"
        )
    meta = {
        "sumber_judul": judul,
        "sumber_pemilik": pemilik,
        "portal_id": portal_id,
        "sumber_url": dasar,
        "atribusi_teks": atribusi,
        "lisensi": lisensi,
        "lisensi_url": str((entri or {}).get("lisensi_url") or ""),
        "batasan": str((entri or {}).get("batasan") or ""),
        "waktu_unduh": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "aoi_wkt": aoi.wkt if aoi is not None else "",
        "modifikasi": modifikasi,
    }
    hasil = geopackage.tulis_vektor(
        {"type": "FeatureCollection", "features": semua_fitur},
        tujuan,
        geopackage.nama_layer_aman(judul, cadangan=cadangan_nama),
        crs=srs_name,
        meta=meta,
        aoi=aoi,
    )
    lapor(progres, 1.0, "%d fitur tersimpan" % hasil["jumlah_fitur"])
    return hasil["path"]
