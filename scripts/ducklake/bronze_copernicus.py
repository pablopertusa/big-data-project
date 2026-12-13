"""Decodifica GRIB y series puntuales; el job SQL resuelve los solapes y publica Bronze."""

import argparse
from datetime import date
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import boto3
import duckdb

from scripts.local.download_copernicus import read_grid, read_hourly_asset


def preparar(s3, bucket, inicio, fin, destino, distritos):
    paginas = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="raw/copernicus/")
    activos = []
    for pagina in paginas:
        for obj in pagina.get("Contents", []):
            key = obj["Key"]
            if not re.fullmatch(r"raw/copernicus/(?:grid/)?[\w-]+/\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d\.(?:zip|cds)", key):
                continue
            path = Path(key)
            primero, ultimo = map(date.fromisoformat, path.stem.split("_"))
            if primero > ultimo:
                raise ValueError(f"Intervalo invertido: {key}")
            if primero > fin or ultimo < inicio:
                continue
            if path.suffix == ".cds" and distritos and path.parent.name not in distritos:
                continue
            activos.append((primero, ultimo, path))
    if not activos:
        raise FileNotFoundError(f"No hay datos de Copernicus para {inicio} a {fin}")

    # Mismo orden que en Bronze: el último archivo prevalece por distrito y hora.
    activos.sort(key=lambda a: (a[0] - a[1], a[0], a[2].suffix == ".cds", a[2]))
    with TemporaryDirectory() as tmp, duckdb.connect() as con:
        con.execute("SET memory_limit='2GB'")
        con.execute("SET temp_directory = ?", [tmp])
        for prioridad, (primero, ultimo, path) in enumerate(activos):
            entrada = Path(tmp) / path.name
            s3.download_file(bucket, path.as_posix(), str(entrada))
            periodo = (primero.isoformat(), ultimo.isoformat())
            if path.suffix == ".zip":
                datos = read_grid(entrada, periodo)
            else:
                serie, _ = read_hourly_asset(entrada, periodo)
                datos = serie.assign(id_distrito=path.parent.name,
                                     hora_utc=serie.index.strftime("%Y-%m-%dT%H:%M:%SZ"))
            entrada.unlink()
            con.register("datos", datos)
            if prioridad == 0:
                con.execute("""CREATE TEMP TABLE activos AS
                    SELECT *, '' AS _archivo, 0 AS prioridad FROM datos LIMIT 0""")
            con.execute("""INSERT INTO activos BY NAME
                SELECT *, ? AS _archivo, ? AS prioridad FROM datos
                WHERE left(hora_utc, 10) BETWEEN ? AND ?
                AND (? OR id_distrito IN (SELECT unnest(?::VARCHAR[])))""",
                [path.as_posix(), prioridad, inicio.isoformat(), fin.isoformat(), not distritos, distritos])
            con.unregister("datos")
            del datos
        salida = Path(tmp) / "serie.parquet"
        con.execute("COPY activos TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(salida)])
        s3.upload_file(str(salida), bucket, destino)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bucket")
    parser.add_argument("inicio", type=date.fromisoformat)
    parser.add_argument("fin", type=date.fromisoformat)
    parser.add_argument("destino")
    parser.add_argument("distritos", nargs="*")
    args = parser.parse_args()
    if not args.destino.startswith("staging/bronze/copernicus/") or args.inicio > args.fin:
        parser.error("Destino o intervalo incorrecto")
    preparar(boto3.client("s3"), **vars(args))
