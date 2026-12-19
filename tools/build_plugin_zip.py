"""Build a QGIS plugin ZIP with POSIX archive paths on every platform."""

from pathlib import Path
import configparser
import zipfile


ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "geoportal_downloader"
ROOT_FILES = ("__init__.py", "plugin.py", "metadata.txt", "README.md", "LICENSE")
PACKAGE_DIRS = ("adapters", "config", "core", "resources", "ui")


def main():
    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read(PLUGIN / "metadata.txt", encoding="utf-8")
    version = metadata["general"]["version"]
    destination = PLUGIN / "dist" / f"geoportal_downloader-{version}.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    files = [PLUGIN / name for name in ROOT_FILES]
    for name in PACKAGE_DIRS:
        files.extend(path for path in (PLUGIN / name).rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts
                     and path.suffix not in (".pyc", ".pyo", ".log"))
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            name = (Path(PLUGIN.name) / path.relative_to(PLUGIN)).as_posix()
            archive.write(path, name)
    print(destination)


if __name__ == "__main__":
    main()
