"""Dialog pemilihan AOI opsional khusus untuk unduhan BIG DEMNAS."""

from qgis.core import QgsMapLayer, QgsProject
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ..core import aoi as modul_aoi
from ..core.errors import pesan_manusiawi


class DialogAoi(QDialog):
    """Memungkinkan unduhan DEMNAS utuh atau dibatasi AOI."""

    def __init__(self, iface=None, pengaturan=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pilihan Area Unduhan DEMNAS (AOI)")
        self.setMinimumWidth(360)
        self._iface = iface
        self._pengaturan = dict(pengaturan or {})
        self._aoi = None
        self.aoi_terpilih = None

        self._bangun()
        self._muat_layer()
        self._perbarui_mode()

    def _bangun(self):
        tata = QVBoxLayout(self)
        tata.setContentsMargins(6, 6, 6, 6)
        tata.setSpacing(4)

        ket = QLabel(
            "DEMNAS dapat diunduh utuh (seluruh Indonesia, maks. 4000 px) "
            "atau dibatasi AOI agar resolusi lebih detail."
        )
        ket.setWordWrap(True)
        ket.setMinimumWidth(0)
        tata.addWidget(ket)

        self.rad_tanpa_aoi = QRadioButton("Tanpa batasan AOI (unduh seluruh Indonesia)")
        self.rad_tanpa_aoi.setChecked(True)
        self.rad_tanpa_aoi.setToolTip(
            "Unduh seluruh cakupan layanan tanpa pemotongan AOI"
        )
        tata.addWidget(self.rad_tanpa_aoi)

        self.rad_pakai_aoi = QRadioButton("Batasi dengan Area of Interest (AOI)")
        self.rad_pakai_aoi.setToolTip(
            "Potong unduhan ke area tertentu dari kanvas, layer, atau WKT/GeoJSON"
        )
        tata.addWidget(self.rad_pakai_aoi)

        self.wadah_aoi = QWidget(self)
        form = QFormLayout(self.wadah_aoi)
        form.setContentsMargins(16, 4, 6, 4)
        form.setSpacing(4)

        self.cbo_layer = QComboBox()
        self.cbo_layer.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.cbo_layer.setMinimumContentsLength(10)
        self.cbo_layer.setMinimumWidth(0)
        self.cbo_layer.setToolTip("Pilih layer vektor proyek sebagai batas AOI")
        form.addRow("Layer vektor", self.cbo_layer)

        self.chk_terpilih = QCheckBox("Hanya fitur terpilih")
        self.chk_terpilih.setToolTip("Pakai hanya fitur yang sedang dipilih pada layer")
        form.addRow("", self.chk_terpilih)

        baris = QGridLayout()
        baris.setContentsMargins(0, 0, 0, 0)
        baris.setSpacing(4)
        self.btn_kanvas = QPushButton("Dari kanvas")
        self.btn_kanvas.setToolTip("Gunakan batas tampilan peta saat ini sebagai AOI")
        self.btn_layer = QPushButton("Dari layer")
        self.btn_layer.setToolTip("Ambil poligon AOI dari layer vektor terpilih")
        self.btn_tempel = QPushButton("Tempel WKT/GeoJSON")
        self.btn_tempel.setToolTip(
            "Tempel geometri poligon WKT atau GeoJSON (EPSG:4326)"
        )
        for idx, btn in enumerate((self.btn_kanvas, self.btn_layer, self.btn_tempel)):
            btn.setMinimumWidth(0)
            baris.addWidget(btn, idx // 2, idx % 2)
        form.addRow("", baris)

        self.lbl_aoi = QLabel("Belum ada AOI dipilih.")
        self.lbl_aoi.setWordWrap(True)
        self.lbl_aoi.setMinimumWidth(0)
        self.lbl_aoi.setStyleSheet("color: palette(mid);")
        form.addRow("", self.lbl_aoi)
        tata.addWidget(self.wadah_aoi)

        tombol = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self
        )
        btn_ok = tombol.button(QDialogButtonBox.Ok)
        btn_ok.setText("Lanjutkan Unduh")
        btn_ok.setToolTip("Lanjutkan memilih lokasi simpan berkas")
        btn_batal = tombol.button(QDialogButtonBox.Cancel)
        btn_batal.setText("Batal")
        btn_batal.setToolTip("Batalkan unduhan")
        tombol.accepted.connect(self._terima)
        tombol.rejected.connect(self.reject)
        tata.addWidget(tombol)

        self.rad_tanpa_aoi.toggled.connect(self._perbarui_mode)
        self.rad_pakai_aoi.toggled.connect(self._perbarui_mode)
        self.btn_kanvas.clicked.connect(self._ambil_dari_kanvas)
        self.btn_layer.clicked.connect(self._ambil_dari_layer)
        self.btn_tempel.clicked.connect(self._tempel_aoi)

    def _muat_layer(self):
        self.cbo_layer.clear()
        for layer in QgsProject.instance().mapLayers().values():
            if layer.type() == QgsMapLayer.VectorLayer:
                self.cbo_layer.addItem(layer.name(), layer.id())

    def _perbarui_mode(self):
        self.wadah_aoi.setEnabled(self.rad_pakai_aoi.isChecked())

    def _ambil_dari_kanvas(self):
        self.rad_pakai_aoi.setChecked(True)
        try:
            aoi = modul_aoi.dari_kanvas(self._iface)
        except Exception as exc:
            self.lbl_aoi.setText(pesan_manusiawi(exc))
            return
        self._pasang_aoi(aoi)

    def _ambil_dari_layer(self):
        self.rad_pakai_aoi.setChecked(True)
        id_layer = self.cbo_layer.currentData()
        layer = QgsProject.instance().mapLayer(id_layer) if id_layer else None
        try:
            aoi = modul_aoi.dari_layer(
                layer, hanya_terpilih=self.chk_terpilih.isChecked()
            )
        except Exception as exc:
            self.lbl_aoi.setText(pesan_manusiawi(exc))
            return
        self._pasang_aoi(aoi)

    def _tempel_aoi(self):
        self.rad_pakai_aoi.setChecked(True)
        teks, setuju = QInputDialog.getMultiLineText(
            self,
            "Tempel AOI",
            "WKT atau GeoJSON (dianggap EPSG:4326):",
            "",
        )
        if not setuju:
            return
        try:
            aoi = modul_aoi.dari_teks(teks)
        except Exception as exc:
            self.lbl_aoi.setText(pesan_manusiawi(exc))
            return
        self._pasang_aoi(aoi)

    def _pasang_aoi(self, aoi):
        self._aoi = aoi
        batas = float(self._pengaturan.get("aoi_maks_derajat_persegi", 0.25))
        if aoi.melebihi(batas):
            self.lbl_aoi.setText(
                "%s — melewati batas %.2f°². Perkecil AOI atau pilih tanpa batasan AOI."
                % (aoi.ringkas(), batas)
            )
        else:
            self.lbl_aoi.setText("AOI siap: %s" % aoi.ringkas())

    def _terima(self):
        if self.rad_tanpa_aoi.isChecked():
            self.aoi_terpilih = None
            self.accept()
            return
        if self._aoi is None:
            self.lbl_aoi.setText(
                "Pilih AOI dulu (kanvas, layer, atau WKT/GeoJSON) atau pilih tanpa batasan AOI."
            )
            return
        batas = float(self._pengaturan.get("aoi_maks_derajat_persegi", 0.25))
        if self._aoi.melebihi(batas):
            self.lbl_aoi.setText(
                "AOI %.4f°² melewati batas %.2f°². Perkecil AOI atau pilih tanpa batasan AOI."
                % (self._aoi.luas_derajat(), batas)
            )
            return
        self.aoi_terpilih = self._aoi
        self.accept()
