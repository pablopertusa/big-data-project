"""Consultas y lotes de Bronze. Las plantillas solo reciben rutas y valores validados."""

import re
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path
from string import Template


SQL_DIR = Path(__file__).parent / "sql" / "bronze"
ZONAS = "raw/mitma/zonificación"
SHAPES = ("zonificacion_distritos", "zonificacion_distritos_centroides")
DGT = {year: f"raw/dgt/DatosMunicipalesGeneral_{year}.xlsx" for year in (2022, 2023, 2024)}
TABLES = {
    "mitma": ["mitma_viajes", "mitma_pernoctaciones"],
    "zonificacion": ["mitma_zonificacion_distritos", "mitma_centroides_distritos",
                     "mitma_relacion_ine", "mitma_nombres_zonas"],
    "ine": ["ine_poblacion", "ine_nivel_estudios", "ine_relacion_actividad", "ine_renta",
            "ine_rama_actividad", "ine_municipios", "ine_provincias_ccaa"],
    "dgt": ["dgt_datos_municipales"],
    "boe": ["boe_calendario_festivos"],
    "copernicus": ["copernicus_horario"],
}


def checks(sources):
    return "\n".join(
        f"SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM bronze.{table} LIMIT 1) "
        f"THEN error('Tabla vacía: {table}') END;"
        for source in sources for table in TABLES[source]
    )


def extension(name):
    return (f"SET extension_directory='/tmp/bronze_ext'; "
            f"INSTALL {name} FROM 'https://extensions.duckdb.org'; LOAD {name};")


def render(source, base, **params):
    template = Template((SQL_DIR / f"{source}.sql").read_text(encoding="utf-8"))
    return template.substitute(base=base, stamp="current_timestamp::VARCHAR", zonas=ZONAS,
                               checks=checks([source]), excel=extension("excel"),
                               spatial=extension("spatial"), **params)


def sql_job(bucket, sql, cpu, memory):
    # El runner abre lake.main en otra base de Neon. Nunca escribir allí.
    prefix = f"""
        ATTACH 'ducklake:postgres:dbname=movilidad' AS movilidad
            (META_SECRET 'secreto_postgres', CREATE_IF_NOT_EXISTS false);
        USE movilidad;
        SET TimeZone='UTC';
        SELECT CASE WHEN NOT EXISTS (
            SELECT 1 FROM movilidad.options() WHERE option_name='data_path'
              AND rtrim(value, '/')='s3://{bucket}/ducklake/movilidad'
        ) THEN error('Ruta DuckLake incorrecta') END;
    """
    return {
        "environment": [{"name": "SQL_QUERY", "value": prefix + sql}],
        "resourceRequirements": [{"type": "VCPU", "value": str(cpu)},
                                 {"type": "MEMORY", "value": str(memory)}],
    }


def months(start, end):
    while start <= end:
        last = min(end, start.replace(day=monthrange(start.year, start.month)[1]))
        yield start, last
        start = last + timedelta(days=1)


