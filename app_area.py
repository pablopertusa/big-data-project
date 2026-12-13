"""Día típico dentro de un polígono: uv run --locked streamlit run app_area.py"""
import math

import duckdb
import streamlit as st

from app import ejecutar_app, mapa_arcos, mapa_poligonos


EJEMPLO = (
    'POLYGON ((-2.466431 39.031986, -2.477417 38.882481, -2.037964 38.775499, '
    '-1.532593 38.758367, -1.329346 39.00211, -1.543579 39.364032, '
    '-2.290649 39.3173, -2.466431 39.031986))'
)


@st.cache_data(max_entries=8, show_spinner='Seleccionando zonas…')
def zonas_del_area(_con, fuente, version, nivel, wkt):
    valida = _con.execute("""
        WITH area AS (SELECT TRY(ST_GeomFromText(?)) AS g)
        SELECT ST_GeometryType(g) = 'POLYGON' AND NOT ST_IsEmpty(g) AND ST_IsValid(g)
               AND ST_XMin(g) >= -180 AND ST_XMax(g) <= 180
               AND ST_YMin(g) >= -90 AND ST_YMax(g) <= 90 FROM area
    """, [wkt]).fetchone()[0]
    if not valida:
        raise ValueError('Introduce un POLYGON WKT válido y no vacío, en longitud y latitud (EPSG:4326).')
    return _con.execute("""
        SELECT id_zona, nombre, ST_X(punto) AS lon, ST_Y(punto) AS lat,
               ST_AsGeoJSON(ST_SimplifyPreserveTopology(poligono, 0.002)) AS geometria
        FROM gold.geografia_zona
        WHERE nivel = ? AND ST_Covers(ST_GeomFromText(?), punto)
        ORDER BY id_zona
    """, [nivel, wkt]).df()


def flujos_del_area(con, zonas, patron, nivel, hora):
    return con.execute("""
        WITH seleccion AS (SELECT unnest(?) AS id_zona)
        SELECT id_origen, id_destino, viajes_medios, hora, id_patron
        FROM gold.flujo_od_horario
        WHERE id_patron = ? AND nivel = ? AND hora = ?
          AND id_origen IN (SELECT id_zona FROM seleccion)
          AND id_destino IN (SELECT id_zona FROM seleccion)
    """, [zonas.id_zona.tolist(), patron, nivel, hora]).df()


def mostrar_area(con, fuente, version):
    try:
        grupos = con.sql('SELECT DISTINCT id_patron FROM gold.patron_dia ORDER BY id_patron').fetchall()
    except duckdb.CatalogException:
        st.error(f'Faltan los datos Gold. Ejecuta notebooks/{fuente}/gold.ipynb.')
        return
    if not grupos:
        st.info('No hay patrones publicados en esta base.')
        return

    with st.form('seleccion'):
        wkt = st.text_area('Polígono WKT (longitud latitud)', EJEMPLO)
        filtros = st.columns(3)
        patron = filtros[0].selectbox('Patrón', [p for p, in grupos], format_func=lambda p: f'P{p}')
        nivel = filtros[1].selectbox('Nivel territorial', ['municipio', 'distrito', 'gau'])
        hora = filtros[2].slider('Hora MITMA', 0, 23, 8)
        st.form_submit_button('Aplicar')

    try:
        zonas = zonas_del_area(con, fuente, version, nivel, wkt.strip())
    except ValueError as exc:
        st.warning(str(exc))
        return
    if zonas.empty:
        st.info('Ninguna zona de este nivel tiene su punto representativo dentro del polígono o en su borde.')
        return
    flujos = flujos_del_area(con, zonas, patron, nivel, hora)
    centro = ((zonas.lon.min() + zonas.lon.max()) / 2, (zonas.lat.min() + zonas.lat.max()) / 2)
    amplitud = max(zonas.lon.max() - zonas.lon.min(), 2 * (zonas.lat.max() - zonas.lat.min()), 0.25)
    zoom = max(1, min(10, math.log2(360 / amplitud)))
    arcos, poligonos = st.tabs(['Origen–destino', 'Polígonos'], on_change='rerun', key='vista_area')
    if arcos.open:
        with arcos:
            rutas = flujos.loc[flujos.id_origen != flujos.id_destino].copy()
            if rutas.empty:
                st.info('No hay viajes entre zonas distintas para esta selección.')
            else:
                puntos = zonas.set_index('id_zona')
                for lado in ('origen', 'destino'):
                    ids = rutas[f'id_{lado}']
                    rutas[lado] = ids.map(puntos.nombre) + ' · ' + ids
                    rutas[f'lat_{lado}'] = ids.map(puntos.lat)
                    rutas[f'lon_{lado}'] = ids.map(puntos.lon)
                mapa_arcos(rutas, centro, zoom)
    if poligonos.open:
        with poligonos:
            mapa_poligonos(zonas.assign(
                emitidos=zonas.id_zona.map(flujos.groupby('id_origen').viajes_medios.sum()),
                recibidos=zonas.id_zona.map(flujos.groupby('id_destino').viajes_medios.sum()),
            ), centro, zoom)


if __name__ == '__main__':
    ejecutar_app('Día típico por área', mostrar_area)
