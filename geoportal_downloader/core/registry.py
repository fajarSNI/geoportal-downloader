"""Registry portal: baca/tulis ``portals.json`` dan pemetaan wilayah.

Dua lapis berkas:

- ``config/portals.json`` di dalam paket plugin — bawaan, read-only.
- ``portals_pengguna.json`` di direktori profil QGIS — hasil tombol Tambah
  portal dan hasil deteksi. Entri pengguna menimpa entri bawaan ber-ID sama.

Nilai ``status`` **bukan** hasil edit tangan: ``simpan_status`` menulis hasil
``cek()``/deteksi ke cache beserta timestamp, lalu ``semua()`` menggabungkannya
ke setiap entri. Status wilayah ``belum_ada`` diturunkan dari ``wilayah.json``
saat dropdown disusun, bukan disimpan sebagai entri portal palsu.
"""

import json
import logging
import os
import re
import tempfile
import threading
from datetime import date
from urllib.parse import urlsplit

from .adapter import daftar_tipe
from .errors import KonfigurasiTidakValid, PortalTidakDikenal

LOG = logging.getLogger(__name__)

SKEMA_VERSI = 1
NAMA_BERKAS_PENGGUNA = "portals_pengguna.json"

TTL_STATUS_DETIK = 30 * 24 * 3600

TINGKAT = ("nasional", "provinsi", "kabupaten", "kota")

_POLA_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_STATUS_PRIORITAS = {"aktif": 0, "login": 1, "belum_diperiksa": 2, "offline": 3}


# --------------------------------------------------------------------------
# Lokasi berkas
# --------------------------------------------------------------------------
def _folder_paket():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lokasi_bawaan():
    return os.path.join(_folder_paket(), "config", "portals.json")


def lokasi_wilayah():
    return os.path.join(_folder_paket(), "config", "wilayah.json")


def lokasi_pengguna():
    """Berkas pengguna di profil QGIS (di luar folder plugin)."""
    try:
        from qgis.core import QgsApplication

        dasar = QgsApplication.qgisSettingsDirPath()
    except Exception:
        dasar = os.path.join(os.path.expanduser("~"), ".geoportal_downloader")
    return os.path.join(dasar, "geoportal_downloader", NAMA_BERKAS_PENGGUNA)


# --------------------------------------------------------------------------
# Utilitas
# --------------------------------------------------------------------------
def normalisasi_kode(kode):
    """Ambil digit saja: ``"13.07"`` dan ``"1307"`` dianggap sama."""
    return re.sub(r"\D", "", str(kode or ""))


def id_dari_nama(nama):
    teks = re.sub(r"[^a-z0-9]+", "-", str(nama or "").lower()).strip("-")
    teks = teks[:64].strip("-")
    return teks or "portal"


def _kunci_url(url):
    """Kunci deduplikasi URL: abaikan perbedaan http/https dan trailing slash."""
    bagian = urlsplit(str(url or "").strip())
    netloc = bagian.netloc.lower()
    jalur = bagian.path.rstrip("/")
    return "%s%s" % (netloc, jalur)


