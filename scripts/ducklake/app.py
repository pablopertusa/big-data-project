"""Explorador DuckLake: uv run --locked streamlit run scripts/ducklake/app.py"""

import os
import sys
from pathlib import Path

import duckdb
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
if sys.path[0] != str(ROOT):
    sys.path.insert(0, str(ROOT))

from scripts.local.app import mostrar_demanda, mostrar_gravedad, mostrar_rutas


def conectar(con):
    load_dotenv(ROOT / '.env')
    bucket = os.environ['DUCKLAKE_S3_BUCKET']
    for extension in ('ducklake', 'postgres', 'httpfs', 'aws', 'spatial'):
        con.execute(f'INSTALL {extension}; LOAD {extension}')
    con.execute('CREATE TEMP SECRET s3 (TYPE s3, PROVIDER credential_chain, REGION ?, SCOPE ?)',
                [os.environ['AWS_REGION'], f's3://{bucket}/ducklake/movilidad/'])
    con.execute("""
        CREATE TEMP SECRET postgres (TYPE postgres, HOST ?, PORT 5432, DATABASE ?,
            USER ?, PASSWORD ?, SSLMODE 'verify-full', SSLROOTCERT ?)
    """, [os.environ['PGHOST'], os.environ['PGDATABASE'], os.environ['PGUSER'], os.environ['PGPASSWORD'],
          os.environ.get('PGSSLROOTCERT', 'system')])
    con.execute("""
        CREATE TEMP SECRET catalogo (TYPE ducklake, METADATA_PATH '',
            METADATA_PARAMETERS MAP {'TYPE': 'postgres', 'SECRET': 'postgres'})
    """)
    con.execute("ATTACH 'ducklake:catalogo' AS movilidad (READ_ONLY)")
    con.execute('USE movilidad')


@st.cache_data(ttl=300, max_entries=12, show_spinner=False)
def cartografia(_con, nivel, snapshot):
    return _con.execute("""
        SELECT id_zona, nombre, ST_X(punto) AS lon, ST_Y(punto) AS lat,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(poligono, 0.002)) AS geometria
        FROM gold.geografia_zona WHERE nivel = ? ORDER BY nombre, id_zona
    """, [nivel]).df()


def mostrar_perfiles(con, dias, patron):
    perfiles = con.execute("""
        SELECT h.fecha, h.hora, h.porcentaje
        FROM gold.perfil_diario h JOIN gold.patron_dia p USING (fecha)
        WHERE p.id_patron = ? ORDER BY h.hora, h.fecha
    """, [patron]).df()
    perfiles['fecha'] = perfiles.fecha.dt.strftime('%d/%m')
    st.line_chart(perfiles, x='hora', y='porcentaje', color='fecha',
                  x_label='Hora MITMA', y_label='% de viajes del día')
    st.dataframe(dias[dias.id_patron == patron], hide_index=True)
    tablas = con.sql("""
        SELECT count(*) FROM information_schema.tables
        WHERE table_schema = 'silver' AND table_name IN ('festivos', 'relacion_festivos')
    """).fetchall()[0][0]
    if tablas != 2:
        return
    festivos = con.execute("""
        SELECT p.fecha, f.nombre_festivo, count(DISTINCT r.id_zona) AS distritos_con_festivo
        FROM gold.patron_dia p JOIN silver.festivos f USING (fecha)
        JOIN silver.relacion_festivos r USING (id_festivo) WHERE p.id_patron = ?
        GROUP BY p.fecha, f.nombre_festivo ORDER BY p.fecha, f.nombre_festivo
    """, [patron]).df()
    if not festivos.empty:
        st.dataframe(festivos, hide_index=True)


def mostrar_explorador(con):
    # Una sola versión del catálogo durante el renderizado.
    con.begin()
    snapshot, = con.sql('SELECT max(snapshot_id) FROM movilidad.snapshots()').fetchall()[0]
    dias = con.sql('SELECT * FROM gold.patron_dia ORDER BY fecha').df()
    if dias.empty:
        st.info('No hay perfiles publicados.')
        return
    inicio = dias.fecha.min().strftime('%d/%m/%Y')
    fin = dias.fecha.max().strftime('%d/%m/%Y')
    st.caption(f'Día típico: {len(dias)} días con datos, entre {inicio} y {fin}.')
    seccion = st.radio('Análisis', ['Día típico', 'Demanda observada y esperada'], horizontal=True)
    if seccion == 'Demanda observada y esperada':
        mostrar_gravedad(con, lambda nivel: cartografia(con, nivel, snapshot))
        return
    grupos = sorted(int(p) for p in dias.id_patron.unique())
    filtros = st.columns(3)
    patron = filtros[0].selectbox('Patrón', grupos, index=grupos.index(int(dias.id_patron.mode()[0])),
                                  format_func=lambda p: f'P{p}')
    nivel = filtros[1].selectbox('Nivel territorial', ['distrito', 'municipio', 'gau'])
    hora = filtros[2].slider('Hora MITMA', 0, 23, 8)

    resumen = st.expander('Días, perfiles y festivos', on_change='rerun', key='resumen')
    if resumen.open:
        with resumen:
            mostrar_perfiles(con, dias, patron)

    zonas = cartografia(con, nivel, snapshot)
    if zonas.empty:
        st.info('No hay cartografía para este nivel territorial.')
        return
    rutas, demanda = st.tabs(['Origen–destino', 'Demanda'], on_change='rerun', key='vista')
    if rutas.open:
        with rutas:
            mostrar_rutas(con, patron, nivel, hora, zonas)
    if demanda.open:
        with demanda:
            mostrar_demanda(con, patron, nivel, hora, zonas)


def main():
    st.set_page_config(page_title='Movilidad · DuckLake', layout='wide')
    st.title('Movilidad · DuckLake')
    try:
        with duckdb.connect() as con:
            conectar(con)
            mostrar_explorador(con)
    except KeyError as exc:
        st.error(f'Falta la variable de entorno {exc}.')
    except duckdb.CatalogException:
        st.error('Faltan tablas. Ejecuta los notebooks de notebooks/ducklake hasta Gold.')
    except duckdb.Error:
        st.error('No se pudo consultar DuckLake. Comprueba el acceso de lectura a Neon y S3.')


if __name__ == '__main__':
    main()
