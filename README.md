# pipelines-indicadores

Pipelines de datos económicos oficiales para Observatorio Económico. Foco inicial: España y Canarias. Proyecto personal, sin calendario de publicación y separado de Portfolio Lab.

## Estado

Primera versión local: conectores RAW de tablas del INE y del ISTAC, catálogo inicial y pruebas sin red. Los títulos e identificadores se contrastaron con INEbase el 19/11/2026. **La descarga real todavía no está validada**: desde el entorno de desarrollo falla la resolución DNS de servicios.ine.es. Las respuestas de las pruebas son sintéticas.

El conector del ISTAC se añadió el 28/12/2026 con una tabla, el valor tasado de la vivienda. La respuesta real de su API se comprobó desde un navegador; la descarga con este código está pendiente de validar. Las descargas pueden programarse con Airflow (ver «Orquestación con Airflow»). Todavía no hay normalización, base de datos ni dashboards.

## Ejecutar

Python 3.11 o superior, sin dependencias externas. Desde esta carpeta:

```powershell
python -m observatorio list
python -m observatorio fetch ine_ipc_nacional_base2025
python -m observatorio fetch --all
python -m unittest discover -s tests -v
```

Opcionalmente, los mismos comandos con `uv run python ...`. Para guardar las descargas en otra ubicación:

```powershell
python -m observatorio --data-dir 'D:\observatorio-datos' fetch --all
```

La CLI devuelve código 1 si alguna descarga falla y continúa con los demás conjuntos. Configuración alternativa: `--catalog ruta.toml`, antes de `fetch`.

## Catálogo inicial

