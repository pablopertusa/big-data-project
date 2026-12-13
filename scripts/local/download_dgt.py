import argparse
from pathlib import Path
from shutil import copyfileobj
import ssl
from urllib.request import urlopen

base_url = (
    "https://www.dgt.es/export/sites/web-DGT/.galleries/downloads/"
    "dgt-en-cifras/informacion_municipal/Datos-municipales-general"
)


def main():
    parser = argparse.ArgumentParser(description="Descarga los Excel municipales de la DGT.")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[2] / "data/dgt")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for year in (2022, 2023, 2024):
        filename = f"DatosMunicipalesGeneral_{year}.xlsx"
        destination = args.output / filename
        temporary = destination.with_suffix(".xlsx.part")
        with urlopen(f"{base_url}/{filename}", timeout=60, context=ssl._create_unverified_context()) as response:
            with temporary.open("wb") as target:
                copyfileobj(response, target)
            size = response.headers.get("Content-Length")
            if size is not None and temporary.stat().st_size != int(size):
                raise ValueError(f"Descarga incompleta: {filename}")
        temporary.replace(destination)
        print(f"Descargado: {destination}")


if __name__ == "__main__":
    main()