def validate_inputs(keys, sources, start, end):
    required = set()
    if "mitma" in sources:
        for day in days(start, end):
            required.update(daily_key(name, day) for name in ("viajes", "pernoctaciones"))
    if "zonificacion" in sources:
        required.update(key for key, _ in shape_files())
        required.add(f"{ZONAS}/relacion_ine_zonificacionMitma.csv")
        for folder, name in (("distritos", "distritos"), ("municipios", "municipios"), ("GAU", "gaus")):
            required.add(f"{ZONAS}/zonificacion_{folder}/nombres_{name}.csv")
    if "dgt" in sources:
        required.update(DGT.values())
    if "ine" in sources:
        required.update(f"raw/ine/{table[4:]}.csv" for table in TABLES["ine"] if table != "ine_municipios")
        required.add("raw/ine/diccionario26.xlsx")
    if missing := sorted(required - keys):
        raise ValueError(f"Faltan {len(missing)} originales en S3: {missing[:5]}")
    weather = []
    if "copernicus" in sources:
        pending = set(days(start, end))
        assets = []
        for key in keys:
            match = re.fullmatch(r"raw/copernicus/(?:grid/)?[\w-]+/(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)\.parquet", key)
            if match:
                first, last = map(date.fromisoformat, match.groups())
                if last < start or first > end:
                    continue
                assets.append((first, last, key))
                pending.difference_update(days(max(first, start), min(last, end)))
        if pending:
            raise ValueError(f"Faltan Parquet de Copernicus desde {min(pending)}.")
        # A mayor posición, mayor prioridad: periodo corto, inicio reciente, serie puntual.
        assets.sort(key=lambda a: (a[0] - a[1], a[0], not a[2].startswith("raw/copernicus/grid/"), a[2]))
        for first, last in months(start, end):
            paths = [key for a, b, key in assets if a <= last and b >= first]
            weather.append([first.isoformat(), last.isoformat(), paths])
    calendars = sorted(k for k in keys if re.fullmatch(r"raw/boe/calendario_festivos_\d{4}\.csv", k))
    if "boe" in sources and not calendars:
        raise ValueError("No hay calendarios en raw/boe/")
    return calendars, weather


def days(first, last):
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def daily_key(name, day):
    return f"raw/mitma/por-distritos/{name}/diarios/{day:%Y%m%d}_{name.capitalize()}_distritos.csv.gz"


def shape_files():
    for stem in SHAPES:
        for ext in ("shp", "shx", "dbf", "prj", "cpg"):
            yield f"{ZONAS}/zonificacion_distritos/{stem}.{ext}", f"/tmp/{stem}.{ext}"


def copies(base, files):
    return "\n".join(f"COPY (SELECT content FROM read_blob('{base}/{key}')) TO '{dest}' (FORMAT BLOB);"
                     for key, dest in files)


def queries(plan):
    bucket = plan["bucket"]
    base = f"s3://{bucket}"
    jobs = []

    def add(source, label, cpu, memory, **params):
        query = render(source, base, **params)
        jobs.append({"job_name": f"bronze-{label}", "container_overrides": sql_job(bucket, query, cpu, memory)})

    if "mitma" in plan["sources"]:
        dates = days(date.fromisoformat(plan["start"]), date.fromisoformat(plan["end"]))
        for i in range(0, len(dates), 3):
            batch = dates[i:i+3]
            add("mitma", f"mitma-{batch[0]}", 4, 16384, dias=len(batch),
                viajes=[f"{base}/{daily_key('viajes', d)}" for d in batch],
                noches=[f"{base}/{daily_key('pernoctaciones', d)}" for d in batch])
    if "zonificacion" in plan["sources"]:
        add("zonificacion", "zonificacion", 2, 8192, shapes=copies(base, shape_files()))
    if "ine" in plan["sources"]:
        add("ine", "ine", 2, 8192)
    if "boe" in plan["sources"]:
        add("boe", "boe", 1, 2048, archivos=[f"{base}/{k}" for k in plan["calendars"]],
            anios=len(plan["calendars"]))
    if "dgt" in plan["sources"]:
        libros = copies(base, [(key, f"/tmp/{year}.xlsx") for year, key in DGT.items()])
        add("dgt", "dgt", 2, 8192, libros=libros, archivos=tuple(DGT.values()),
            **{f"archivo_{year}": key for year, key in DGT.items()})
    for first, last, keys in plan["weather"]:
        hours = (date.fromisoformat(last) - date.fromisoformat(first)).days * 24 + 24
        districts = plan["districts"]
        if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,31}", d) for d in districts):
            raise ValueError("Identificador de distrito no válido")
        add("copernicus", f"copernicus-{first}", 2, 8192, horas=hours,
            archivos=[f"{base}/{key}" for key in keys], inicio=first, fin=last,
            filtro=f"id_distrito IN {districts}" if districts else "TRUE", distritos=len(districts))
    return jobs
