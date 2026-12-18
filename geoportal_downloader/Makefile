# Geoportal Downloader — bantu pengembangan plugin QGIS
#
#   make zip       -> dist/geoportal_downloader-<versi>.zip (siap pasang)
#   make install   -> ekstrak zip ke profil QGIS default
#   make uji       -> uji offline registry/deteksi (tanpa QGIS)
#   make smoke     -> periksa semua portal di config/portals.json (jaringan)
#   make bersih    -> buang __pycache__, *.pyc, dan folder dist
#
# Profil QGIS bisa diganti: make install PROFIL="/path/profil/python/plugins"

NAMA    := geoportal_downloader
VERSI   := $(shell sed -n 's/^version=//p' metadata.txt | head -n 1)
PYTHON  ?= python
AKAR    := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
DIST    := $(AKAR)/dist
ZIP     := $(DIST)/$(NAMA)-$(VERSI).zip

ifeq ($(OS),Windows_NT)
  PROFIL_BAKU := $(APPDATA)/QGIS/QGIS3/profiles/default/python/plugins
else
  PROFIL_BAKU := $(HOME)/.local/share/QGIS/QGIS3/profiles/default/python/plugins
endif
PROFIL ?= $(PROFIL_BAKU)

.PHONY: semua bersih zip install uji smoke

semua: zip

bersih:
	@find $(AKAR) -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
	@find $(AKAR) -name '*.pyc' -delete 2>/dev/null || true
	@rm -rf $(DIST)


zip:
	@rm -rf $(DIST)/$(NAMA)
	@mkdir -p $(DIST)/$(NAMA)
	@(cd $(AKAR) && tar -cf - --exclude='dist' --exclude='__pycache__' --exclude='*.pyc' --exclude='*.log' --exclude='.git' --exclude='test' --exclude='logproses.md' --exclude='Makefile' .) | (cd $(DIST)/$(NAMA) && tar -xf -)
	@rm -rf $(DIST)/$(NAMA)/dist
	@cd $(DIST) && $(PYTHON) -m zipfile -c $(NAMA)-$(VERSI).zip $(NAMA)
	@rm -rf $(DIST)/$(NAMA)
	@echo "Zip siap: $(ZIP)"

install: zip
	@mkdir -p "$(PROFIL)"
	@rm -rf "$(PROFIL)/$(NAMA)"
	@cd "$(PROFIL)" && $(PYTHON) -m zipfile -e "$(ZIP)" .
	@echo "Terpasang di: $(PROFIL)/$(NAMA)"
	@echo "Mulai ulang QGIS, lalu aktifkan plugin di Pengaturan > Plugin > Terpasang."

uji:
	@cd $(AKAR) && $(PYTHON) test/uji_inti.py

smoke:
	@cd $(AKAR) && $(PYTHON) test/smoke_adapters.py
