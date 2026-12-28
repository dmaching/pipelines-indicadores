"""DAG de ingesta RAW de fuentes oficiales, uno por fuente y frecuencia.

Se generan a partir de config/datasets.toml: añadir una tabla al catálogo la
incorpora al DAG de su fuente y frecuencia sin tocar este archivo.

Flujo de cada DAG:
    fetch (una tarea por tabla, mapeo dinámico)
      -> resumen
      -> hay_novedades (short-circuit: corta si nada cambió)
      -> anunciar (emite un Asset para que la transformación se dispare por datos)

Calendario: ventanas en vez de fechas exactas. El INE fija el día cada año y
el ISTAC no anuncia cuándo actualiza cada tabla;
como la capa RAW se deduplica por SHA-256, ejecutar de más solo deja un
manifiesto con new_content=false. Así no hay que mantener el calendario a mano.
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

from airflow.sdk import Asset, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

from observatorio.registry import load_catalog
from observatorio.tasks import fetch_dataset, summarize

HOME = Path(os.environ.get("OBSERVATORIO_HOME", "/opt/observatorio"))
CATALOG = Path(os.environ.get("OBSERVATORIO_CATALOG", HOME / "config" / "datasets.toml"))
DATA_DIR = Path(os.environ.get("OBSERVATORIO_DATA_DIR", HOME / "data"))
TZ = "Europe/Madrid"

# (fuente, frecuencia) del catálogo -> (dag_id, cron en hora de Madrid, justificación)
# El INE publica a las 9:00. Fechas de 2026 comprobadas en su calendario de
# notas de prensa: IPC definitivo hacia el día 12-15 de cada mes; IPV el
# 6 de marzo, 8 de junio y 7 de septiembre.
# Sin filtro de día de la semana: cron combina día del mes y día de la semana
# con O, así que "10-20 * 1-5" correría todos los laborables de cualquier mes.
# Los fines de semana no hay publicación y la ejecución solo registra "sin cambios".
GROUPS = {
    ("ine", "monthly"): (
        "ine_mensual",
        "0 10 10-20 * *",
        "Días 10-20 de cada mes, ventana del IPC definitivo.",
    ),
    ("ine", "quarterly"): (
        "ine_trimestral",
        "0 10 1-15 3,6,9,12 *",
        "Días 1-15 de marzo, junio, septiembre y diciembre, ventana del IPV.",
    ),
    # El dato es trimestral, pero llega sin fecha fija: la tabla marca su próxima
    # versión como «no programada», 2026-Q2 se cargó el 25 de septiembre y el
    # Ministerio aplazó 2026-Q3. Se mira cada lunes; solo avisa si hay cambios.
    ("istac", "quarterly"): (
        "istac_trimestral",
        "0 10 * * 1",
        "Lunes: datos trimestrales del ISTAC, que se publican sin fecha fija.",
    ),
}

DEFAULT_ARGS = {
    "owner": "observatorio",
    # ingest() ya reintenta errores transitorios en segundos; estos reintentos
    # cubren caídas más largas de la API.
    "retries": 2,
    "retry_delay": timedelta(minutes=20),
    "execution_timeout": timedelta(minutes=10),
}


def raw_asset(dag_id: str) -> Asset:
    return Asset(name=f"observatorio_raw_{dag_id}", group="observatorio")


def build_dag(provider: str, dag_id: str, cron: str, why: str, dataset_ids: list[str]):
    asset = raw_asset(dag_id)

    @dag(
        dag_id=dag_id,
        description=why,
        schedule=CronTriggerTimetable(cron, timezone=TZ),
        start_date=datetime(2026, 12, 1),
        catchup=False,  # la API devuelve el histórico completo; no hay huecos que rellenar
        max_active_runs=1,  # el MVP asume un único escritor por directorio de datos
        default_args=DEFAULT_ARGS,
        tags=[provider, "raw", "observatorio"],
        doc_md=__doc__,
    )
    def ingest_dag():
        @task(map_index_template="{{ dataset_id }}")
        def fetch(dataset_id: str) -> dict:
            return fetch_dataset(dataset_id, CATALOG, DATA_DIR)

        @task
        def resumen(results) -> dict:
            summary = summarize(results)
            print(f"Nuevos: {summary['nuevos'] or 'ninguno'} | Sin cambios: {summary['sin_cambios']}")
            return summary

        @task.short_circuit
        def hay_novedades(summary: dict) -> bool:
            return bool(summary["nuevos"])

        @task(outlets=[asset])
        def anunciar(summary: dict, *, outlet_events=None) -> None:
            # Los extras viajan con el evento: el DAG consumidor sabrá qué
            # tablas cambiaron sin volver a leer los manifiestos.
            outlet_events[asset].extra = {"nuevos": summary["nuevos"], "raw_paths": summary["raw_paths"]}

        summary = resumen(fetch.expand(dataset_id=dataset_ids))
        hay_novedades(summary) >> anunciar(summary)

    return ingest_dag()


def _by_group() -> dict[tuple[str, str], list[str]]:
    groups: dict[tuple[str, str], list[str]] = {}
    for item in load_catalog(CATALOG).values():
        key = (item.provider, item.frequency)
        if key not in GROUPS:
            # Falla en la carga del DAG (visible en la interfaz) en vez de
            # dejar una tabla del catálogo sin programar en silencio.
            raise ValueError(f"Fuente y frecuencia sin DAG asignado: {key} ({item.id})")
        groups.setdefault(key, []).append(item.id)
    return groups


for _key, _ids in _by_group().items():
    _dag_id, _cron, _why = GROUPS[_key]
    globals()[_dag_id] = build_dag(_key[0], _dag_id, _cron, _why, _ids)
