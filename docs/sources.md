# Data sources

All collectors live in `src/collecte/`, cache every download in `data/` (git-ignored) and never fetch the same file twice.
Run them from the repo root with the venv: `python -m src.collecte.<name> 79 86 17` (default départements: 79, 86, 17).
Collected on 2026-12-02 for Deux-Sèvres (79), Vienne (86) and Charente-Maritime (17).

## 1. Hub'Eau — piezometry (groundwater levels)
- **Collector:** `src/collecte/hubeau_piezometrie.py`
- **URL:** `https://hubeau.eaufrance.fr/api/v1/niveaux_nappes/stations` and `.../chroniques`
- **Parameters:** stations: `code_departement`, `size=5000`, `format=json`. Series: `code_bss`, `date_debut_mesure=2010-01-01`,
  `date_fin_mesure=2022-12-31`, `size=20000`.
- **Returns:** stations (code BSS, commune, coordinates, BDLISA aquifer codes, first/last measurement date, number of
  measurements); daily series (`date_mesure`, `niveau_nappe_eau` in m NGF, `profondeur_nappe`, qualification).
- **Coverage:** depends on the station, from the 1960s to today. We only download 2010-2022 for stations whose metadata spans
  2010-01-01 → 2022-12-01.
- **Result:** 79: 278 stations listed, 28 span 2010-2022, 21 continuous. 86: 63 listed, 34 span, 32 continuous. 17: 574 listed,
  103 span, 62 continuous. "Continuous" = a measurement on ≥ 90 % of days and no gap > 60 days (`summary_<d>.csv`).
- **Problems:** the station list includes closed and empty stations (e.g. `06115X0011/11` has no measurement at all). Stations
  with no start/end date in the metadata (2 in 79) are skipped, so the count can be slightly low.

## 2. Hub'Eau — hydrometry (river flows)
- **Collector:** `src/collecte/hubeau_hydrometrie.py`
- **URL:** `https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations` and `.../obs_elab`
- **Parameters:** stations: `code_departement`, `en_service=true`. Flows: `code_entite=<code_station>`, `grandeur_hydro_elab=QmnJ`
  (daily mean flow), `date_debut_obs_elab=2010-01-01`, `date_fin_obs_elab=2022-12-31`, `size=20000`.
- **Returns:** daily mean flow `resultat_obs_elab` **in l/s**, with status (validated / pre-validated) and quality.
- **Coverage:** per station from its opening date; 2010-2022 available for most stations in service.
- **Result:** stations in service with flow data 2010-2022: 79: 21 of 25; 86: 32 of 44; 17: 18 of 35.
- **Problems:** some listed stations hold only old data (e.g. `L211401002`: 2,315 days, all in 1981). Filter on `en_service`
  and on the 2022 day count (`n_days_2022` in `summary_<d>.csv`).

## 3. Hub'Eau — withdrawals (BNPE)
- **Collector:** `src/collecte/hubeau_prelevements.py`
- **URL:** `https://hubeau.eaufrance.fr/api/v1/prelevements/chroniques`
- **Parameters:** `code_departement`, `annee` (2012 → 2022, one call per year), `size=20000`.
- **Returns:** one row per withdrawal point and year: volume (m³), use (irrigation, drinking water, industry, energy…),
  water body type, coordinates, status and quality of the volume.
- **Coverage:** **yearly volumes only** (no monthly or daily data). 2012-2022 downloaded.
- **Result (2022, hm³):** irrigation 79: 19.89, 86: 29.33, 17: 41.55. Drinking water 79: 27.96, 86: 33.43, 17: 53.88.
- **Problems:** 86 reports 5,797 hm³ of "EAU TURBINEE (barrage)" (water passing through dams); exclude it from any total.
  Yearly granularity cannot show the summer peak.

## 4. VigiEau — alert zones, drought orders and restrictions
- **Collector:** `src/collecte/vigieau.py`
- **URL:** data.gouv.fr dataset `donnee-secheresse-vigieau` (resources resolved by title through
  `https://www.data.gouv.fr/api/1/datasets/donnee-secheresse-vigieau/`); zones zip
  `https://regleau.s3.gra.perf.cloud.ovh.net/geojson/zones_geojson_2022.zip`; PDFs on `regleau.s3.gra.perf.cloud.ovh.net`.
- **Parameters:** none (national files), filtered here on `departement`.
- **Returns:**
  - `arretes_2022.csv`: every restriction order touching 2022: number, start / end / signature dates, status, PDF link,
    framework order (id, number, dates, PDF), and its zones (id, type SUP/SOU, code, name, **level**:
    vigilance / alerte / alerte_renforcee / crise). Flattened per zone in `zone_levels_2022_<d>.csv`.
  - `arretes_cadre.csv`: framework orders (all years).
  - `restrictions.csv`: per zone, level and use, what is allowed (text), by user type (individual, business, local
    authority, farm). **This file reflects the orders in force now (2026), not 2022.**
  - `zones_2022/zones_arretes_en_vigueur_2022-08-15.geojson`: alert-zone polygons with the level and order in force that day
    (one file per day exists; we fetch only the days we need). Filtered copies `zones_<d>_2022-08-15.geojson`.
  - PDFs of each 2022 order and framework order for the chosen départements in `pdf/<d>/`.
