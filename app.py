"""Explorador local: uv run --locked streamlit run app.py"""
import calendar
import json
from pathlib import Path

import duckdb
import streamlit as st
from keplergl._html_export import export_map_html
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle

BASE = Path(__file__).resolve().parent / 'data/processed/database.duckdb'


@st.cache_data(max_entries=3, show_spinner='Preparando cartografía…')
def cartografia(nivel, version_base):
    # La fecha de modificación invalida la caché cuando se reconstruye Gold.
    with duckdb.connect(str(BASE), read_only=True) as con:
        con.execute('LOAD spatial')
        return con.execute("""
            SELECT id_zona, nombre, ST_X(punto) AS lon, ST_Y(punto) AS lat,
                   ST_AsGeoJSON(ST_SimplifyPreserveTopology(poligono, 0.002)) AS geometria
            FROM gold.geografia_zona WHERE nivel = ? ORDER BY nombre, id_zona
        """, [nivel]).df()


def mapa_kepler(datos, capa, campos, centro=(-4, 39.5), zoom=4):
    configuracion = {
        'version': 'v1',
        'config': {
            'mapState': {'longitude': centro[0], 'latitude': centro[1], 'zoom': zoom},
            'mapStyle': {'styleType': 'positron'},
            'visState': {
                'layers': [capa],
                'interactionConfig': {'tooltip': {'enabled': True, 'fieldsToShow': {
                    'seleccion': [{'name': campo} for campo in campos]
                }}},
            },
        },
    }
    html = export_map_html({'seleccion': datos}, configuracion, read_only=True)
    # st.iframe(html) usa about:srcdoc: las capas se dibujan, pero no se cargan
    # las teselas de CARTO. Abrir el mismo documento con una URL local al navegador.
    documento_js = json.dumps(html, ensure_ascii=False).replace('<', r'\u003c')
    st.iframe(
        f"""<script>
        const mapa = new Blob([{documento_js}], {{type: 'text/html'}});
        location.replace(URL.createObjectURL(mapa));
        </script>""",
        height=640, alt=capa['config']['label'],
    )


def mostrar_rutas(con, patron, nivel, hora, zonas):
    nombres = (zonas.nombre + ' · ' + zonas.id_zona).set_axis(zonas.id_zona).to_dict()
    ids = list(nombres)
    madrid = zonas.loc[zonas.nombre == 'Madrid', 'id_zona']
    inicio = ids.index(madrid.iloc[0]) if not madrid.empty else 0
    origen = st.selectbox('Zona de origen', ids, index=inicio, format_func=nombres.get, key=f'origen_{nivel}')
    limite = st.slider('Número de destinos', 1, 50, 20)
    rutas = con.execute("""
        SELECT id_destino, viajes_medios FROM gold.flujo_od_horario
        WHERE id_patron = ? AND nivel = ? AND hora = ? AND id_origen = ?
        ORDER BY viajes_medios DESC, id_destino
    """, [patron, nivel, hora, origen]).df()
    externas = rutas[rutas.id_destino != origen].head(limite)
    punto = zonas.set_index('id_zona').loc[origen]
    if not externas.empty:
        destinos = zonas[['id_zona', 'nombre', 'lat', 'lon']].rename(columns={
            'id_zona': 'id_destino', 'nombre': 'destino', 'lat': 'lat_destino', 'lon': 'lon_destino',
        })
        externas = externas.merge(destinos, on='id_destino', validate='one_to_one').assign(
            origen=nombres[origen], lat_origen=punto.lat, lon_origen=punto.lon, hora=hora, id_patron=patron,
        )
        capa = {
            'id': 'rutas', 'type': 'arc',
            'config': {
                'dataId': 'seleccion', 'label': 'Rutas · viajes medios', 'color': [30, 100, 195],
                'columns': {'lat0': 'lat_origen', 'lng0': 'lon_origen', 'lat1': 'lat_destino', 'lng1': 'lon_destino'},
                'visConfig': {'targetColor': [230, 105, 35], 'sizeRange': [1, 12]},
            },
            'visualChannels': {'sizeField': {'name': 'viajes_medios', 'type': 'real'}, 'sizeScale': 'sqrt'},
        }
        mapa_kepler(externas, capa, ['origen', 'destino', 'hora', 'id_patron', 'viajes_medios'],
                    (punto.lon, punto.lat), 6)
        st.bar_chart(externas.assign(zona=externas.destino + ' · ' + externas.id_destino),
                     x='zona', y='viajes_medios', horizontal=True, sort='-viajes_medios')
    else:
        st.info('No hay viajes a otras zonas para esta selección.')
    curva = con.execute("""
        SELECT hora, viajes_emitidos_medios AS emitidos, viajes_recibidos_medios AS recibidos
        FROM gold.demanda_zona_horaria WHERE id_patron = ? AND nivel = ? AND id_zona = ? ORDER BY hora
    """, [patron, nivel, origen]).df().set_index('hora').reindex(range(24), fill_value=0)
    st.line_chart(curva, x_label='Hora MITMA', y_label='Viajes medios en la zona de origen')


