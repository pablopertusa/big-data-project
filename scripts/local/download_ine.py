"""Descarga las fuentes del INE que utiliza la capa Bronze."""

import argparse
import csv
from datetime import UTC, datetime
from hashlib import file_digest
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
import re
from shutil import copyfileobj
import ssl
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


OUTPUT = Path(__file__).resolve().parents[2] / "data/ine"
CSV_URL = "https://www.ine.es/jaxiT3/files/t/es/csv_bd/{table}.csv"
CATALOG_URL = "https://www.ine.es/daco/daco42/codmun"
GEO = ("Total Nacional", "Provincias", "Municipios", "Secciones")
MEASURE = ("Periodo", "Total")
TABLES = {
    "poblacion": (65031, GEO + ("Sexo", "Lugar de nacimiento") + MEASURE),
    "nivel_estudios": (66593, GEO + ("País de nacimiento", "Nivel de formación alcanzado") + MEASURE),
    "relacion_actividad": (66595, GEO + ("País de nacimiento", "Relación con la actividad") + MEASURE),
    "rama_actividad": (70005, GEO + ("Sexo", "Actividad económica") + MEASURE),
    "renta": (30824, ("Municipios", "Distritos", "Secciones", "Indicadores de renta media") + MEASURE),
}
YEARS = ("2022", "2023", "2024")
PROVINCES = {f"{code:02d}" for code in range(1, 53)}
SECTION_CODE = re.compile(r"^[0-9]{10}( |$)")
CATALOG_HEADER = ("CODAUTO", "COMUNIDAD_AUTONOMA", "CPRO", "PROVINCIA")


def validate_table(path, columns):
    provinces_by_year = {year: set() for year in YEARS}
    section_index = columns.index("Secciones")
    year_index = columns.index("Periodo")
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source, delimiter="\t", strict=True)
        if tuple(next(rows, ())) != columns:
            raise ValueError("La cabecera del CSV no coincide con la esperada.")
        for row in rows:
            if len(row) != len(columns):
                raise ValueError(f"La fila {rows.line_num} tiene un número de campos incorrecto.")
            year = row[year_index]
            section = row[section_index]
            if year in provinces_by_year and SECTION_CODE.match(section):
                provinces_by_year[year].add(section[:2])

    for year, provinces in provinces_by_year.items():
        if missing := PROVINCES - provinces:
            codes = ", ".join(sorted(missing))
            raise ValueError(f"Faltan datos por sección censal en {year} para los códigos: {codes}.")


class CatalogRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("th", "td") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def write_provinces(response, path):
    parser = CatalogRows()
    charset = response.headers.get_content_charset() or "iso-8859-15"
    parser.feed(response.read().decode(charset))
    rows = [
        row for row in parser.rows
        if len(row) == 4 and row[0].isdigit() and row[2] in PROVINCES
    ]
    if len(rows) != len(PROVINCES) or {row[2] for row in rows} != PROVINCES:
        raise ValueError("El catálogo no contiene una fila para cada código provincial.")
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, delimiter=";")
        writer.writerow(CATALOG_HEADER)
        writer.writerows(rows)


def download(dataset, output, force):
    columns = None
    if dataset in TABLES:
        table, columns = TABLES[dataset]
        url = CSV_URL.format(table=table)
        destination = output / f"{dataset}.csv"
    elif dataset == "municipios":
        url = f"{CATALOG_URL}/diccionario26.xlsx"
        destination = output / "diccionario26.xlsx"
    else:
        url = f"{CATALOG_URL}/cod_ccaa_provincia.htm"
        destination = output / "provincias_ccaa.csv"

    if destination.exists() and not force:
        print(f"Ya existe: {destination}", flush=True)
        return

    print(f"Descargando {dataset}: {url}", flush=True)
    with TemporaryDirectory(dir=output) as directory:
        temporary = Path(directory) / destination.name
        with urlopen(url, timeout=60, context=ssl._create_unverified_context()) as response:
            last_modified = response.headers.get("Last-Modified", "no indicado")
            if dataset == "provincias_ccaa":
                write_provinces(response, temporary)
            else:
                with temporary.open("wb") as target:
                    copyfileobj(response, target, length=1024 * 1024)
                size = response.headers.get("Content-Length")
                if size is not None and temporary.stat().st_size != int(size):
                    raise ValueError("El tamaño descargado no coincide con Content-Length.")

        if columns:
            validate_table(temporary, columns)
        elif dataset == "municipios":
            with ZipFile(temporary) as workbook:
                if "xl/workbook.xml" not in workbook.namelist() or workbook.testzip() is not None:
                    raise ValueError("El Excel de municipios no es válido.")

        with temporary.open("rb") as source:
            checksum = file_digest(source, "sha256").hexdigest()
        temporary.replace(destination)
        timestamp = datetime.now(UTC).isoformat()
        print(f"Guardado: {destination} | UTC: {timestamp} | Last-Modified: {last_modified} | SHA-256: {checksum}")


def main():
    datasets = (*TABLES, "municipios", "provincias_ccaa")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets", nargs="+", choices=datasets, default=datasets,
                        help="Fuentes que se quieren descargar (por defecto, todas).")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Directorio de destino.")
    parser.add_argument("--force", action="store_true", help="Sustituir los archivos existentes tras validar la descarga.")
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    failed = False
    for dataset in dict.fromkeys(args.datasets):
        try:
            download(dataset, args.output, args.force)
        except (OSError, ValueError, HTTPException, csv.Error, BadZipFile) as error:
            print(f"Error en {dataset}: {error}", file=sys.stderr, flush=True)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
