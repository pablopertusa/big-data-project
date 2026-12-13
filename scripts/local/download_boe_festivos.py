"""Descarga el cuadro de festivos laborales del BOE para el año indicado."""

import argparse
import csv
from pathlib import Path
import ssl
from urllib.request import urlopen
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[2]
# El BOE publica cada calendario el año anterior al de los festivos.
RESOLUTIONS = {
    2022: 'BOE-A-2021-17113',
    2023: 'BOE-A-2022-16755',
    2024: 'BOE-A-2023-22014',
}


def calendar_rows(document):
    def text(cell):
        return ' '.join(''.join(cell.itertext()).split())

    for table in document.findall('.//table'):
        headings = table.findall('./thead/tr')
        if not headings or text(headings[0][0]) != 'Fecha de las fiestas':
            continue
        header = [text(headings[0][0]), *(text(cell) for cell in headings[1])]
        rows = [[text(cell) for cell in row] for row in table.findall('./tbody/tr')]
        if len(header) != 20 or not rows or any(len(row) != len(header) for row in rows):
            raise ValueError('Estructura inesperada en el calendario del BOE.')
        return [header, *rows]
    raise ValueError('No se encontró el calendario en el documento del BOE.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--year', type=int, choices=RESOLUTIONS, default=2023,
                        help='Año de los festivos (por defecto: 2023).')
    parser.add_argument('--force', action='store_true', help='Volver a descargar aunque el CSV ya exista.')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/boe', help='Directorio de destino.')
    args = parser.parse_args()
    destination = args.output / f'calendario_festivos_{args.year}.csv'
    if destination.is_file() and not args.force:
        print(f'Ya existe: {destination}')
        return

    url = f'https://www.boe.es/diario_boe/xml.php?id={RESOLUTIONS[args.year]}'
    with urlopen(url, timeout=60, context=ssl._create_unverified_context()) as response:
        rows = calendar_rows(ElementTree.parse(response))
    args.output.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix('.csv.part')
    with temporary.open('w', encoding='utf-8-sig', newline='') as output:
        csv.writer(output, delimiter=';').writerows(rows)
    temporary.replace(destination)
    print(f'Descargado: {destination}')


if __name__ == '__main__':
    main()