def gabung_portal_harvest(bawaan, pengguna, kandidat, validasi):
    """Gabungkan kandidat harvest ke daftar pengguna tanpa menimpa kurasi.

    Mengembalikan ``(pengguna_baru, ringkas)`` dengan
    ``ringkas = {"ditambah": int, "diperbarui": int, "dilewati": int}``.
    """
    hasil_pengguna = [dict(p) for p in (pengguna or [])]
    indeks_pengguna = {
        _kunci_url(p.get("url")): i
        for i, p in enumerate(hasil_pengguna)
        if _kunci_url(p.get("url"))
    }
    url_bawaan = {
        _kunci_url(p.get("url"))
        for p in (bawaan or [])
        if _kunci_url(p.get("url"))
    }
    id_terpakai = {
        str(p.get("id") or "")
        for p in (list(bawaan or []) + hasil_pengguna)
        if p.get("id")
    }

    ditambah = 0
    diperbarui = 0
    dilewati = 0

    for calon in kandidat or []:
        if not isinstance(calon, dict):
            dilewati += 1
            continue
        kunci = _kunci_url(calon.get("url"))
        if not kunci:
            dilewati += 1
            continue

        if kunci in indeks_pengguna:
            entri = hasil_pengguna[indeks_pengguna[kunci]]
            berubah = False
            for kolom in ("provinsi", "wilayah", "kode_wilayah"):
                nilai_baru = str(calon.get(kolom) or "").strip()
                if kolom == "kode_wilayah":
                    nilai_baru = normalisasi_kode(nilai_baru)
                if not str(entri.get(kolom) or "").strip() and nilai_baru:
                    entri[kolom] = nilai_baru
                    berubah = True
            if berubah:
                diperbarui += 1
            else:
                dilewati += 1
            continue

        if kunci in url_bawaan:
            dilewati += 1
            continue

        salinan = dict(calon)
        dasar_id = str(salinan.get("id") or "").strip() or id_dari_nama(
            salinan.get("nama")
        )
        kandidat_id = dasar_id
        angka = 2
        while kandidat_id in id_terpakai:
            akhiran = "-%d" % angka
            kandidat_id = (dasar_id[: 64 - len(akhiran)].strip("-") or "portal") + akhiran
            angka += 1
        salinan["id"] = kandidat_id

        try:
            bersih = validasi(salinan)
        except KonfigurasiTidakValid:
            dilewati += 1
            continue

        bersih["status"] = "belum_diperiksa"
        bersih["status_diperiksa"] = None
        hasil_pengguna.append(bersih)
        indeks_pengguna[kunci] = len(hasil_pengguna) - 1
        id_terpakai.add(bersih["id"])
        ditambah += 1

    return hasil_pengguna, {
        "ditambah": ditambah,
        "diperbarui": diperbarui,
        "dilewati": dilewati,
    }


def _baca_json(jalur):
    try:
        with open(jalur, encoding="utf-8") as berkas:
            return json.load(berkas)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        LOG.warning("Berkas tidak terbaca: %s (%s)", jalur, exc)
        return None


def _daftar_portal(data, jalur, kesalahan):
    if not isinstance(data, dict):
        if data is not None:
            kesalahan.append("Berkas %s tidak berisi objek JSON." % jalur)
        return []
    daftar = data.get("portal")
    if not isinstance(daftar, list):
        if daftar is not None:
            kesalahan.append("Kunci 'portal' di %s bukan daftar." % jalur)
        return []
    bersih = []
    for entri in daftar:
        if not isinstance(entri, dict) or not entri.get("id"):
            kesalahan.append("Ada entri portal tanpa 'id' di %s, dilewati." % jalur)
            continue
        bersih.append(dict(entri))
    return bersih


