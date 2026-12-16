"""Download hourly ERA5-Land for MITMA districts (default: 2022–2024)."""

import argparse
from calendar import monthrange
from contextlib import ExitStack
from datetime import date, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import BadZipFile, ZipFile, is_zipfile

import cdsapi
import eccodes as ec
import geopandas as gpd
import numpy as np
import pandas as pd
from requests import RequestException


ROOT = Path(__file__).resolve().parents[2]
CENTROIDS = ROOT / (
    "data/mitma/zonificación/zonificacion_distritos/zonificacion_distritos_centroides.shp"
)
OUTPUT = ROOT / "data/copernicus"
DATASET = "reanalysis-era5-land-timeseries"
GRID_DATASET = "reanalysis-era5-land"
# Includes islands and foreign MITMA centroids. Same grid for every selection.
AREA = [50.6, -18.2, 27.6, 7.7]
VARIABLES = {
    "2m_temperature": ("t2m", "2t"),
    "total_precipitation": ("tp",),
    "snowfall": ("sf",),
    "10m_u_component_of_wind": ("u10", "10u"),
    "10m_v_component_of_wind": ("v10", "10v"),
}
FULL_PERIOD = ("2022-01-01", "2024-12-31")
ASSET_ERRORS = (ValueError, OSError, BadZipFile)
QUEUE_RETRY_DELAYS = (60, 120, 240, 480, 900)


def read_centroids(path=CENTROIDS):
    districts = gpd.read_file(path)
    ids = districts["ID"].astype("string")
    if ids.isna().any() or not ids.str.fullmatch(r"[A-Za-z0-9_-]+").all() or not ids.is_unique:
        raise ValueError("MITMA district IDs must be nonempty, unique and safe as directory names.")
    if districts.crs is None or not districts.geom_type.eq("Point").all():
        raise ValueError("MITMA centroid file must contain points with a defined CRS.")
    points = districts.to_crs("EPSG:4326")
    if not (points.geometry.x.between(-180, 180) & points.geometry.y.between(-90, 90)).all():
        raise ValueError("Invalid MITMA centroid coordinates.")
    return dict(zip(ids, zip(points.geometry.y, points.geometry.x), strict=True))


def asset_path(output, district, period):
    start, end = period
    # Keep the original CDS response, which may be a CSV or a ZIP of group CSVs.
    return output / district / f"{start}_{end}.cds"


def split_period(period):
    """Split at year boundaries, or bisect shorter requests rejected by CDS."""
    start, end = map(date.fromisoformat, period)
    if start.year != end.year:
        return [
            (max(start, date(year, 1, 1)).isoformat(), min(end, date(year, 12, 31)).isoformat())
            for year in range(start.year, end.year + 1)
        ]
    if start == end:
        return []
    middle = start + (end - start) // 2
    return [(period[0], middle.isoformat()), ((middle + timedelta(days=1)).isoformat(), period[1])]


def expected_hours(period):
    start, end = period
    return pd.date_range(start, pd.Timestamp(end) + pd.Timedelta(hours=23), freq="h", tz="UTC")


def read_hourly_asset(path, period):
    """Validate a CDS point response; return UTC-indexed values and count missing hours."""
    expected = expected_hours(period)
    columns = {}
    observed = expected
    with ExitStack() as stack:
        if is_zipfile(path):
            archive = stack.enter_context(ZipFile(path))
            sources = (archive.open(member) for member in archive.namelist() if member.lower().endswith(".csv"))
        else:
            sources = (path.open("rb") for _ in range(1))
        for source in sources:
            with source:
                frame = pd.read_csv(source)
            time_column = next((name for name in ("time", "valid_time") if name in frame), None)
            if time_column is None or frame.empty:
                raise ValueError(f"{path.name}: no hourly timestamps")
            times = pd.DatetimeIndex(pd.to_datetime(frame[time_column], format="ISO8601", utc=True))
            if not times.is_unique or not times.isin(expected).all():
                raise ValueError(f"{path.name}: duplicate or out-of-period/non-hourly timestamps")
            observed = observed.intersection(times)
            for variable, aliases in VARIABLES.items():
                names = [name for name in (variable, *aliases) if name in frame]
                if not names:
                    continue
                if variable in columns or len(names) != 1:
                    raise ValueError(f"{path.name}: duplicate variable {variable}")
                values = pd.to_numeric(frame[names[0]], errors="raise").astype("float64")
                columns[variable] = pd.Series(values.array, index=times).replace(
                    [float("inf"), -float("inf")], float("nan")
                )
    if missing := VARIABLES.keys() - columns.keys():
        raise ValueError(f"{path.name}: missing variables: {', '.join(sorted(missing))}")
    # Keep absent hours as NULL, not zero, and distinguish them from missing values.
    return pd.DataFrame(columns, index=expected)[list(VARIABLES)], len(expected.difference(observed))