| Identificador | Tabla | Frecuencia |
| --- | --- | --- |
| `ine_ipc_nacional_base2025` | [76125: IPC nacional, general y grupos ECOICOP ver.2](https://www.ine.es/jaxiT3/Tabla.htm?t=76125) | Mensual |
| `ine_ipc_ccaa_base2025` | [76136: IPC por comunidades autónomas](https://www.ine.es/jaxiT3/Tabla.htm?t=76136) | Mensual |
| `ine_ipv_ccaa_base2025` | [79563: IPV por comunidades autónomas](https://www.ine.es/jaxiT3/Tabla.htm?t=79563) | Trimestral |
| `istac_valor_tasado_vivienda_libre` | [E20007A_000002: valor tasado de vivienda libre, euros/m²](https://www3.gobiernodecanarias.org/istac/statistical-visualizer/visualizer/data.html?resourceType=dataset&agencyId=ISTAC&resourceId=E20007A_000002) | Trimestral |

Del INE se pide el histórico disponible de cada tabla, sin `nult` y con `tip=AM`. Se conservan todas sus series y metadatos recibidos; el filtro Canarias corresponde a una fase posterior. Cada catálogo recoge fuente, metodología, ámbito, frecuencia y advertencias.

La antigua tabla IPV 25171 aparece como histórica y remite a 79563, base 2025. El histórico de una tabla actual no garantiza toda la historia de la operación. No se unen bases ni se interpretan unidades automáticamente.

Del ISTAC se pide la última versión de la tabla completa, sin metadatos (`fields=-metadata`): la API los devuelve en orden distinto en cada petición y cada descarga parecería una revisión. La versión de los datos queda en `urn` y en el manifiesto (`source_version`). La validación exige que haya una celda por cada combinación de dimensiones.

La estadística de valor tasado la elabora el Ministerio de Vivienda; el ISTAC la republica. Llega a provincias, no a islas, y mide tasaciones, no precios de compraventa.

## Conservación y trazabilidad

- `data/raw/<fuente>/<dataset>/<sha256>.json`: bytes originales de cada respuesta admitida, sin transformaciones. Un contenido idéntico se guarda una sola vez por dataset; una revisión genera otro archivo.
- `data/runs/<run_id>.json`: un manifiesto por intento con hora UTC, URLs, configuración, versión y huella del código, cabeceras HTTP, huella y tamaño de la respuesta, validación o error.
- `data/quarantine/`: respuestas recibidas que no superan la validación, separadas de los datos aceptados.

Una respuesta vacía, un error JSON o HTML no cuenta como descarga correcta. La validación comprueba la estructura mínima esperada y que existan observaciones numéricas; no certifica cobertura temporal, ausencia de duplicados o corrección estadística. Esas comprobaciones se añadirán al validar respuestas reales y al normalizar.

La escritura usa un archivo temporal en el mismo directorio y un renombrado para publicar archivos completos. Comprueba el contenido existente antes de escribir. No ejecutar dos procesos contra el mismo directorio de datos por ahora: este MVP asume un único escritor. El límite por respuesta es 50 MiB; si una tabla lo supera, habrá que implementar particionado explícito y un manifiesto conjunto, no truncarla.

## Capas previstas

| Capa | Propósito | Estado |
| --- | --- | --- |
| RAW | Datos recibidos y procedencia; conservar revisiones | Implementación inicial, validación en vivo pendiente |
| Normalizada | Tipos, códigos territoriales, periodos, unidades y controles; CSV/Parquet | Pendiente |
| Analítica | Conjuntos específicos para cada pregunta; ajustes y denominadores documentados | Pendiente |
| Publicación | HTML, Tableau y extractos descargables con fuentes y metodología | Pendiente |

GitHub guarda código, catálogo y documentación. `data/` queda fuera de Git. De momento los datos se guardan en disco local: **todavía no hay copia externa ni archivo duradero**. Antes de acumular un histórico importante, configurar copia en otro disco o almacenamiento de objetos. No considerar los artefactos temporales de CI como archivo histórico.

## Incorporación de fuentes

Añadir conjuntos por una pregunta concreta, no descargar todo el organismo indiscriminadamente. Verificar identificadores, cobertura, unidades, revisiones, condiciones de reutilización y costes si los hubiera. Conservar metadatos y códigos junto con las observaciones.

1. Validar las tres primeras descargas del INE en un entorno con acceso a la API.
2. Validar la descarga del ISTAC e incorporar un conjunto insular, empezando por población o turismo.
3. Normalizar las series necesarias para comparar vivienda e inflación.
4. Incorporar salarios, alquileres, pensiones y otras fuentes cuando un análisis lo requiera.

## Orquestación con Airflow

Orquestador: Apache Airflow 3 en local con Docker (`airflow/`). La CLI sigue funcionando igual; Airflow y la CLI llaman a la misma lógica (`observatorio/tasks.py`), que no importa Airflow y se prueba con `unittest`.

```powershell
cd airflow
copy .env.example .env      # cambia AIRFLOW_JWT_SECRET
mkdir logs
docker compose up -d        # http://localhost:8080, sin login
```

Los DAG nacen pausados. Actívalos en la interfaz o lanza uno a mano con `docker compose exec airflow-scheduler airflow dags trigger ine_trimestral`. Las descargas se guardan en `../data` (o en `OBSERVATORIO_DATA_DIR`), igual que con la CLI.

| DAG | Tablas | Calendario (hora de Madrid) |
| --- | --- | --- |
| `ine_mensual` | IPC nacional y por CCAA | 10:00, días 10-20 de cada mes |
| `ine_trimestral` | IPV por CCAA | 10:00, días 1-15 de marzo, junio, septiembre y diciembre |
| `istac_trimestral` | Valor tasado de la vivienda | 10:00, cada lunes |
| `mercado_anual` | Precios bursátiles e informe | 8:00, 3 de enero |

```
fetch (una tarea por tabla) → resumen → hay_novedades → anunciar ⇒ Asset observatorio_raw_<dag>
```

Decisiones:

- **Un DAG por fuente y frecuencia, generado desde el catálogo.** Añadir una tabla a `datasets.toml` la incorpora al DAG que le toca. Una combinación sin DAG asignado produce un error de carga visible en la interfaz, no una tabla olvidada.
- **Ventanas, no fechas exactas.** El INE publica a las 9:00 y fija los días cada año (2026: IPV el 6 de marzo, 8 de junio y 7 de septiembre; IPC definitivo hacia el 12-15 de cada mes). Como RAW se deduplica por SHA-256, ejecutar de más solo deja un manifiesto con `new_content=false`; no hace falta mantener el calendario a mano. No se filtra por día de la semana: cron combina día del mes y día de la semana con O, y `10-20 * 1-5` se ejecutaría todos los laborables del año.
- **ISTAC, cada lunes.** El dato es trimestral, pero la tabla no tiene fecha de actualización anunciada y el Ministerio aplazó la publicación del tercer trimestre de 2026. Una consulta semanal de unos 2 MB lo detecta sin mantener un calendario; las semanas sin cambios no guardan otra copia ni avisan.
- **Mapeo dinámico** (`fetch.expand`): una instancia por tabla, con reintentos y logs propios.
- **Short-circuit y Assets.** Si nada cambió, `anunciar` se omite y no se emite evento. Cuando hay datos nuevos, el evento del Asset lleva en `extra` las tablas y rutas RAW. La futura transformación (dbt) se programará sobre ese Asset: se ejecutará por datos, no por calendario.
- **Fallos.** `ingest()` reintenta errores transitorios en segundos; Airflow añade 2 reintentos a 20 minutos para caídas largas. Si una tabla falla, la ejecución queda fallida y no se anuncia nada; la siguiente ejecución de la ventana lo intenta de nuevo sin perder datos.
- **`catchup=False` y `max_active_runs=1`.** La API devuelve el histórico completo, así que no hay huecos que rellenar; y el MVP asume un único escritor por directorio de datos.
- **Imagen oficial sin construir.** El paquete no tiene dependencias, así que se monta como volumen. LocalExecutor sin Celery ni Redis: sobra para este volumen.

El `docker-compose.yaml` es solo para desarrollo local: no pide login y publica el puerto únicamente en `127.0.0.1`.

Comprobado en un entorno sin acceso al INE (respuesta simulada): dos ejecuciones seguidas de `ine_trimestral` con Airflow 3.4.1. La primera guarda la tabla y emite el Asset; la segunda registra «sin cambios» y omite `anunciar`. `tests/test_dags.py` valida la estructura de los DAG cuando Airflow está instalado; sin Airflow se omite.

## Mercado bursátil

Módulo aparte del catálogo oficial (`observatorio/mercado.py`, `config/mercado.toml`). Responde a una pregunta: ¿qué habría pasado comprando cada enero la acción del índice que más subió el año anterior? La aplica al S&P 500 y al IBEX 35, y compara los dos índices en euros.

```powershell
python -m observatorio.mercado descargar   # unos 775 símbolos; si se corta, repetir y continúa
python -m observatorio.mercado informe     # imprime la ruta de la página HTML
```

Opciones: `descargar --hasta 2026-12-31`, `informe --desde 2012`. Por defecto se descarga hasta ayer y se analiza desde 2007. Con otra fecha final se descarga todo de nuevo, porque los cierres ajustados cambian con cada dividendo. En Airflow, el DAG `mercado_anual` hace los dos pasos cada 3 de enero.

| Dato | Fuente |
| --- | --- |
| Precios ajustados por dividendos y desdobles | Yahoo Finance (API no documentada) |
| Miembros del S&P 500 en cada fecha | [fja05680/sp500](https://github.com/fja05680/sp500), licencia MIT |
| Miembros del IBEX 35 en cada fecha | [Altas y bajas publicadas por BME](https://www.bolsasymercados.es/dam/descargas/indices/composicion-ibex-35-es-en.pdf), en `config/ibex35_cambios.csv` |

Decisiones:

- **Composición de cada momento, no la actual.** Usar los miembros de hoy metería en el pasado a empresas que entraron en el índice precisamente por haber subido mucho.
- **El IBEX se reconstruye hacia atrás.** El PDF de BME no conserva en texto si cada código entra o sale, pero desde la composición actual solo hay una lectura posible. Una prueba comprueba que el índice se mantiene entre 33 y 36 valores desde 1991. Al cambiar el índice, añadir una fila al CSV y actualizar `actuales`.
- **Símbolos reutilizados.** Si una empresa fue absorbida o quebró, no se le buscan precios: su código puede ser hoy de otra. Los cambios de código sí se siguen (`FB` a `META`).
- **Sesgo de supervivencia sin resolver.** Yahoo no conserva las empresas que dejaron de cotizar. Ya se sabe que faltarán al menos 134 de 500 miembros del S&P 500 a finales de 2007 y 9 de 503 a finales de 2025. El informe muestra la cobertura de cada año. Para eliminarlo haría falta una fuente de pago con valores excluidos.
- **Solo uso personal.** Los precios y el informe quedan en `data/`, fuera de Git. Antes de publicar algo en la web hay que revisar las condiciones de Yahoo o cambiar de fuente.

Aquí no entra ningún dato de la cartera personal: eso sigue en Portfolio Lab.

## Integración continua

GitHub Actions (`.github/workflows/ci.yml`) se ejecuta en cada push a `main` y en cada pull request. No usa red hacia el INE ni secretos.

| Job | Qué comprueba |
| --- | --- |
| Lint | `ruff check` con las reglas de `pyproject.toml` y `actionlint` sobre los workflows |
| Pruebas | `unittest` con Python 3.11 (mínimo), 3.13 y 3.14 en Ubuntu, y 3.14 en Windows |
| DAG | Airflow 3.4.1 con sus restricciones oficiales y Python 3.12 (el de la imagen): pruebas de DAG y errores de importación de `airflow/dags` |
| docker compose | `docker compose config` del entorno local de Airflow |
| dbt | `dbt build` en cuanto exista `transform/dbt_project.yml`; mientras no exista, se omite con un aviso |

Lo que entra sin tocar el workflow:

- **DAG nuevos.** Cualquier archivo de `airflow/dags/` se parsea; un error de importación hace fallar el check. Si se añade un DAG, actualizar `test_one_dag_per_source_and_frequency`.
- **Tablas nuevas.** `python -m observatorio list` carga y valida el catálogo en todas las versiones de Python.
- **Pruebas de DAG obligatorias en CI.** Con `REQUIRE_AIRFLOW=1`, si Airflow no se instala la prueba falla en vez de omitirse.

Contrato para `transform/` (dbt), para que el job se active solo:

1. `transform/dbt_project.yml`.
2. `transform/profiles.yml` con un target `ci` que no necesite credenciales (por ejemplo DuckDB en memoria o en un archivo dentro de `transform/`).
3. Datos de entrada para CI que no dependan de la red: seeds o fixtures sintéticos, igual que las pruebas de ingesta. Un `dbt build` contra RAW real no es reproducible en CI.
4. Opcional: `transform/requirements.txt` con versiones fijadas de `dbt-core` y `dbt-duckdb`. Sin él se instala la última versión.

Cuando lleguen GCS y BigQuery, sus pruebas de integración necesitarán credenciales: irán en un job aparte con Workload Identity Federation, no con claves JSON guardadas como secreto.

Para lanzar lo mismo en local antes de subir:

```powershell
pip install ruff
ruff check .
python -m unittest discover -s tests -v
```

## Referencias oficiales

- [INE: referencia de la API JSON](https://www.ine.es/dyngs/DAB/es/index.htm?cid=1100).
- [INE: descarga y filtros de tablas](https://www.ine.es/dyngs/DAB/index.htm?cid=1102).
- [ISTAC: documentación de APIs y metadatos](https://www.gobiernodecanarias.org/istac/datos-abiertos/documentacion-api/index.html).
- [ISTAC: catálogo de datos y metadatos](https://www.gobiernodecanarias.org/istac/datos-abiertos/catalogo-datos-metadatos/).

El código se publica bajo licencia MIT (`LICENSE`). Los datos descargados conservan las condiciones de su fuente; su acceso público no implica ausencia de condiciones de reutilización.
