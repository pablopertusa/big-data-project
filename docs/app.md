# Explorador de movilidad en España

La aplicación permite explorar **cómo se repartieron los viajes a lo largo del día en enero de 2023**. Compara días con perfiles horarios similares y muestra los desplazamientos entre zonas españolas en tres escalas: distrito MITMA, municipio MITMA y gran área urbana (GAU).

También compara, por año, los viajes observados con la demanda esperada según población, actividad económica y distancia.

## Arranque local

Desde la raíz del proyecto:

```bash
uv sync --locked
uv run --locked streamlit run app.py
```

Abre la dirección local que muestra Streamlit (normalmente `http://localhost:8501`). Si ya tienes `data/processed/database.duckdb` con Gold cargado, no necesitas abrir Jupyter. En una instalación nueva, primero descarga los datos de entrada y ejecuta [Bronze](../notebooks/local/bronze.ipynb), [Silver](../notebooks/local/silver.ipynb) y [Gold](../notebooks/local/gold.ipynb), en ese orden.

[`app.py`](../app.py) usa la base local por defecto (`--base local`). Para consultar DuckLake, configura el acceso en el [`.env` del proyecto](ducklake.md) y arranca con `uv run --locked streamlit run app.py -- --base ducklake`. Ambas conexiones son de solo lectura y comparten consultas, filtros y mapas. Los resultados dependen de los datos publicados en la base seleccionada. Los mapas de kepler.gl necesitan conexión a internet para cargar sus librerías y el fondo de CARTO.

## Día típico

Elige **patrón, nivel territorial y hora** en la parte superior. Un patrón agrupa fechas con una distribución horaria similar. Por ejemplo, la cifra de una ruta a las 08:00 es la media de viajes en esa franja **entre todos los días del patrón**, no el total del mes.

| Vista | Qué puedes hacer | Cómo leerla |
|---|---|---|
| **Origen–destino** | Seleccionar un origen y cuántos destinos mostrar. | El arco va del origen azul al destino naranja; el grosor y el ranking indican el volumen medio. Los viajes que empiezan y terminan en la misma zona cuentan como emitidos, pero se muestran aparte porque el arco tendría ambos extremos en el mismo punto. La curva inferior compara salidas y llegadas de la zona a lo largo del día. |
| **Polígonos** | Colorear las zonas por viajes emitidos, recibidos o saldo. | Los intervalos son fijos para comparar horas. Un saldo positivo significa que llegan más viajes de los que salen. |
| **Calendario y curvas de los patrones** | Desplegar el panel para ver las fechas de cada grupo, las horas punta, los festivos por ámbito. | La curva de demanda muestra cantidades de viajes; las curvas de perfil muestran qué **porcentaje del día** corresponde a cada hora. Así se distingue el volumen de la forma del patrón. |

**Ejemplo:** selecciona municipio, las 08:00 y Madrid como origen. En **Origen–destino** verás hacia dónde se viaja desde Madrid. Cambia a **Polígonos → saldo** para identificar qué municipios reciben más viajes de los que emiten a esa misma hora.

## App de día típico por área

```bash
uv run --locked streamlit run app_area.py
# Con DuckLake:
uv run --locked streamlit run app_area.py -- --base ducklake
```

Introduce un `POLYGON` WKT en longitud y latitud (EPSG:4326), elige patrón, nivel y hora, y pulsa **Aplicar**. Se usa el punto representativo existente en `gold.geografia_zona.punto`: si está dentro del WKT o en el borde, entra la zona completa. Las zonas no se recortan ni se prorratean sus viajes por superficie.

Las dos vistas parten de `gold.flujo_od_horario`: **medias por patrón y hora** de la base elegida. Solo se incluyen flujos con ambos extremos en las zonas seleccionadas. **Origen–destino** dibuja todos los arcos entre zonas distintas, sin elegir origen ni limitar destinos. **Polígonos** suma esos flujos por origen (emitidos) y por destino (recibidos), incluyendo también los viajes dentro de una misma zona. El saldo es recibidos menos emitidos. Por ejemplo, si A y B están dentro y C fuera, 100 viajes de A a B y 50 de A a C cuentan como 100 emitidos por A.

## Demanda observada y esperada

En **Análisis**, selecciona esta sección y elige año, nivel y sentido (emitidos o recibidos). Se usan los totales publicados en los días disponibles del año, sin extrapolación. No se incluyen rutas internas al nivel seleccionado. La actividad económica aproxima el número de ocupados residentes ponderado por la renta bruta media por persona: no mide puestos de trabajo en destino.

**Balance por zona** muestra la diferencia entre viajes estimados y observados, agrupada por origen (emitidos) o destino (recibidos). En **Origen -> destinos** se elige un origen y se muestran hasta 50 destinos ordenados por diferencia absoluta. El grosor del arco representa esa magnitud; el rojo indica menos viajes observados de los estimados y el azul, más.

Para conocer las fuentes, los filtros y el cálculo de cada indicador, consulta el [linaje de datos](linaje-datos.md#gold-día-típico-de-movilidad).
