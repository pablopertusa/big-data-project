# Linaje de datos de Bronze, Silver y Gold

Este documento recoge el origen, la carga y la transformación de las **16 tablas Bronze, 13 tablas Silver y 6 tablas y una vista Gold** del proyecto. Para cada tabla se indica qué representa una fila y qué buscar cuando falten datos, cambien los totales o falle un cruce.

- [Bronze: fuentes y carga](#bronze)
- [Silver: cruces y transformaciones](#silver)
- [Gold: día típico de movilidad](#gold-día-típico-de-movilidad)
- [Cobertura observada en la base local](#cobertura-observada-en-la-base-local)
- [Puntos de mejora para la trazabilidad](#puntos-de-mejora-para-la-trazabilidad)

## Alcance y soporte

El flujo parte de ficheros locales bajo `data/`. [`notebooks/local/bronze.ipynb`](../notebooks/local/bronze.ipynb) los lee y los carga en el esquema `bronze` de `data/processed/database.duckdb`. [`notebooks/local/silver.ipynb`](../notebooks/local/silver.ipynb) usa esa misma base para transformar los datos y exporta un CSV con cabecera por tabla en `data/silver/`. Las entradas de Bronze son las rutas descritas aquí; los ficheros que puedan existir en `data/bronze/` no forman parte de esa carga. [`notebooks/local/inspeccion_silver.ipynb`](../notebooks/local/inspeccion_silver.ipynb) consulta tablas existentes en modo de solo lectura.

La unidad territorial de análisis es el **distrito MITMA**. El intervalo objetivo es **2022–2024**, ambos inclusive, pero un filtro temporal no garantiza que la fuente cubra todos los días, años o distritos. Se distingue entre las reglas del código y la cobertura comprobada en la base local, que puede proceder de distintas ejecuciones.

## Bronze

Bronze conserva la granularidad de cada entrada. Los lectores tabulares guardan los campos como texto para preservar ceros iniciales, categorías y formatos numéricos originales. En los CSV configurados con `nullstr = ''`, una celda vacía se carga como `NULL`; los marcadores literales como `NA` se conservan. Hay dos tratamientos adicionales: la geometría de MITMA se serializa en WKT y las series de Copernicus se validan y se alinean a una rejilla horaria antes de almacenarse.

Cada fila lleva `_archivo` (ruta de la entrada de carga relativa a la raíz del proyecto) y `_timestamp` (hora UTC de carga, guardada como texto). El segundo campo identifica un lote o activo procesado, no la fecha del dato ni su fecha de publicación.

### MITMA: movilidad y zonificación

La fuente común es el [repositorio público de movilidad de MITMA](https://mitma-movilidad-v2.s3.eu-west-1.amazonaws.com). [`scripts/local/download_mitma.py`](../scripts/local/download_mitma.py) descarga los originales, sin transformarlos ni extraerlos, y comprueba el tamaño de cada descarga nueva frente al catálogo antes de publicarla en `data/mitma/`. La documentación del proveedor disponible entre los auxiliares incluye `LEEME_Especificaciones_indicadores_OpenDataMovilidad.xlsx`.

#### `bronze.mitma_viajes`

- **Entrada y grano:** `data/mitma/por-distritos/viajes/diarios/YYYYMMDD_Viajes_distritos.csv.gz`. Una fila es un registro de la matriz publicada para un día, una franja horaria, un origen y un destino, con sus desgloses. Conserva distancia por intervalos, actividades, indicadores de posible estudio, residencia, renta, edad, sexo, viajes expandidos y `viajes_km`.
- **Carga:** CSV comprimido, con cabecera, delimitador `|` y 15 columnas de texto declaradas. Los límites opcionales e inclusivos se aplican a la fecha del nombre del fichero, independientemente de la columna `fecha`. En una transacción se borran y se reinsertan las filas de cada `_archivo` seleccionado; no hay agregación ni desduplicación interna.

#### `bronze.mitma_pernoctaciones`

- **Entrada y grano:** `data/mitma/por-distritos/pernoctaciones/diarios/YYYYMMDD_Pernoctaciones_distritos.csv.gz`. Una fila conserva `fecha`, `zona_residencia`, `zona_pernoctacion` y la estimación de `personas` tal como la publica MITMA. El dato tiene referencia diaria.
- **Carga:** CSV comprimido, delimitador `|` y cuatro columnas de texto declaradas. La selección inclusiva por nombre de fichero es independiente de la de viajes. Se reemplazan por `_archivo` los registros seleccionados, en una transacción propia.

Los ficheros de movilidad de municipios y GAU, los TAR mensuales y los partes `data/mitma/calidad/diarios/*_distritos_descartados.csv` no se cargan en Bronze. Los partes son una fuente auxiliar para investigar huecos; la capa Silver no los aplica automáticamente.

Las cuatro tablas de zonificación se reemplazan juntas en una transacción. Sus originales se encuentran bajo `data/mitma/zonificación/` (con tilde en el directorio local).

#### `bronze.mitma_zonificacion_distritos`

- **Entrada y grano:** `zonificacion_distritos/zonificacion_distritos.shp` y sus ficheros auxiliares. Una fila por entidad poligonal del shapefile.
- **Carga:** la extensión espacial de DuckDB lee el shapefile. Se guardan `ID`, `geom_wkt` y `crs`; no se retienen los demás atributos ni se reproyecta la geometría. El CRS observado es `EPSG:3042`. De aquí salen el polígono y el área de `silver.zona`.

#### `bronze.mitma_centroides_distritos`

- **Entrada y grano:** `zonificacion_distritos/zonificacion_distritos_centroides.shp` y sus auxiliares. Una fila por entidad puntual del shapefile.
- **Carga:** se conservan `ID`, WKT y CRS de origen (`EPSG:3042` en la copia local), sin recalcular el centroide a partir del polígono. `silver.zona` usa esta tabla; la adquisición de Copernicus lee directamente el mismo shapefile, por lo que no depende de que la tabla Bronze esté cargada.

#### `bronze.mitma_relacion_ine`

- **Entrada y grano:** `relacion_ine_zonificacionMitma.csv`. Una fila por correspondencia publicada entre la división censal (`seccion_ine`, `distrito_ine`, `municipio_ine`) y la de movilidad (`distrito_mitma`, `municipio_mitma`, `gau_mitma`). Una GAU es una gran área urbana de la zonificación MITMA.
- **Carga y uso:** se carga el CSV delimitado por `|` completo, como texto y sin reasignar códigos. Es la referencia para llevar los datos censales y municipales al distrito MITMA y para recuperar las agregaciones de movilidad. No tiene vigencia por año; el mismo fichero se utiliza para todo el periodo. En la copia local hay 49 correspondencias con `seccion_ine = 'NA'`: representan distritos que el fichero no vincula a una sección numérica y no aportan población censal mediante esa clave.

#### `bronze.mitma_nombres_zonas`

- **Entrada y grano:** `zonificacion_distritos/nombres_distritos.csv`, `zonificacion_municipios/nombres_municipios.csv` y `zonificacion_GAU/nombres_gaus.csv`. Una fila por registro de nombre del catálogo correspondiente.
- **Carga y uso:** se reúnen los tres CSV delimitados por `|`; se guardan `ID`, `name` y el nivel añadido por la carga (`tipo_zona`: `distrito`, `municipio` o `gau`). No se fusionan nombres o identificadores entre niveles. Silver toma los nombres de distrito de este catálogo; son los polígonos los que definen qué zonas existen. Gold utiliza también los nombres de municipio y GAU.

### INE: datos censales, renta y catálogos

[`scripts/local/download_ine.py`](../scripts/local/download_ine.py) obtiene los cinco CSV nacionales de INEbase y los dos catálogos para `data/ine/`. Las descargas tabuladas se conservan tal como las publica el INE; se comprueba la cabecera, el número de campos de cada fila y la presencia de datos por sección censal para los 52 códigos provinciales en cada año de 2022 a 2024. El descargador publica cada fichero tras validarlo y muestra la URL, la hora de descarga, la última modificación comunicada por el servidor y la huella SHA-256. Las URLs de las tablas pueden servir ediciones nuevas. Bronze conserva todos los niveles territoriales y periodos presentes, incluidos los totales.

Los CSV de población, estudios y relación con la actividad se leen con tabulador, cabecera y relleno con nulos al final de las filas cortas. Se reemplazan juntos. Renta y rama de actividad se reemplazan en otro bloque: su lectura es estricta, en UTF-8, con tabulador, cabecera y esquema de texto declarado. Los dos catálogos se reemplazan en un tercer bloque.

#### `bronze.ine_poblacion`

`data/ine/poblacion.csv` corresponde al [Censo Anual de Población, resultados por secciones censales](https://www.ine.es/dynt3/inebase/index.htm?padre=11555&capsel=11100). Una fila contiene un recuento (`Total`) por ámbito territorial, `Sexo`, `Lugar de nacimiento` y `Periodo`. En la base local hay datos de 2021 a 2025. Silver usa las filas de detalle para `poblacion` y el subtotal doble `Total` para ponderar `renta`. El reparto de `vehiculos` usa la población distrital ya agregada en `silver.poblacion`.

#### `bronze.ine_nivel_estudios`

`data/ine/nivel_estudios.csv` procede del [Censo anual de población: Educación y Relación con la actividad](https://www.ine.es/dynt3/inebase/index.htm?padre=10607&capsel=10608). Una fila contiene un recuento de personas de 15 años o más por territorio, país de nacimiento agrupado (España/extranjero), nivel de formación alcanzado y periodo. El CSV local contiene registros de sección de 2021 a 2024. Silver selecciona 2022–2024 y solo agrega las secciones que enlazan con un distrito MITMA.

#### `bronze.ine_relacion_actividad`

`data/ine/relacion_actividad.csv` corresponde a la [tabla censal de relación con la actividad por secciones](https://www.ine.es/jaxiT3/Tabla.htm?t=66595). Una fila contiene un recuento de personas de 16 años o más por territorio, país de nacimiento agrupado, relación con la actividad y periodo. La copia local contiene 2021–2024. Es la fuente de `silver.situacion_laboral`.

#### `bronze.ine_renta`

`data/ine/renta.csv` corresponde a la [tabla 30824 del Atlas de distribución de renta de los hogares](https://www.ine.es/jaxiT3/Tabla.htm?t=30824). Una fila es un indicador de renta para un municipio, distrito censal o sección y un año. Se conservan los indicadores publicados y los valores de `Total` con su formato original antes de que Silver seleccione las cuatro medias que utiliza. La copia local abarca 2015–2024.

#### `bronze.ine_rama_actividad`

`data/ine/rama_actividad.csv` corresponde a la [tabla 70005 de ocupados de 16 años o más por sexo y rama de actividad](https://www.ine.es/jaxiT3/Tabla.htm?t=70005). Una fila es un recuento por ámbito territorial, sexo, actividad económica y año. Bronze mantiene `Total CNAE`, las ramas de detalle y `No consta`. El CSV local contiene registros de sección de 2021 a 2024, incluido el año 2024 utilizado por Silver.

#### `bronze.ine_municipios`

`data/ine/diccionario26.xlsx` es el diccionario de la [relación de municipios y sus códigos por provincias del INE](https://www.ine.es/dyngs/INEbase/es/operacion.htm?c=Estadistica_C&idp=1254734710990&menu=ultiDatos), edición de referencia a 1 de enero de 2026. Una fila identifica un municipio. Se leen las columnas A:E con cabecera en la fila 2 y parada en la primera fila vacía. Se guardan `CODAUTO`, `CPRO`, `CMUN`, `DC` y `NOMBRE` como texto. `silver.zona` obtiene de aquí los códigos de provincia y comunidad; el cruce municipal de DGT se hace con la correspondencia MITMA–INE.

#### `bronze.ine_provincias_ccaa`

`data/ine/provincias_ccaa.csv` contiene la [correspondencia provincial y autonómica del INE](https://www.ine.es/daco/daco42/codmun/cod_ccaa_provincia.htm). El descargador extrae las filas del catálogo HTML y genera un CSV UTF-8 delimitado por `;`, con una fila por código provincial, incluidas Ceuta y Melilla. `CPRO` y `PROVINCIA` identifican la provincia o ciudad; `CODAUTO` y `COMUNIDAD_AUTONOMA`, su ámbito autonómico. `silver.zona` los incorpora a partir del código provincial.

### `bronze.dgt_datos_municipales`

- **Origen:** publicación de datos municipales de la Dirección General de Tráfico ([Excel oficial de 2022](https://www.dgt.es/export/sites/web-DGT/.galleries/downloads/dgt-en-cifras/informacion_municipal/Datos-municipales-general/DatosMunicipalesGeneral_2022.xlsx)). [`scripts/local/download_dgt.py`](../scripts/local/download_dgt.py) descarga `DatosMunicipalesGeneral_YYYY.xlsx` de 2022, 2023 y 2024 en `data/dgt/`, el directorio de entrada de Bronze.
- **Carga y grano:** una fila por registro municipal del Excel. DuckDB lee los tres libros con cabecera y columnas de texto. La estructura inicial de la tabla se toma del Excel de 2022; los libros se insertan por nombre de columna, reemplazando las filas del mismo `_archivo` dentro de una transacción común. Se conservan también variables que Silver no utiliza, como población del libro, antigüedad y distintivo del parque. El año se recupera aguas abajo del nombre de archivo.

### `bronze.boe_calendario_festivos`

- **Origen:** calendarios de [2022](https://www.boe.es/diario_boe/xml.php?id=BOE-A-2021-17113), [2023](https://www.boe.es/diario_boe/xml.php?id=BOE-A-2022-16755) y [2024](https://www.boe.es/diario_boe/xml.php?id=BOE-A-2023-22014). [`scripts/local/download_boe_festivos.py`](../scripts/local/download_boe_festivos.py) acepta `--year`, selecciona el cuadro «Fecha de las fiestas» del XML, combina su encabezado de dos niveles, normaliza espacios y valida que tenga 20 columnas. Escribe `data/boe/calendario_festivos_AAAA.csv` con `;` y BOM UTF-8.
- **Carga y grano:** se reconstruye la tabla con todos los CSV anuales disponibles. `anio` procede del nombre del fichero y `orden_origen` se reinicia por archivo. Cada fila es una cabecera de mes o un día con descripción y marcas para las 19 comunidades y ciudades autónomas. Se usa el orden territorial común a los tres cuadros, sin los números de nota de las cabeceras.

### `bronze.copernicus_horario`

Consulta la [comparación de los dos productos](historial-ingesta.md#comparacion-de-copernicus) para conocer las diferencias medidas y reproducir la prueba.

- **Origen:** [ERA5-Land horario](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land) del CDS. El [descargador](../scripts/local/download_copernicus.py) transforma los centroides MITMA a `EPSG:4326` y conserva los seleccionados en `centroids.json` dentro de cada ZIP. La rejilla es de 0,1° y el área norte/oeste/sur/este es `[50.6, -18.2, 27.6, 7.7]`, incluidos los centroides extranjeros. Cada distrito toma el nodo más próximo en cada eje. Si el nodo carece de datos, se mantienen los nulos sin interpolar ni buscar otro nodo terrestre.
- **Adquisición:** `--start` y `--end` son inclusivos (2022–2024 por defecto). Cada mes o fracción genera `copernicus/grid/<huella de centroides>/<inicio>_<fin>.zip`. Contiene dos GRIB originales: `hourly.grib` con las cinco variables y `previous.grib` con precipitación y nieve a las 23 UTC del día anterior. Se comprueban rejilla, variables y horas antes de publicar o reutilizar el ZIP.
- **Conversión:** se usa la hora de validez UTC. Temperatura a 2 m (K) y componentes del viento a 10 m (m/s) son instantáneas. Para precipitación y nieve (m de agua equivalente), a la 01 UTC se usa el primer acumulado; en las demás horas se resta el valor de la hora anterior, incluida la medianoche (paso 24). La hora auxiliar nunca genera filas. La precisión del GRIB y la del producto puntual no son idénticas; pueden variar los decimales y aparecer residuos pequeños tras la resta.
- **Compatibilidad:** `--points` conserva el producto [de series puntuales](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-land-timeseries), igual que `--shard` para lotes anteriores. Bronze también lee `copernicus/<id_distrito>/<inicio>_<fin>.cds` (CSV o ZIP de CSV) y completa sus horas ausentes con nulos. En solapamientos prevalece el intervalo más corto, luego el de inicio más tardío y, a igualdad de fechas, el `.cds`.
- **Persistencia:** cada activo reemplaza en una transacción solo las horas y distritos seleccionados. Se conservan `id_distrito`, `hora_utc` ISO 8601 con `Z`, las cinco variables como texto, `_archivo` y `_timestamp`.

## Silver

Silver tipa y, según la tabla, agrupa o cruza datos para analizarlos por distrito MITMA. Las 13 tablas se reconstruyen en una transacción. Los CSV se exportan después; una interrupción de la exportación puede dejar CSV de distintas versiones. Silver no conserva `_archivo`, `_timestamp` ni el detalle de las filas contribuyentes.

Los códigos territoriales son texto (`01001` conserva su cero inicial), incluso en los CSV. Los campos numéricos vacíos representan nulos. `docs/silver.png` describe las relaciones del modelo; los notebooks no validan claves primarias ni foráneas al publicar.

### `silver.zona`

**Grano:** distrito identificado por `id`. Parte de todos los polígonos de `bronze.mitma_zonificacion_distritos`; añade el centroide y el nombre de distrito cuando están disponibles. `territorio_español` es falso para los códigos franceses (`FR`) y portugueses (`PT`) de la zonificación oficial. Estas zonas conservan su geometría y quedan sin provincia ni comunidad autónoma española. Los WKT se convierten a geometría y se les asigna `EPSG:3042`, sin reproyectar ni leer el `crs` almacenado de cada fila. La superficie es el área plana del polígono dividida por un millón, en km². El CSV convierte ambas geometrías a WKT, que no incluye el CRS.

El distrito enlaza con `municipio_ine` mediante `bronze.mitma_relacion_ine`. El municipio enlaza por `CPRO || CMUN` con `bronze.ine_municipios`, que aporta `CPRO` y `CODAUTO`. Los nombres proceden de `bronze.ine_provincias_ccaa`. Si no hay correspondencia, la unión izquierda conserva el distrito con códigos nulos. Se toman las parejas distintas por distrito; si hubiese dos parejas diferentes, la clave primaria impediría publicar dos filas para el mismo distrito. En la copia local hay 49 distritos con `municipio_ine = 'NA'` y ninguno con dos provincias conocidas.

### `silver.agregaciones_zona`

**Grano:** combinación distinta `id_zona`, `municipio`, `gau`. Se proyectan y desduplican `distrito_mitma`, `municipio_mitma` y `gau_mitma` de `bronze.mitma_relacion_ine`. La tabla permite reagrupar movilidad con la zonificación del proveedor. `municipio` aquí es **municipio MITMA**; el código municipal administrativo usado con DGT es `municipio_ine`. No se elige una combinación preferente si un distrito tiene varias. La FK comprueba la pertenencia a `silver.zona`.

### `silver.festivos`

**Grano:** fiesta por `fecha` y `nombre_festivo`. Lee `bronze.boe_calendario_festivos` por `anio` y `orden_origen`. Dentro de cada año, las filas de mes se reconocen sin distinguir mayúsculas y fijan el mes de las siguientes filas. La primera palabra de la etiqueta es el día y el resto, el nombre. Se recortan los espacios y los puntos finales del nombre. Cada marca no vacía se interpreta como presencia en un ámbito autonómico, con equivalencias para los nombres que difieren del catálogo INE.

Se conservan las parejas distintas de fecha y nombre y se asigna `id_festivo` ordenando por ambos campos. Por tanto, una fiesta en varias comunidades se guarda una sola vez, y dos nombres distintos en la misma fecha se mantienen como fiestas distintas. El ID es un ordinal de la versión del calendario y puede cambiar si se incorporan o corrigen entradas.

### `silver.relacion_festivos`

**Grano:** par distinto `id_festivo`, `id_zona`. El ámbito intermedio del BOE se cruza por fecha y nombre con `silver.festivos` y por nombre autonómico oficial con `silver.zona`. Una marca se aplica a todos los distritos enlazados con esa comunidad o ciudad autónoma; una zona sin código autonómico no obtiene relación. La cobertura se limita a los años cargados y excluye las excepciones insulares o subautonómicas de las notas y las fiestas municipales.

### `silver.viajes`

**Grano:** hora publicada, distrito de origen y distrito de destino. De `bronze.mitma_viajes` se seleccionan las fechas entre `20220101` y `20241231`; se concatena la fecha con `periodo` completado a dos dígitos y se interpreta como `TIMESTAMP` sin zona horaria. Se suma `viajes` como `DOUBLE` para cada combinación. Se descartan `viajes_km` y los desgloses de distancia, actividades, posible estudio, residencia, renta, edad y sexo. Se conserva la parte fraccionaria de los viajes expandidos.

La hora sigue la referencia de MITMA, sin conversión a UTC. Para reconciliar una cifra se suman las filas Bronze de la misma fecha, `periodo` y par de códigos. Antes de agregar se excluyen las filas con `origen = 'externo'` o `destino = 'externo'`: esta categoría agrupa el resto del mundo y carece de geometría. Se conservan en Bronze. Ambos extremos de cada viaje Silver referencian `silver.zona`.

### `silver.mitma_pernoctaciones`

**Grano:** una fila por registro de `bronze.mitma_pernoctaciones` dentro de 2022–2024, con fecha de referencia, zona de residencia, zona de pernoctación y personas. La fecha se transforma a `TIMESTAMP` a las 00:00 del día y `personas` a `DOUBLE`. Las 00:00 son una representación del día, no una observación horaria. No se agrega ni se desduplica la combinación día–residencia–pernoctación; aunque no se encontraron claves repetidas en la copia local, el ejemplo del proveedor contiene repeticiones. La PK rechazará una repetición y las dos FK rechazarán zonas ausentes, sin publicar una carga parcial.

### Reglas comunes para el cruce con el INE

La vista temporal `mapa` toma las combinaciones distintas de `seccion_ine`, `distrito_mitma` (`id_zona`) y `municipio_ine` de `bronze.mitma_relacion_ine`. El código de sección de cada fichero censal se extrae de `Secciones`: se toma la primera palabra si tiene longitud diez y se contrasta con el código de la correspondencia. Solo contribuyen las filas que enlazan por ese código. Las filas agregadas sin sección, los códigos no reconocidos y las secciones sin correspondencia se quedan fuera.

El `Periodo` se limita a 2022–2024 y `año` se representa como una fecha a 1 de enero. Para leer `Total` se recortan espacios, se eliminan puntos de miles, se cambia la coma decimal por punto y se intenta convertir a `DOUBLE`. Un valor no interpretable pasa a nulo; las sumas ignoran los nulos. No se rellenan combinaciones ausentes. Las cuatro tablas de recuentos suman secciones por grupo, convierten el resultado a entero y excluyen los subtotales `Total` y, donde corresponde, `Total CNAE`, para no sumarlos junto a sus componentes. Los tipos `ENUM` validan las etiquetas durante la transformación; las tablas publicadas guardan las categorías válidas como texto.

Para `renta` se usa además la vista temporal `pesos`. Selecciona de `bronze.ine_poblacion` las filas de sección de 2022–2024 con `Sexo = 'Total'` y `Lugar de nacimiento = 'Total'`. Así el peso es la población total de la sección para ese año, sin sumar categorías de detalle. La consulta presupone una única fila censal de peso por sección y año; no desduplica esos registros.

### `silver.poblacion`

**Grano:** distrito, año, sexo y país de nacimiento. Suma `bronze.ine_poblacion.Total` de las secciones enlazadas para `Hombres` y `Mujeres`, y `España` y `Extranjero` según `Lugar de nacimiento`. Las filas de totales se conservan en Bronze para los pesos, pero no se vuelcan a `silver.poblacion`. Las sumas representan la población de las secciones enlazadas, que puede ser menor que la publicada en otros ámbitos.

### `silver.situacion_laboral`

**Grano:** distrito, año, país de nacimiento y situación. Suma `bronze.ine_relacion_actividad.Total` de las secciones enlazadas, manteniendo las cinco categorías de relación con la actividad: ocupación, paro, estudios, percepción de pensión de incapacidad/jubilación/prejubilación y otra inactividad. El universo es la población de 16 años o más; son recuentos, no tasas.

### `silver.nivel_estudios`

**Grano:** distrito, año, país de nacimiento y nivel de formación. Suma `bronze.ine_nivel_estudios.Total` para los cuatro niveles publicados, de primaria e inferior a educación superior. El universo es la población de 15 años o más. La presencia de una fila distrital no garantiza que todas sus secciones hayan enlazado.

### `silver.rama_actividad`

**Grano:** distrito, año, sexo y rama económica. Suma `bronze.ine_rama_actividad.Total` para agricultura, ganadería y pesca; industria; construcción; servicios; y `No consta`, que se conserva como categoría publicada. El universo es el de personas ocupadas de 16 años o más. La exportación Silver contiene los tres años del filtro (2022–2024).

### `silver.renta`

**Grano:** distrito y año. De `bronze.ine_renta` se seleccionan cuatro indicadores en euros: renta media neta y bruta, por persona y por hogar. Para cada indicador se calcula `Σ(renta de sección × población de sección) / Σ(población de sección)`. Solo intervienen pares con renta interpretable y población positiva de la misma sección y el mismo año. El cálculo es independiente por indicador, por lo que puede usar distintas secciones en cada uno. Se pivota a cuatro columnas (`renta_media_bruta_persona`, `renta_media_bruta_hogar`, `renta_media_neta_persona`, `renta_media_neta_hogar`). Si el distrito y año tienen registros de renta enlazados pero ninguno tiene un par renta–peso válido para un indicador, ese campo queda nulo.

**Supuesto:** para las medias por hogar se usa población como aproximación al número de hogares, que no está en las entradas de esta transformación. El resultado se aproxima a una ponderación por hogares si su tamaño medio es parecido entre secciones. Para explicar una diferencia con el INE hay que distinguir qué secciones entraron en el promedio, qué pesos tenían y si el indicador publicado usa hogares como denominador.

### `silver.vehiculos`

**Grano:** distrito y año. La fuente es `bronze.dgt_datos_municipales`. El año se extrae de los cuatro dígitos anteriores a `.xlsx` en `_archivo`; el `Código INE` se completa con ceros a la izquierda hasta cinco caracteres. Se preseleccionan siete medidas: censo de conductores, ciclomotores, motocicletas, turismos, furgonetas, camiones y parque total.

Se suma `silver.poblacion.habitantes` por distrito y año. Cada municipio distribuye sus medidas entre los distritos enlazados en `mapa`, en proporción a su población del mismo año. Cada pareja municipio–distrito cuenta una sola vez. Si un distrito pertenece a varios municipios, su población completa interviene en cada reparto. Si falta el cruce territorial, algún distrito no tiene población conocida o la suma municipal es cero, el municipio-año queda sin asignar.

Se suman las contribuciones municipales por distrito y año y se redondea cada medida al entero más cercano. No se redistribuyen restos: la suma de las estimaciones distritales puede diferir ligeramente del total municipal asignado.

El reparto estima la distribución de conductores y vehículos a partir de la población, sin mediciones directas a nivel de distrito. `parque_total` se reparte como medida propia porque la DGT incluye categorías adicionales. Una reducción del número de distritos puede venir de la pérdida de correspondencias o de pesos censales, sin que haya caído el parque en el Excel. La tabla final no registra qué municipios quedaron sin asignar ni las cuotas de cada uno.

### `silver.meteorologia`

**Grano:** distrito y hora UTC. Selecciona las horas de 2022–2024 de `bronze.copernicus_horario`; `id_distrito` pasa a `id_zona` y la hora a un `TIMESTAMP` sin zona incorporada, que sigue representando UTC. La fila representa el punto de rejilla asociado al centroide, no una media espacial del polígono.

| Salida | Transformación |
|---|---|
| `temperatura` (°C) | Temperatura a 2 m en kelvin menos `273.15`. |
| `precipitaciones` (mm de agua equivalente) | Precipitación total en metros por `1000`; si el valor de origen es negativo, se fija en `0`. |
| `nieve` (mm de agua equivalente) | Nieve en metros de agua equivalente por `1000`; no se aplica el recorte de precipitación. |
| `direccion_viento` (°) | Dirección de procedencia respecto al norte, en sentido horario; nula si falta una componente o hay calma. |
| `velocidad_viento` (m/s) | Magnitud a 10 m, `√(u² + v²)`, a partir de las dos componentes. Si falta una, el resultado es nulo. |

Las conversiones conservan los nulos y no realizan agregación o desacumulación de precipitación o nieve. Para interpretar esas series se conserva la referencia temporal del producto de origen. La FK enlaza cada observación con la dimensión de zonas, incluidas las extranjeras. Un cruce por hora con viajes requiere resolver antes la referencia horaria de MITMA y su relación con UTC.

## Gold: día típico de movilidad

[`notebooks/local/gold.ipynb`](../notebooks/local/gold.ipynb) publica el análisis de enero de 2023 en la misma base DuckDB que Silver. La vista temporal `viajes_enero` filtra el mes y conserva viajes con **ambos extremos en España**. La tabla temporal SQL `horario_observado` suma esos viajes por fecha y hora. De ella sale la matriz de días × horas para el clustering y el porcentaje horario de `gold.perfil_diario`. En enero completo se esperan 31 × 24 = 744 franjas. El notebook no comprueba explícitamente esa cobertura ni que cada distrito tenga exactamente una correspondencia municipio–GAU; son supuestos para interpretar y comparar las medias.

| Tabla | Una fila por | Cálculo |
|---|---|---|
| `gold.patron_dia` | Fecha | K-means sobre los 24 porcentajes horarios del día; el volumen total y la primera hora de máxima demanda se conservan aparte. |
| `gold.flujo_od_horario` | Patrón, nivel, hora, origen y destino | Viajes acumulados de la ruta divididos por **todos los días** del patrón. Una ruta ausente en un día cubierto aporta cero observado. Se agregan ambos extremos a municipio y GAU. |
| `gold.demanda_zona_horaria` | Patrón, nivel, hora y zona | Sumas de los flujos medios por origen (emitidos), destino (recibidos) y pares con ambos extremos en la misma zona (internos). |
| `gold.perfil_diario` | Fecha y hora | `100 × viajes de la hora / viajes del día`, a partir de `horario_observado`. Permite comparar la forma de las curvas independientemente de su volumen. |

La comparación de silueta se muestra en el notebook y no se guarda en DuckDB. La mayor silueta media entre 2 y 5 grupos fue **0,714 con 4 patrones**: P1 (1 de enero), P2 (17 días de lunes a viernes desde el 9), P3 (6 de enero y los ocho días de fin de semana posteriores al día 1) y P4 (2–5 de enero). Esta partición describe la muestra mensual. P1 es un caso excepcional. Los niveles deben conservar la misma demanda total para un patrón y una hora; la versión actual del notebook no ejecuta una conciliación automática antes de publicar.

La vista `gold.geografia_zona` parte de `silver.zona`: conserva el centroide oficial del distrito y, para municipio y GAU, une los polígonos y calcula un punto interior. Obtiene los nombres agregados de `bronze.mitma_nombres_zonas` y transforma puntos y polígonos de EPSG:3042 a WGS84. Las cuatro tablas y la vista se publican juntas en una transacción. La [guía de la aplicación](app.md) explica cómo explorar estos resultados.

## Gold: modelo de gravedad anual

`gold.variables_gravedad_od` contiene una fila por año, nivel y par dirigido. Solo se generan años presentes en `silver.viajes`. Se agregan por separado los cuatro recuentos de población y los dos de `silver.situacion_laboral` con `situacion = 'Ocupado/a'` (nacidos en España y en el extranjero). Para cada distrito, actividad = ocupados × `silver.renta.renta_media_bruta_persona` del mismo año. Municipio MITMA y GAU suman población y actividad distritales: si falta algún componente, no se usa el agregado parcial. Ambos extremos deben tener población, actividad y centroide. Esto comprueba la integridad de las variables disponibles en Silver, no la cobertura de todas las secciones censales de origen.

La distancia se mide en km en EPSG:3042: centroide oficial del distrito, o centroide del polígono disuelto para municipio y GAU. Se descartan rutas internas y distancias cero. Entre zonas evaluables se incluyen todas las rutas dirigidas, con cero observado si no existe ruta publicada. El total de viajes corresponde a los días cargados del año, no a una proyección anual.

`gold.diferencias_gravedad_od` comparte el grano de la tabla anterior. Para cada año y nivel, el notebook calibra `k = suma(observados) / suma(P_i × E_j / distancia_km²)` y calcula los estimados multiplicando cada peso por `k`. Si el denominador del ajuste es cero, no se publican estimaciones para ese grupo. Guarda observados, estimados y déficit (`estimados − observados`). Las dos tablas se reemplazan en una transacción independiente de la de día típico; los parámetros y el resumen del ajuste solo se muestran en el notebook.

## Cobertura observada en la base local

Comprobación en solo lectura de `data/processed/database.duckdb` el 28 de noviembre de 2026, actualizada para movilidad y Gold con la carga de enero completo del día 29. Son valores de referencia de la copia inspeccionada, no objetivos de carga ni garantías de completitud de los originales o de sus exportaciones.

| Datos | Cobertura comprobada |
|---|---|
| Viajes | Del **1 al 31 de enero de 2023**. 552.509.346 filas Bronze y 94.094.879 combinaciones hora–origen–destino en Silver tras excluir `externo`. |
| Pernoctaciones | Los mismos 31 días; 12.559.722 filas en cada capa. |
| Gold | 31 días clasificados, 47.082.194 flujos OD medios y 799.446 filas de demanda zonal entre los tres niveles. |
| Zonificación | 3.909 polígonos y 3.909 centroides Bronze; 3.909 filas en `silver.zona`: 3.792 españolas y 117 extranjeras sin nombre de distrito en el catálogo. |
| Festivos | 38 pares fecha–nombre en 2023. Al reconstruir con el catálogo municipal del INE se obtienen 45.372 asociaciones fiesta–distrito, 588 menos que las 45.960 anteriores: corresponden a los 49 distritos sin municipio INE identificado. |
| Población, situación laboral y renta | 3.743 distritos con fila en cada año 2022–2024. En renta, dos distritos en 2023 y uno en 2024 tienen nulos en los cuatro indicadores. |
| Nivel de estudios y rama de actividad | Los CSV exportados en `data/silver/` contienen 3.743 distritos distintos en **cada** año de 2022 a 2024 para ambas tablas. |
| Vehículos | De los 8.196 códigos DGT por año, entran en el reparto 8.131 en 2022 y 2023, y 8.130 en 2024. Se obtienen 3.743 distritos en 2022 y 2023, y 3.741 en 2024. |
| Meteorología | 11 distritos y 289.344 filas horarias entre el 1 de enero de 2022 y el 31 de diciembre de 2024. `FR101` y `PT111` están tanto en meteorología como en `silver.zona`. En Bronze hay 4.086 precipitaciones negativas; en Silver se observan 168 valores de nieve negativos, que la regla de conversión no recorta. |

## Puntos de mejora para la trazabilidad

| Problema | Evidencia disponible y mejora posible |
|---|---|
| No se puede reconstruir la misma versión de todas las tablas | Bronze guarda ruta y hora de carga, pero no la huella del fichero, la versión de la fuente ni un ID común de ejecución que llegue a Silver y sus CSV. Un manifiesto por lote permitiría relacionar entradas, versión de código, tablas y exportaciones. |
| Hay huecos de cobertura sin explicación en la salida | Días MITMA ausentes, distritos descartados por el proveedor, secciones sin cruce, registros INE ilegibles y horas CDS sin valor tienen causas distintas. Registrar recuentos de entrada, enlazados, descartados y nulos por fecha, territorio y fuente permitiría separarlas. |
| Una cifra distrital difiere del fichero original | En renta y vehículos se pierden las contribuciones de sección o municipio y sus denominadores. Conservar el número de parejas renta–peso válidas, los pesos usados y el motivo de exclusión por municipio y año permitiría explicar la diferencia y medir la diferencia entre los totales DGT asignados y las estimaciones distritales redondeadas. |
| Un cruce por hora pierde filas | Movilidad y meteorología usan referencias horarias distintas. Documentar la equivalencia horaria, incluidos los cambios de hora, evitaría confundir una pérdida por cruce con falta de dato en origen. |
| Una actualización mezcla calendarios o cortes territoriales | El BOE admite 2022–2024, pero solo cubre los años cargados. La correspondencia MITMA–INE se reutiliza para todo el periodo y el diccionario municipal cargado es de una edición posterior. Registrar la vigencia geográfica de cada fuente y las excepciones del calendario haría explícito qué fechas y territorios son comparables. |