- **Coverage:** orders from 2010 (`Arrêtés 2010…` CSVs, Propluvia era) to today; daily zone maps from 2013.
- **Result:** orders touching 2022: 79: 90, 86: 86, 17: 38 (29 / 27 / 21 alert zones). PDFs downloaded: 79: 155,
  86: 172, 17: 67. Zone polygons on 2022-08-15: 40 / 54 / 36 features (one feature per zone and type).
- **Problems:**
  - The 2022 zone maps are a single **6.3 GB zip**, one GeoJSON per day, compressed with **Deflate64**, which Python's `zipfile`
    cannot read. We read one member with HTTP range requests and extract it with the system `unzip` (Info-ZIP, Deflate64
    support on macOS). The S3 host drops long transfers, so bytes are fetched in 8 MB chunks with retries.
  - In the CSVs, a zone list is a JSON list, a bare value for a single zone, or empty: normalised in `as_list()`.
  - **24 PDF downloads return HTTP 403**, all framework orders, in fact two documents referenced by many orders: the Marais
    Poitevin framework orders `2022_DDT79_APC_SNMP` (79, id 29895, `ACIS_MP2022_20220503-signe.pdf`) and id 30036 (17,
    `ACI_MP2022_20220503.pdf`). Get them from the prefecture websites if needed.
  - **Most 2022 restriction orders are scanned images with no text layer** (79: 79 of 89 PDFs; 86: 66 of 69). Framework
    orders mostly have text (79: 6 of 9; 86: 6 of 6). The use-by-level rules are usually in the framework order; the
    restriction order mainly sets each zone's level. Reading scanned orders needs OCR (see `docs/questions.md`).
  - Article headings are not uniform ("Article 2 : …", "ARTICLE 2", numbered sub-sections 2.1…): extraction must handle this.
  - Propluvia's `all_zones.shp.zip` and `arretes_2022.csv` links (dataset `donnee-secheresse-propluvia`) return **404**.

## 5. Météo-France open data
- **Collector:** `src/collecte/meteofrance.py`
- **URL:** data.gouv.fr datasets `donnees-climatologiques-de-base-quotidiennes` (files
  `https://meteofrance.s3.sbg.io.cloud.ovh.net/data/synchro_ftp/BASE/QUOT/Q_<d>_previous-1950-2024_RR-T-Vent.csv.gz`) and
  `donnees-changement-climatique-sim-quotidienne` (`.../REF_CC/SIM/QUOT_SIM2_<year>.csv.gz`).
- **Parameters:** département number in the file name; SIM2 by year (2022 only so far).
- **Returns:** stations: daily rain `RR` (mm), temperatures `TN`/`TX`/`TM`, wind, per station (`NUM_POSTE`, lat/lon).
  SIM2: 8 km grid (`LAMBX`/`LAMBY`, hectometres, Lambert II étendu), daily rain `PRELIQ`, `ETP`, **soil wetness `SWI`**,
  `SSWI_10J`, drainage, runoff, root-zone water content.
- **Coverage:** stations 1950-2024 (+ 2025-2026 "latest" file); kept 2010-2022 in `quot_<d>_2010_2022.csv`. SIM2 from 1958, one
  file per year (~136 MB each).
- **Result:** stations with rain on ≥ 90 % of days 2010-2022: 79: 20 of 35; 86: 22 of 42; 17: 19 of 32. SIM2 2022: 104 / 143 /
  169 grid cells in the box of 79 / 86 / 17.
- **Problems:** SIM2 is filtered on the **bounding box of the département's weather stations**, not on the département
  polygon: it includes some cells of neighbouring départements. SIM2 for 2010-2021 not downloaded yet (≈ 1.6 GB).

## 6. European Drought Observatory (Copernicus EMS)
- **Collector:** `src/collecte/edo.py`
- **URL:** `https://drought.emergency.copernicus.eu/data/Drought_Observatories_datasets/EDO_Combined_Drought_Indicator/ver4-1-1/`
  file `cdinx_m_edo_20220101_20221221_t.nc` (and the `.zip` of GeoTIFFs).
- **Parameters:** none (Europe-wide file per year).
- **Returns:** Combined Drought Indicator (watch / warning / alert…), every 10 days (dekads), Europe grid. The zip holds one
  GeoTIFF per dekad (`cdinx_m_edo_20220101_t_410_z01.tif` …).
- **Coverage:** 2012 → 2026-11 in this version.
- **Result:** 2022 files downloaded (3.6 MB `.nc`, 4.0 MB zip). **Values not extracted.**
- **Problems:** the `.nc` is NetCDF4/HDF5 and the zip holds GeoTIFFs: reading either needs a library not in
  `requirements.txt` (`h5py` or `xarray`+`netCDF4` for the `.nc`; `rasterio` or `tifffile` for the GeoTIFFs). The old JRC
  mirror (`jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/DROUGHTOBS/`) says it is no longer updated; `drought.emergency.copernicus.eu/data/`
  root returns 404, the dataset folders work. Soil-moisture-anomaly folders were not found under the new path.
