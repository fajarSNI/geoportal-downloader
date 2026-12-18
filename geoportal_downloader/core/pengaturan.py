"""Pembacaan ``config/pengaturan_default.json`` dengan nilai baku tertanam."""

import json
import logging
import os

BAKU = {
    "timeout_detik": 60,
    "jeda_ms": 300,
    "permintaan_paralel": 2,
    "aoi_maks_derajat_persegi": 0.25,
    "deteksi_timeout_detik": 8,
    "cache_hari": 7,
    "status_cache_hari": 30,
    "jign_harvest_url": "",
}


def lokasi_default():
    """Jalur berkas pengaturan bawaan di dalam paket plugin."""
    paket = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(paket, "config", "pengaturan_default.json")


def muat(jalur=None):
    """Gabungkan nilai baku dengan isi berkas pengaturan (kalau ada)."""
    hasil = dict(BAKU)
    jalur = jalur or lokasi_default()
    try:
        with open(jalur, encoding="utf-8") as berkas:
            data = json.load(berkas)
    except (OSError, ValueError):
        logging.getLogger(__name__).debug("Pengaturan tidak terbaca: %s", jalur, exc_info=True)
        return hasil

    if isinstance(data, dict):
        for kunci, nilai in data.items():
            if kunci not in hasil:
                continue
            baku = hasil[kunci]
            if isinstance(baku, str) and isinstance(nilai, str):
                hasil[kunci] = nilai.strip()
            elif isinstance(baku, (int, float)) and isinstance(nilai, (int, float)) and not isinstance(nilai, bool):
                hasil[kunci] = nilai
    return hasil
