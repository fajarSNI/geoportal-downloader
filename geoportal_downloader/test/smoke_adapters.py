"""Periksa semua portal bawaan sekali: deteksi tipe + status.

Skrip manual fase 2 (butuh jaringan). Cetak tabel ringkas ke stdout.
Tidak menulis apa pun ke berkas registry.

    python test/smoke_adapters.py
    python test/smoke_adapters.py --tingkat kabupaten --timeout 6
"""

import argparse
import os
import sys
import time

AKAR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(AKAR))

from geoportal_downloader.core.detect import deteksi  # noqa: E402
from geoportal_downloader.core.http import HttpClient  # noqa: E402
from geoportal_downloader.core.registry import Registry, lokasi_bawaan  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tingkat", default="", help="filter tingkat: nasional|kabupaten|kota")
    parser.add_argument("--batas", type=int, default=0, help="periksa maksimal N portal")
    parser.add_argument("--timeout", type=float, default=8.0, help="timeout per probe (detik)")
    args = parser.parse_args()

    registry = Registry(jalur_bawaan=lokasi_bawaan(), jalur_pengguna=None, cache=None)
    http = HttpClient(timeout=args.timeout, jeda_detik=0.3)
    portal = registry.semua()
    if args.tingkat:
        portal = [p for p in portal if p.get("tingkat") == args.tingkat]
    if args.batas:
        portal = portal[: args.batas]

    print("%-12s %-16s %-8s %-6s %s" % ("STATUS", "TIPE", "VERSI", "MS", "NAMA"))
    print("-" * 100)
    ringkasan = {}
    for entri in portal:
        mulai = time.monotonic()
        try:
            hasil = deteksi(entri["url"], http=http, cache=None, timeout=args.timeout)
        except Exception as exc:  # skrip diagnostik, jangan berhenti di satu domain
            print("%-12s %-16s %-8s %-6s %s  (%s)" % ("error", "-", "-", "-", entri["nama"], exc))
            ringkasan["error"] = ringkasan.get("error", 0) + 1
            continue
        milidetik = int((time.monotonic() - mulai) * 1000)
        tipe = hasil.tipe or "-"
        print(
            "%-12s %-16s %-8s %-6s %s  %s"
            % (hasil.status, tipe, hasil.versi or "-", milidetik, entri["nama"], entri["url"])
        )
        kunci = "%s/%s" % (hasil.status, tipe)
        ringkasan[kunci] = ringkasan.get(kunci, 0) + 1

    print("-" * 100)
    for kunci in sorted(ringkasan):
        print("%-24s %d" % (kunci, ringkasan[kunci]))
    print("Total diperiksa: %d portal" % len(portal))


if __name__ == "__main__":
    main()