def retrieve_with_backoff(client, request, district, dataset=DATASET):
    # CDS also reports a full dataset queue as HTTP 400, not just 429.
    for attempt in range(len(QUEUE_RETRY_DELAYS) + 1):
        try:
            return client.retrieve(dataset, request)
        except RequestException as error:
            response = error.response
            message = str(error).lower()
            if response is not None:
                message += response.text.lower()
            saturated = (
                (response is not None and response.status_code == 429)
                or "maximum number queued requests" in message
                or "maximum number of queued requests" in message
                or "too many requests" in message
            )
            if not saturated or attempt == len(QUEUE_RETRY_DELAYS):
                raise
            delay = QUEUE_RETRY_DELAYS[attempt]
            if response is not None:
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    delay = max(delay, int(retry_after))
            print(f"[{district}] CDS queue full; retry {attempt + 1}/{len(QUEUE_RETRY_DELAYS)} "
                  f"in {delay}s.", flush=True)
            time.sleep(delay)


def fetch_period(client, district, point, period, output, *, overwrite):
    target = asset_path(output, district, period)
    if target.is_file() and not overwrite:
        try:
            read_hourly_asset(target, period)
        except ASSET_ERRORS as error:
            print(f"[{district}] Redownloading invalid file: {error}", file=sys.stderr)
        else:
            print(f"[{district}] Already downloaded: {target.name}", flush=True)
            return
    latitude, longitude = point
    request = {
        "variable": list(VARIABLES),
        "location": {"latitude": latitude, "longitude": longitude},
        "date": ["/".join(period)],
        "data_format": "csv",
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    print(f"[{district}] Requesting {' / '.join(period)}", flush=True)
    try:
        retrieve_with_backoff(client, request, district).download(str(partial))
        _, missing_hours = read_hourly_asset(partial, period)
        partial.replace(target)
        print(f"[{district}] Saved {target.name} (missing hours: {missing_hours})", flush=True)
    finally:
        partial.unlink(missing_ok=True)


def download_district(client, district, point, output, *, period=FULL_PERIOD, overwrite):
    full = asset_path(output, district, period)
    parts = split_period(period)
    if full.is_file() or not any(asset_path(output, district, part).is_file() for part in parts):
        try:
            fetch_period(client, district, point, period, output, overwrite=overwrite)
            return
        except RequestException as error:
            if not parts or "cost limits exceeded" not in str(error).lower():
                raise
            print(f"[{district}] Request too large; splitting {period}.", flush=True)
    for part in parts:
        download_district(client, district, point, output, period=part, overwrite=overwrite)
    # A full file that was invalid or explicitly refreshed must not mask the annual files.
    full.unlink(missing_ok=True)


def monthly_periods(period):
    start, end = map(date.fromisoformat, period)
    while start <= end:
        last = min(end, start.replace(day=monthrange(start.year, start.month)[1]))
        yield start.isoformat(), last.isoformat()
        start = last + timedelta(days=1)


def grid_request(start, end, previous=False):
    return {
        "variable": ["total_precipitation", "snowfall"] if previous else list(VARIABLES),
        "year": [start[:4]], "month": [start[5:7]],
        "day": [f"{d:02}" for d in range(int(start[8:]), int(end[8:]) + 1)],
        "time": ["23:00"] if previous else [f"{h:02}:00" for h in range(24)],
        "area": AREA, "data_format": "grib", "download_format": "unarchived",
    }


def read_grid(path, period, points=None):
    """Read an area bundle into a time-major frame, preserving the ERA5-Land mask."""
    hours = expected_hours(period)
    with ZipFile(path) as archive, TemporaryDirectory() as tmp:
        coords = json.loads(archive.read("centroids.json"))
        if not coords or (points is not None and coords != {k: list(v) for k, v in points.items()}):
            raise ValueError("Unexpected MITMA centroids")
        lat, lon = np.array(list(coords.values())).T
        x = np.rint((lon - AREA[1]) * 10).astype(int)
        y = np.rint((AREA[0] - lat) * 10).astype(int)
        width = round((AREA[3] - AREA[1]) * 10) + 1
        height = round((AREA[0] - AREA[2]) * 10) + 1
        if not ((x >= 0) & (x < width) & (y >= 0) & (y < height)).all():
            raise ValueError("Centroid outside the requested ERA5-Land area")
        fields = {}
        for member in ("previous.grib", "hourly.grib"):
            with open(archive.extract(member, tmp), "rb") as stream:
                while (g := ec.codes_grib_new_from_file(stream)) is not None:
                    try:
                        def get(key):
                            return ec.codes_get(g, key)

                        if (get("gridType") != "regular_ll" or get("scanningMode") != 0
                                or (get("Ni"), get("Nj")) != (width, height)
                                or get("latitudeOfFirstGridPointInDegrees") != AREA[0]
                                or not np.isclose(get("longitudeOfFirstGridPointInDegrees") % 360, AREA[1] % 360)
                                or get("iDirectionIncrementInDegrees") != 0.1
                                or get("jDirectionIncrementInDegrees") != 0.1):
                            raise ValueError("Unexpected ERA5-Land grid")
                        name = get("shortName")
                        hour = f'{get("validityDate")}{get("validityTime"):04}'
                        if (name, hour) in fields:
                            raise ValueError(f"Duplicate {name} at {hour}")
                        if name in ("tp", "sf") and (
                            get("stepType") != "accum" or get("endStep") != (int(hour[8:10]) or 24)
                        ):
                            raise ValueError(f"Unexpected accumulation at {hour}")
                        ec.codes_set(g, "missingValue", -1e20)
                        values = ec.codes_get_values(g).reshape(height, width)[y, x]
                        values[values < -1e19] = np.nan
                        fields[name, hour] = values
                    finally:
                        ec.codes_release(g)

    times = hours.insert(0, hours[0] - pd.Timedelta(hours=1)).strftime("%Y%m%d%H%M")
    columns = {}
    for variable, aliases in VARIABLES.items():
        name = aliases[-1]
        accum = name in ("tp", "sf")
        try:
            data = np.stack([fields.pop((name, t)) for t in (times if accum else times[1:])])
        except KeyError as error:
            raise ValueError(f"Missing ERA5-Land field {error}") from error
        if accum:
            # At 00 UTC the forecast ends at step 24; 01 UTC starts a new cycle.
            data = np.where((hours.hour == 1)[:, None], data[1:], np.diff(data, axis=0))
        columns[variable] = data.ravel()
    if fields:
        raise ValueError("Unexpected fields outside requested period")
    return pd.DataFrame({
        "id_distrito": np.tile(list(coords), len(hours)),
        "hora_utc": np.repeat(hours.strftime("%Y-%m-%dT%H:%M:%SZ").to_numpy(), len(coords)),
        **columns,
    })


def download_grid(client, points, period, output, overwrite, restore=None, publish=None):
    manifest = json.dumps(points, sort_keys=True)
    target = output / "grid" / sha256(manifest.encode()).hexdigest()[:16] / f"{'_'.join(period)}.zip"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite:
        if restore and restore(target):
            return
        if target.is_file():
            try:
                read_grid(target, period, points)
            except (*ASSET_ERRORS, KeyError, ec.CodesInternalError) as error:
                print(f"Invalid grid: {error}", flush=True)
            else:
                print(f"Already downloaded: {target}", flush=True)
                return
    prev = (date.fromisoformat(period[0]) - timedelta(days=1)).isoformat()
    print(f"Requesting area {period}", flush=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        partial = Path(tmp) / "grid.part"
        with ZipFile(partial, "w") as archive:
            archive.writestr("centroids.json", manifest)
            for name, request in [("hourly.grib", grid_request(*period)),
                                  ("previous.grib", grid_request(prev, prev, previous=True))]:
                file = Path(tmp) / name
                retrieve_with_backoff(client, request, name, GRID_DATASET).download(str(file))
                archive.write(file, name)
        frame = read_grid(partial, period, points)
        print(f"Validated {len(frame)} district-hours; missing temperature: "
              f"{frame['2m_temperature'].isna().sum()}", flush=True)
        if publish:
            publish(target, frame)
        else:
            partial.replace(target)


def main(argv=None, *, restore=None, publish=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, help="First day (YYYY-MM-DD, inclusive).")
    parser.add_argument("--end", type=date.fromisoformat, help="Last day (YYYY-MM-DD, inclusive).")
    parser.add_argument("--district", action="append", help="Only this MITMA ID; repeat for multiple districts.")
    parser.add_argument("--shard", nargs=2, type=int, metavar=("INDEX", "COUNT"),
                        help="Process one of COUNT disjoint batches of sorted district IDs (zero-based).")
    parser.add_argument("--dry-run", action="store_true", help="List the scope without contacting the CDS.")
    parser.add_argument("--overwrite", action="store_true", help="Refresh previously downloaded assets.")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--centroids", type=Path, default=CENTROIDS)
    parser.add_argument("--points", action="store_true", help="Use legacy per-district CDS time series.")
    args = parser.parse_args(argv)
    if (args.start is None) != (args.end is None):
        parser.error("Provide both --start and --end.")
    if args.start and args.start > args.end:
        parser.error("--start must not be later than --end.")
    period = (args.start.isoformat(), args.end.isoformat()) if args.start else FULL_PERIOD
    districts = read_centroids(args.centroids)
    if args.district:
        if unknown := set(args.district) - districts.keys():
            parser.error(f"Unknown MITMA district IDs: {', '.join(sorted(unknown))}")
        districts = {district: districts[district] for district in dict.fromkeys(args.district)}
    if args.shard:
        index, count = args.shard
        if not 0 <= index < count:
            parser.error("--shard requires 0 <= INDEX < COUNT.")
        districts = {district: districts[district] for district in sorted(districts)[index::count]}
    print(f"MITMA districts selected: {len(districts):,}. Period: {period[0]} to {period[1]}")
    if not args.points and not args.shard:
        client = None if args.dry_run else cdsapi.Client(verify=False)
        for window in monthly_periods(period):
            if args.dry_run:
                print(f"ERA5-Land area {AREA}: {window} + previous 23:00 UTC")
            else:
                download_grid(client, districts, window, args.output, args.overwrite, restore, publish)
        return 0
    if args.dry_run:
        present = sum(asset_path(args.output, district, period).is_file() for district in districts)
        print(f"Exact local files (not validated): {present:,}. Destination: {args.output}")
        return 0

    client = cdsapi.Client(verify=False)
    failed = []
    for district, point in sorted(districts.items()):
        try:
            download_district(client, district, point, args.output, period=period, overwrite=args.overwrite)
        except (RequestException, *ASSET_ERRORS) as error:
            message = str(error).lower()
            if "401 client error" in message or (
                "403 client error" in message and "cost limits exceeded" not in message
            ):
                print(f"CDS access denied; stopping: {error}", file=sys.stderr)
                return 1
            print(f"[{district}] Failed: {error}", file=sys.stderr, flush=True)
            failed.append(district)
    print(f"Districts completed: {len(districts) - len(failed):,}; failed: {len(failed):,}")
    if failed:
        print(f"Failed district IDs: {', '.join(failed)}", file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\nDownload interrupted. Run the same command to resume.")