def mostrar_demanda(con, patron, nivel, hora, cartografia):
    tipo = st.radio('Capa', ['Calor', 'Polígonos'], horizontal=True)
    medidas = ['emitidos', 'recibidos', 'saldo'] if tipo == 'Polígonos' else ['emitidos', 'recibidos']
    metrica = st.selectbox('Medida', medidas)
    demanda = con.execute("""
        SELECT id_zona, viajes_emitidos_medios AS emitidos, viajes_recibidos_medios AS recibidos
        FROM gold.demanda_zona_horaria WHERE id_patron = ? AND nivel = ? AND hora = ?
    """, [patron, nivel, hora]).df()
    zonas = cartografia.merge(demanda, on='id_zona', how='left', validate='one_to_one')
    zonas[['emitidos', 'recibidos']] = zonas[['emitidos', 'recibidos']].fillna(0)
    zonas['saldo'] = zonas.recibidos - zonas.emitidos
    campo = {'name': metrica, 'type': 'real'}
    if tipo == 'Calor':
        capa = {
            'id': 'calor', 'type': 'heatmap',
            'config': {'dataId': 'seleccion', 'label': metrica, 'columns': {'lat': 'lat', 'lng': 'lon'},
                       'visConfig': {'radius': 22, 'intensity': 1}},
            'visualChannels': {'weightField': campo, 'weightScale': 'linear'},
        }
        datos = zonas.drop(columns='geometria')
    else:
        if metrica == 'saldo':
            cortes = [-1000, -100, 0, 100, 1000, None]
            colores = ['#b2182b', '#ef8a62', '#fddbc7', '#d1e5f0', '#67a9cf', '#2166ac']
        else:
            cortes = [10, 100, 1000, 10000, None]
            colores = ['#eff3ff', '#bdd7e7', '#6baed6', '#3182bd', '#08519c']
        escala = {'name': 'Viajes por hora', 'type': 'custom', 'colors': colores,
                  'colorMap': list(zip(cortes, colores))}
        capa = {
            'id': 'poligonos', 'type': 'geojson',
            'config': {'dataId': 'seleccion', 'label': metrica, 'columns': {'geojson': '_geojson'},
                       'visConfig': {'colorRange': escala, 'stroked': False, 'filled': True}},
            'visualChannels': {'colorField': campo, 'colorScale': 'custom'},
        }
        features = []
        for fila in zonas.to_dict('records'):
            geometria = json.loads(fila.pop('geometria'))
            features.append({'type': 'Feature', 'geometry': geometria, 'properties': fila})
        datos = {'type': 'FeatureCollection', 'features': features}
    mapa_kepler(datos, capa, ['id_zona', 'nombre', 'emitidos', 'recibidos', 'saldo'])


