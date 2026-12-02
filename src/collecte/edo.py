"""European Drought Observatory (Copernicus EMS): Combined Drought Indicator (CDI), 2022, Europe-wide grid.

Files: https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1/
(the old JRC mirror jeodpp.jrc.ec.europa.eu/.../DROUGHTOBS is no longer updated).
The .nc is NetCDF4 (HDF5): reading it needs h5py or netCDF4/xarray, which are not in requirements.txt (see docs/questions.md).
This collector downloads and caches the files and reports what it can read without new dependencies.

Run: python -m src.collecte.edo
"""

import zipfile

from src.collecte.common import DATA, download

BASE = "https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1"
FILES = ["cdinx_m_edo_20220101_20221221_t.nc", "cdinx_m_edo_20220101_20221221_t.zip", "README.txt"]
OUT = DATA / "edo"


def run():
    paths = {f: download(f"{BASE}/{f}", OUT / f) for f in FILES}
    nc = paths[FILES[0]]
    print(f"EDO CDI 2022 netCDF: {nc.stat().st_size} bytes, header {nc.read_bytes()[:4]!r} (b'\\x89HDF' = NetCDF4/HDF5)")
    with zipfile.ZipFile(paths[FILES[1]]) as z:
        print("EDO CDI 2022 zip contents:", [(i.filename, i.file_size) for i in z.infolist()][:20])
    try:
        import h5py  # noqa: F401  # not a listed dependency
        print("h5py available: the .nc can be parsed")
    except ImportError:
        print("h5py / netCDF4 not installed: values not extracted (download only)")


if __name__ == "__main__":
    run()
