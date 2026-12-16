"""Descarga fuentes en S3 reutilizando los descargadores locales."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import boto3
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    'aemet': 'download_aemet.py',
    'boe': 'download_boe_festivos.py',
    'copernicus': 'download_copernicus.py',
    'dgt': 'download_dgt.py',
    'ine': 'download_ine.py',
    'mitma': 'download_mitma.py',
}


def publish_weather(client, bucket, directory, path, frame=None):
    """Publica solo las series horarias, también al migrar ZIP o CDS locales."""
    import duckdb
    import download_copernicus as cds

    relative = path.relative_to(directory)
    if frame is None:
        period = tuple(path.stem.split('_'))
        if path.suffix == '.zip':
            frame = cds.read_grid(path, period)
        elif path.suffix == '.cds':
            series, _ = cds.read_hourly_asset(path, period)
            frame = series.assign(id_distrito=path.parent.name,
                                  hora_utc=series.index.strftime('%Y-%m-%dT%H:%M:%SZ'))
        else:
            raise ValueError(f'Se esperaba un ZIP o CDS: {path}')
    key = f'raw/copernicus/{relative.with_suffix(".parquet").as_posix()}'
    with TemporaryDirectory() as tmp, duckdb.connect() as con:
        parquet = Path(tmp) / 'series.parquet'
        con.register('series', frame)
        con.execute('COPY series TO ? (FORMAT PARQUET, COMPRESSION ZSTD)', [str(parquet)])
        client.upload_file(str(parquet), bucket, key)
    print(f's3://{bucket}/{key}: {len(frame)} filas', flush=True)


def upload(client, bucket, source, directory, files):
    for path in sorted(files):
        if source == 'copernicus':
            publish_weather(client, bucket, directory, path)
            continue
        relative = path.relative_to(directory).as_posix()
        key = f'raw/{source}/{relative}'
        client.upload_file(str(path), bucket, key)
        print(f's3://{bucket}/{key}', flush=True)


def main():
    load_dotenv(ROOT / '.env')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', choices=SOURCES)
    parser.add_argument('--bucket', default=os.environ.get('DUCKLAKE_S3_BUCKET'))
    parser.add_argument('--region', default=os.environ.get('AWS_REGION'))
    parser.add_argument('--from-local', nargs='+', metavar='PATH', help='Sube archivos ya descargados de esta fuente.')
    args, download_args = parser.parse_known_args()
    if not args.bucket or not args.region:
        parser.error('Configura DUCKLAKE_S3_BUCKET y AWS_REGION, o indica --bucket y --region.')
    if any(arg.split('=')[0] in ('--output', '--centroids') for arg in download_args):
        parser.error('La versión S3 gestiona --output y --centroids.')
    if args.from_local and download_args:
        parser.error('--from-local no admite opciones del descargador.')

    client = boto3.client('s3', region_name=args.region)
    if args.source == 'copernicus':
        sys.path.insert(0, str(ROOT / 'scripts/local'))
    if args.from_local:
        directory = ROOT / 'data' / args.source
        files = []
        for value in args.from_local:
            path = Path(value).resolve()
            if not path.is_relative_to(directory) or not path.is_file() or path.suffix == '.part':
                parser.error(f'Se esperaba un fichero final dentro de {directory}: {value}')
            files.append(path)
        upload(client, args.bucket, args.source, directory, files)
        return 0

    with TemporaryDirectory() as temporary:
        directory = Path(temporary) / args.source
        command = [sys.executable, str(ROOT / 'scripts/local' / SOURCES[args.source]), '--output', str(directory)]
        if args.source == 'copernicus':
            stem = 'zonificacion_distritos_centroides'
            for suffix in ('.shp', '.shx', '.dbf', '.prj', '.cpg'):
                name = stem + suffix
                client.download_file(args.bucket, f'raw/mitma/zonificación/zonificacion_distritos/{name}',
                                     str(Path(temporary) / name))
            command.extend(['--centroids', str(Path(temporary) / f'{stem}.shp')])
            if '--points' not in download_args and '--shard' not in download_args:
                import download_copernicus

                def restore(path):
                    key = f'raw/copernicus/{path.relative_to(directory).with_suffix(".parquet").as_posix()}'
                    try:
                        obj = client.head_object(Bucket=args.bucket, Key=key)
                    except client.exceptions.ClientError as error:
                        if error.response['Error']['Code'] not in ('404', 'NoSuchKey'):
                            raise
                        return False
                    if obj['ContentLength'] > 0:
                        print(f'Already published: s3://{args.bucket}/{key}', flush=True)
                        return True
                    return False

                def publish(path, frame):
                    publish_weather(client, args.bucket, directory, path, frame)

                return download_copernicus.main([*command[2:], *download_args], restore=restore, publish=publish)
        result = subprocess.run([*command, *download_args])
        files = [path for path in directory.rglob('*') if path.is_file() and path.suffix != '.part']
        upload(client, args.bucket, args.source, directory, files)
    return result.returncode


if __name__ == '__main__':
    sys.exit(main())