def _status_gabungan(daftar_portal):
    """Status satu wilayah dari portal-portal yang terdaftar di dalamnya."""
    if not daftar_portal:
        return "belum_ada"
    return sorted(
        (str(p.get("status") or "belum_diperiksa") for p in daftar_portal),
        key=lambda s: _STATUS_PRIORITAS.get(s, 9),
    )[0]


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------
class Registry:
    """Baca/tulis daftar portal dan pemetaan wilayah."""

    def __init__(
        self,
        jalur_bawaan=None,
        jalur_pengguna=None,
        cache=None,
        jalur_wilayah=None,
    ):
        self._jalur_bawaan = jalur_bawaan or lokasi_bawaan()
        self._jalur_pengguna = jalur_pengguna or lokasi_pengguna()
        self._jalur_wilayah = jalur_wilayah or lokasi_wilayah()
        self.cache = cache
        self._kunci = threading.RLock()
        self.kesalahan = []
        self._bawaan = []
        self._pengguna = []
        self._wilayah = {"provinsi": []}
        self.muat()

    # -- muat / simpan ----------------------------------------------------
    def muat(self):
        """Baca ulang kedua berkas portal dan daftar wilayah."""
        with self._kunci:
            self.kesalahan = []
            self._bawaan = _daftar_portal(
                _baca_json(self._jalur_bawaan), self._jalur_bawaan, self.kesalahan
            )
            self._pengguna = _daftar_portal(
                _baca_json(self._jalur_pengguna), self._jalur_pengguna, self.kesalahan
            )
            data_wilayah = _baca_json(self._jalur_wilayah)
            self._wilayah = data_wilayah if isinstance(data_wilayah, dict) else {"provinsi": []}
            if not isinstance(self._wilayah.get("provinsi"), list):
                self._wilayah = {"provinsi": []}
                self.kesalahan.append("Daftar wilayah tidak punya kunci 'provinsi'.")
            return self

    def _simpan_pengguna(self):
        folder = os.path.dirname(os.path.abspath(self._jalur_pengguna))
        sementara = None
        try:
            if folder:
                os.makedirs(folder, exist_ok=True)
            isi = {
                "versi": SKEMA_VERSI,
                "diperbarui": date.today().isoformat(),
                "portal": self._pengguna,
            }
            fd, sementara = tempfile.mkstemp(
                prefix="portals_", suffix=".tmp", dir=folder or None
            )
            with os.fdopen(fd, "w", encoding="utf-8") as berkas:
                json.dump(isi, berkas, ensure_ascii=False, indent=2)
                berkas.write("\n")
            os.replace(sementara, self._jalur_pengguna)
            sementara = None
        except OSError as exc:
            if sementara:
                try:
                    os.unlink(sementara)
                except OSError:
                    pass
            raise KonfigurasiTidakValid(
                "Tidak bisa menyimpan daftar portal pengguna: %s" % exc,
                detail=str(exc),
            )
        LOG.info("Daftar portal pengguna disimpan di %s", self._jalur_pengguna)

    # -- pembacaan --------------------------------------------------------
    def _gabung(self):
        gabungan = {}
        for portal in self._bawaan + self._pengguna:
            gabungan[str(portal["id"])] = portal
        return list(gabungan.values())

    def _status_tersimpan(self, portal_id):
        if self.cache is None:
            return {}
        nilai = self.cache.ambil("status:%s" % portal_id)
        return nilai if isinstance(nilai, dict) else {}

    def semua(self):
        """Semua portal dengan status/tipe hasil pemeriksaan terakhir."""
        hasil = []
        for asli in self._gabung():
            portal = dict(asli)
            tersimpan = self._status_tersimpan(portal["id"])
            if tersimpan:
                portal["status"] = tersimpan.get("status") or portal.get("status")
                portal["status_diperiksa"] = tersimpan.get("waktu")
                portal["versi_terdeteksi"] = tersimpan.get("versi") or ""
                portal["pesan_status"] = tersimpan.get("pesan") or ""
                if tersimpan.get("tipe"):
                    portal["tipe_terdeteksi"] = tersimpan["tipe"]
            portal.setdefault("status", "belum_diperiksa")
            portal.setdefault("tingkat", "kabupaten")
            portal["tipe_efektif"] = portal.get("tipe_terdeteksi") or portal.get("tipe") or ""
            hasil.append(portal)
        return hasil

    def per_id(self, portal_id):
        for portal in self.semua():
            if portal["id"] == portal_id:
                return portal
        return None

    def pengguna_semua(self):
        return [dict(p) for p in self._pengguna]

    # -- CRUD -------------------------------------------------------------
    def _validasi(self, portal):
        bersih = dict(portal)
        nama = str(bersih.get("nama") or "").strip()
        url = str(bersih.get("url") or "").strip().rstrip("/")
        tipe = str(bersih.get("tipe") or "").strip()
        tingkat = str(bersih.get("tingkat") or "kabupaten").strip().lower()

        if not nama:
            raise KonfigurasiTidakValid("Nama portal wajib diisi.")
        if not url.lower().startswith(("http://", "https://")):
            raise KonfigurasiTidakValid(
                "URL portal harus diawali http:// atau https://."
            )
        if tipe not in daftar_tipe():
            raise KonfigurasiTidakValid(
                "Tipe '%s' tidak dikenal. Pilihan: %s."
                % (tipe or "-", ", ".join(daftar_tipe()))
            )
        if tingkat not in TINGKAT:
            raise KonfigurasiTidakValid(
                "Tingkat '%s' tidak dikenal. Pilihan: %s."
                % (tingkat, ", ".join(TINGKAT))
            )

        kode = normalisasi_kode(bersih.get("kode_wilayah"))
        if tingkat in ("kabupaten", "kota") and not kode:
            raise KonfigurasiTidakValid(
                "Kode wilayah BPS wajib diisi untuk tingkat kabupaten/kota."
            )

        bersih["nama"] = nama
        bersih["url"] = url
        bersih["tipe"] = tipe
        bersih["tingkat"] = tingkat
        bersih["kode_wilayah"] = kode or str(bersih.get("kode_wilayah") or "")
        bersih["provinsi"] = str(bersih.get("provinsi") or "").strip()
        bersih["lisensi"] = str(bersih.get("lisensi") or "").strip()
        bersih["catatan"] = str(bersih.get("catatan") or "").strip()

        id_portal = str(bersih.get("id") or "").strip() or id_dari_nama(nama)
        if not _POLA_ID.match(id_portal):
            raise KonfigurasiTidakValid(
                "ID portal hanya boleh huruf kecil, angka, dan tanda hubung (2-64 karakter)."
            )
        bersih["id"] = id_portal
        return bersih

    def tambah(self, portal):
        """Tambah portal pengguna baru; mengembalikan entri tersimpan."""
        bersih = self._validasi(portal)
        if self.per_id(bersih["id"]) is not None:
            raise KonfigurasiTidakValid(
                "ID portal '%s' sudah dipakai. Pilih nama lain." % bersih["id"]
            )
        bersih.setdefault("status", "belum_diperiksa")
        bersih.setdefault("status_diperiksa", None)
        self._pengguna.append(bersih)
        self._simpan_pengguna()
        return dict(bersih)

    def gabung_harvest(self, kandidat):
        """Gabungkan daftar portal hasil harvest ke berkas pengguna secara aman."""
        with self._kunci:
            pengguna_baru, ringkas = gabung_portal_harvest(
                self._bawaan, self._pengguna, kandidat, self._validasi
            )
            if ringkas["ditambah"] or ringkas["diperbarui"]:
                self._pengguna = pengguna_baru
                self._simpan_pengguna()
            return ringkas

    def perbarui(self, portal_id, ubah):
        """Ubah portal. Entri bawaan disalin ke berkas pengguna sebagai override."""
        lama = self.per_id(portal_id)
        if lama is None:
            raise PortalTidakDikenal("Portal '%s' tidak ditemukan." % portal_id)
        gabung = dict(lama)
        gabung.update({k: v for k, v in dict(ubah or {}).items() if v is not None})
        gabung["id"] = portal_id
        bersih = self._validasi(gabung)
        if bersih["id"] != portal_id:
            raise KonfigurasiTidakValid("ID portal tidak boleh diubah.")

        for indeks, entri in enumerate(self._pengguna):
            if entri["id"] == portal_id:
                self._pengguna[indeks] = bersih
                break
        else:
            self._pengguna.append(bersih)
        self._simpan_pengguna()
        return dict(bersih)

    def hapus(self, portal_id):
        """Hapus portal pengguna. Entri bawaan tidak bisa dihapus."""
        for indeks, entri in enumerate(self._pengguna):
            if entri["id"] == portal_id:
                del self._pengguna[indeks]
                self._simpan_pengguna()
                if self.cache is not None:
                    self.cache.hapus("status:%s" % portal_id)
                    # Hasil deteksi di-cache per domain (lihat core.detect), bukan
                    # per id portal.
                    domain = urlsplit(str(entri.get("url") or "")).netloc.lower()
                    if domain:
                        self.cache.hapus("deteksi:%s" % domain)
                return True
        if self.per_id(portal_id) is not None:
            raise KonfigurasiTidakValid(
                "Portal bawaan tidak bisa dihapus. Biarkan dengan status offline "
                "atau ubah entrinya."
            )
        raise PortalTidakDikenal("Portal '%s' tidak ditemukan." % portal_id)

    # -- status -----------------------------------------------------------
    def status_tersimpan(self, portal_id):
        """Hasil cek/deteksi terakhir satu id portal (dict kosong kalau belum)."""
        return self._status_tersimpan(portal_id) if portal_id else {}

    def simpan_status(self, portal_id, status, tipe=None, versi=None, pesan=None):
        """Simpan hasil cek()/deteksi terakhir ke cache (bukan ke berkas data)."""
        if self.cache is None:
            return None
        data = {
            "status": str(status or "belum_diperiksa"),
            "waktu": date.today().isoformat(),
            "tipe": str(tipe or ""),
            "versi": str(versi or ""),
            "pesan": str(pesan or ""),
        }
        self.cache.simpan(
            "status:%s" % portal_id, data, ttl_detik=TTL_STATUS_DETIK
        )
        return data

    # -- wilayah ----------------------------------------------------------
    def wilayah(self):
        """Provinsi -> kabupaten/kota dengan status dan portal terdaftar.

        Wilayah yang tidak punya entri portal tetap tampil dengan status
        ``belum_ada``; wilayah dari portal tambahan pengguna ikut dimasukkan.
        """
        hasil = []
        indeks_kode = {}
        for provinsi in self._wilayah.get("provinsi", []):
            if not isinstance(provinsi, dict):
                continue
            daerah = []
            for kabupaten in provinsi.get("kabupaten", []) or []:
                if not isinstance(kabupaten, dict):
                    continue
                kode = normalisasi_kode(kabupaten.get("kode"))
                entri = {
                    "nama": str(kabupaten.get("nama") or ""),
                    "kode": kode,
                    "portal": [],
                    "status": "belum_ada",
                    "simpul": bool(kabupaten.get("simpul")),
                    "sumber": str(
                        kabupaten.get("sumber")
                        or ("jign" if kabupaten.get("simpul") else "portal")
                    ),
                    "nama_simpul": str(kabupaten.get("nama_simpul") or ""),
                    "url_simpul": str(kabupaten.get("url_simpul") or ""),
                    "url_csw": str(kabupaten.get("url_csw") or ""),
                    "status_simpul": str(kabupaten.get("status_simpul") or ""),
                }
                daerah.append(entri)
                if kode:
                    indeks_kode[kode] = entri
            hasil.append(
                {
                    "nama": str(provinsi.get("nama") or ""),
                    "kode": normalisasi_kode(provinsi.get("kode")),
                    "simpul": bool(provinsi.get("simpul")),
                    "kabupaten": daerah,
                }
            )
        indeks_provinsi = {prov["nama"]: prov for prov in hasil}
        indeks_provinsi_kode = {prov["kode"]: prov for prov in hasil if prov["kode"]}

        for portal in self.semua():
            kode = normalisasi_kode(portal.get("kode_wilayah"))
            if not kode:
                continue
            if len(kode) == 2:
                # Portal tingkat provinsi (mis. DKI) tidak membuat entri kabupaten
                # palsu; ia menempel di provinsinya sendiri.
                provinsi = indeks_provinsi_kode.get(kode)
                if provinsi is not None:
                    provinsi.setdefault("portal", []).append(portal)
                continue
            entri = indeks_kode.get(kode)
            if entri is None:
                nama_provinsi = portal.get("provinsi") or "Tidak diketahui"
                provinsi = indeks_provinsi.get(nama_provinsi)
                if provinsi is None:
                    provinsi = {"nama": nama_provinsi, "kode": "", "kabupaten": []}
                    hasil.append(provinsi)
                    indeks_provinsi[nama_provinsi] = provinsi
                entri = {
                    "nama": portal.get("wilayah") or portal.get("nama") or kode,
                    "kode": kode,
                    "portal": [],
                    "status": "belum_ada",
                    "simpul": False,
                    "sumber": "portal",
                    "nama_simpul": "",
                    "url_simpul": "",
                    "url_csw": "",
                    "status_simpul": "",
                }
                provinsi["kabupaten"].append(entri)
                indeks_kode[kode] = entri
            entri["portal"].append(portal)

        for entri in indeks_kode.values():
            entri["status"] = _status_gabungan(entri["portal"])
        return hasil

    def daftar_provinsi(self):
        return [prov["nama"] for prov in self.wilayah() if prov["nama"]]

    def ringkasan_simpul(self):
        """Jumlah simpul JIGN yang tampil dan tanggal snapshot datanya."""
        provinsi = 0
        kabupaten = 0
        for provinsi_data in self._wilayah.get("provinsi", []):
            if not isinstance(provinsi_data, dict):
                continue
            if provinsi_data.get("simpul"):
                provinsi += 1
            for kabupaten_data in provinsi_data.get("kabupaten", []) or []:
                if isinstance(kabupaten_data, dict) and kabupaten_data.get("simpul"):
                    kabupaten += 1
        sumber = self._wilayah.get("sumber")
        snapshot = str(sumber.get("snapshot") or "") if isinstance(sumber, dict) else ""
        return {"provinsi": provinsi, "kabupaten": kabupaten, "snapshot": snapshot}

    def _provinsi_dari_kode(self, kode):
        kode = normalisasi_kode(kode)
        for provinsi in self._wilayah.get("provinsi", []):
            if not isinstance(provinsi, dict):
                continue
            if kode and normalisasi_kode(provinsi.get("kode")) == kode:
                return str(provinsi.get("nama") or "")
            for kabupaten in provinsi.get("kabupaten", []) or []:
                if isinstance(kabupaten, dict) and normalisasi_kode(
                    kabupaten.get("kode")
                ) == kode:
                    return str(provinsi.get("nama") or "")
        return ""

    def portal_wilayah(self, kode):
        kode = normalisasi_kode(kode)
        if not kode:
            return []
        return [
            p
            for p in self.semua()
            if normalisasi_kode(p.get("kode_wilayah")) == kode
        ]

    def portal_tingkat(self, tingkat):
        return [p for p in self.semua() if p.get("tingkat") == tingkat]

    def cadangan_wilayah(self, kode):
        """Sumber tingkat di atasnya untuk wilayah tanpa simpul (bagian 8).

        Kembalikan daftar ``{tingkat, nama, portal}`` berurutan provinsi lalu
        nasional. Tingkat yang tidak punya portal dilewati.
        """
        provinsi = self._provinsi_dari_kode(kode)
        semua = self.semua()  # sekali baca: semua() mem-parse cache per portal
        hasil = []
        if provinsi:
            kandidat = [
                p
                for p in semua
                if p.get("tingkat") == "provinsi" and p.get("provinsi") == provinsi
            ]
            if kandidat:
                hasil.append({"tingkat": "provinsi", "nama": provinsi, "portal": kandidat})
        nasional = [p for p in semua if p.get("tingkat") == "nasional"]
        if nasional:
            hasil.append({"tingkat": "nasional", "nama": "Nasional", "portal": nasional})
        return hasil
