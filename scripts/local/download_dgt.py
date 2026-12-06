import argparse
from pathlib import Path
from urllib.request import urlretrieve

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
        urlretrieve(f"{base_url}/{filename}", temporary)
        temporary.replace(destination)
        print(f"Descargado: {destination}")


if __name__ == "__main__":
    main()
