# pipelines-indicadores

Pipelines de datos económicos oficiales para Observatorio Económico. Foco inicial: España y Canarias. Proyecto personal, sin calendario de publicación y separado de Portfolio Lab.

## Estado

Primera versión local: conector RAW de tablas del INE, catálogo inicial y pruebas sin red. Los títulos e identificadores se contrastaron con INEbase el 19/11/2026. **La descarga real todavía no está validada**: desde el entorno de desarrollo falla la resolución DNS de servicios.ine.es. Las respuestas de las pruebas son sintéticas.

ISTAC será la siguiente incorporación: su documentación está localizada, pero aún no hay un conector ni un conjunto de datos ISTAC configurado. Tampoco hay todavía normalización, base de datos, dashboards ni automatización de descargas.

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

| Identificador | Tabla INE | Frecuencia |
| --- | --- | --- |
| `ine_ipc_nacional_base2025` | [76125: IPC nacional, general y grupos ECOICOP ver.2](https://www.ine.es/jaxiT3/Tabla.htm?t=76125) | Mensual |
| `ine_ipc_ccaa_base2025` | [76136: IPC por comunidades autónomas](https://www.ine.es/jaxiT3/Tabla.htm?t=76136) | Mensual |
| `ine_ipv_ccaa_base2025` | [79563: IPV por comunidades autónomas](https://www.ine.es/jaxiT3/Tabla.htm?t=79563) | Trimestral |

Se pide el histórico disponible de cada tabla, sin `nult` y con `tip=AM`. Se conservan todas sus series y metadatos recibidos; el filtro Canarias corresponde a una fase posterior. Cada catálogo recoge fuente, metodología, ámbito, frecuencia y advertencias.

La antigua tabla IPV 25171 aparece como histórica y remite a 79563, base 2025. El histórico de una tabla actual no garantiza toda la historia de la operación. No se unen bases ni se interpretan unidades automáticamente.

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
2. Incorporar un conjunto insular del ISTAC, empezando por población o turismo, con paginación y metadatos comprobados. No reutilizar a ciegas la estructura JSON del INE.
3. Normalizar las series necesarias para comparar vivienda e inflación.
4. Incorporar salarios, alquileres, pensiones y otras fuentes cuando un análisis lo requiera.

No se ha elegido todavía un orquestador. Las ejecuciones son manuales. Evaluaremos automatización técnica según la frecuencia de las fuentes y la necesidad de conservar revisiones, independientemente del ritmo de publicación.

## Referencias oficiales

- [INE: referencia de la API JSON](https://www.ine.es/dyngs/DAB/es/index.htm?cid=1100).
- [INE: descarga y filtros de tablas](https://www.ine.es/dyngs/DAB/index.htm?cid=1102).
- [ISTAC: documentación de APIs y metadatos](https://www.gobiernodecanarias.org/istac/datos-abiertos/documentacion-api/index.html).
- [ISTAC: catálogo de datos y metadatos](https://www.gobiernodecanarias.org/istac/datos-abiertos/catalogo-datos-metadatos/).

No se asigna una licencia al código sin decisión del propietario. Los datos conservan las condiciones de su fuente; su acceso público no implica ausencia de condiciones de reutilización.