def mostrar_patrones(con, dias, patron):
    colores = ['#0072B2', '#D55E00', '#009E73', '#875AA3', '#825500']
    fig = Figure(figsize=(8, 3))
    ax = fig.subplots()
    semanas = calendar.Calendar().monthdayscalendar(2023, 1)
    por_dia = dias.set_index(dias.fecha.dt.day)
    for fila, semana in enumerate(semanas):
        for columna, dia in enumerate(semana):
            if dia:
                grupo = por_dia.loc[dia, 'id_patron']
                ax.add_patch(Rectangle((columna, fila), 1, 1, color=colores[grupo - 1],
                                       alpha=1 if grupo == patron else 0.25))
                ax.text(columna + 0.5, fila + 0.5, f'{dia} · P{grupo}', ha='center', va='center')
    ax.set(xlim=(0, 7), ylim=(len(semanas), 0), yticks=[])
    ax.set_xticks([i + 0.5 for i in range(7)], ['Lu', 'Ma', 'Mi', 'Ju', 'Vi', 'Sá', 'Do'])
    ax.xaxis.tick_top()
    calendario, lineas = st.columns(2)
    calendario.pyplot(fig)
    curvas = con.sql("""
        SELECT hora, id_patron, sum(viajes_emitidos_medios) AS viajes
        FROM gold.demanda_zona_horaria WHERE nivel = 'distrito'
        GROUP BY hora, id_patron ORDER BY hora
    """).df().pivot(index='hora', columns='id_patron', values='viajes').add_prefix('P')
    lineas.line_chart(curvas, x_label='Hora MITMA', y_label='Viajes medios en España')
    seleccion = dias[dias.id_patron == patron]
    st.caption(f'P{patron}: {len(seleccion)} días. El color intenso señala las fechas seleccionadas.')
    perfiles = con.execute("""
        SELECT h.fecha, h.hora, h.porcentaje
        FROM gold.perfil_diario h JOIN gold.patron_dia p USING (fecha)
        WHERE p.id_patron = ? ORDER BY h.fecha, h.hora
    """, [patron]).df().pivot(index='hora', columns='fecha', values='porcentaje')
    figura = Figure(figsize=(9, 2.8), layout='constrained')
    eje = figura.subplots()
    eje.plot(perfiles.index, perfiles, color=colores[patron - 1], alpha=0.22)
    eje.plot(perfiles.index, perfiles.mean(axis=1), color=colores[patron - 1], linewidth=2.5)
    eje.set(title=f'P{patron}: perfiles diarios y media del grupo', xlabel='Hora MITMA', ylabel='% de viajes del día')
    st.pyplot(figura)
    with st.expander('Ver fechas, horas punta y festivos'):
        st.dataframe(seleccion, hide_index=True)
        st.dataframe(con.execute("""
            SELECT p.fecha, f.nombre_festivo, count(DISTINCT r.id_zona) AS distritos_con_festivo
            FROM gold.patron_dia p JOIN silver.festivos f USING (fecha)
            JOIN silver.relacion_festivos r USING (id_festivo) WHERE p.id_patron = ?
            GROUP BY p.fecha, f.nombre_festivo ORDER BY p.fecha, f.nombre_festivo
        """, [patron]).df(), hide_index=True)


def main():
    st.set_page_config(page_title='Movilidad en España', layout='wide')
    st.title('Movilidad en España')
    if not BASE.is_file():
        st.error('Falta la base local. Ejecuta los notebooks Bronze, Silver y Gold, en ese orden.')
        return
    with duckdb.connect(str(BASE), read_only=True) as con:
        try:
            dias = con.sql('SELECT * FROM gold.patron_dia ORDER BY fecha').df()
        except duckdb.CatalogException:
            st.error('Faltan los datos Gold. Ejecuta notebooks/gold.ipynb antes de abrir el explorador.')
            return
        grupos = sorted(int(p) for p in dias.id_patron.unique())
        filtros = st.columns(3)
        patron = filtros[0].selectbox('Patrón', grupos, index=grupos.index(int(dias.id_patron.mode()[0])),
                                      format_func=lambda p: f'P{p}')
        nivel = filtros[1].selectbox('Nivel territorial', ['municipio', 'distrito', 'gau'])
        hora = filtros[2].slider('Hora MITMA', 0, 23, 8)
        resumen = st.expander('Calendario y curvas de los patrones', on_change='rerun', key='resumen')
        if resumen.open:
            with resumen:
                mostrar_patrones(con, dias, patron)
        zonas = cartografia(nivel, BASE.stat().st_mtime_ns)
        rutas, demanda = st.tabs(['Origen–destino', 'Demanda'], on_change='rerun', key='vista')
        if rutas.open:
            with rutas:
                mostrar_rutas(con, patron, nivel, hora, zonas)
        if demanda.open:
            with demanda:
                mostrar_demanda(con, patron, nivel, hora, zonas)


if __name__ == '__main__':
    main()
