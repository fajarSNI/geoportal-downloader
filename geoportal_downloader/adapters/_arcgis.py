"""Helper protokol ArcGIS REST bersama untuk ``big_rbi`` dan ``arcgis_rest``."""

import re

from qgis.core import QgsCoordinateReferenceSystem

from ..core.errors import DataTidakValid, KesalahanHttp

_POLA_TAG = re.compile(r"<[^>]+>")


def bersih(teks):
    """Buang tag HTML dari copyrightText / deskripsi layanan ArcGIS."""
    return _POLA_TAG.sub("", str(teks or "")).strip()


def judul_dari_nama(nama):
    akhir = str(nama or "").split("/")[-1]
    return akhir.replace("_", " ").strip().title() or str(nama)


def epsg_dari_sr(spatial_reference):
    """Auth ID EPSG dari ``spatialReference``, atau ``None`` kalau bukan EPSG."""
    if not isinstance(spatial_reference, dict):
        return None
    for kunci in ("latestWkid", "wkid"):
        try:
            kode = int(spatial_reference.get(kunci))
        except (TypeError, ValueError):
            continue
        authid = "EPSG:%d" % kode
        if kode > 0 and QgsCoordinateReferenceSystem(authid).isValid():
            return authid
    return None


def baca_query(jawab, id_layer, target):
    if not jawab.ok:
        raise KesalahanHttp(
            jawab.kode_status,
            "Query layer %s ditolak server (HTTP %s)." % (id_layer, jawab.kode_status),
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
