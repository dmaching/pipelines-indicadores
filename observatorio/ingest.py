"""Descargas inmutables por contenido y un manifiesto por intento."""

import hashlib
import json
import math
import os
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from . import __version__
from .registry import Dataset

MAX_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class Response:
    body: bytes
    url: str
    headers: dict[str, str]
    status: int = 200


def download(url: str, *, attempts: int = 3, timeout: int = 30, user_agent: str | None = None) -> Response:
    """Reintenta errores transitorios. No reintenta 4xx salvo 429."""
    if attempts < 1:
        raise ValueError("attempts debe ser positivo")
    for attempt in range(attempts):
        try:
            request = Request(url, headers={
                "User-Agent": user_agent or f"ObservatorioEconomico/{__version__}",
                "Accept": "application/json" if user_agent is None else "*/*",
                "Accept-Encoding": "identity",
            })
            with urlopen(request, timeout=timeout) as response:
                body = response.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise ValueError("Respuesta superior al límite de 50 MiB")
                return Response(body, response.geturl(), dict(response.headers), response.status)
        except HTTPError as error:
            if error.code != 429 and not 500 <= error.code <= 599:
                raise
            if attempt == attempts - 1:
                raise
            retry_after = error.headers.get("Retry-After", "")
            # No se reintenta antes de lo solicitado. Fechas HTTP o esperas
            # largas se devuelven como error para ejecutar de nuevo más tarde.
            if retry_after and (not retry_after.isdigit() or int(retry_after) > 10):
                raise
            time.sleep(max(2 ** attempt, int(retry_after or 0)))
        except (URLError, TimeoutError):
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("Descarga sin resultado")


def validate_ine(body: bytes) -> dict[str, int]:
    """Valida forma mínima; no sustituye las comprobaciones estadísticas."""
    payload = json.loads(body)
    if not isinstance(payload, list) or not payload:
        raise ValueError("INE: se esperaba una lista no vacía de series")
    observations = 0
    numeric = 0
    for series in payload:
        if not isinstance(series, dict) or not {"COD", "Nombre", "Data"} <= series.keys():
            raise ValueError("INE: serie sin COD, Nombre o Data")
        if not isinstance(series["Data"], list):
            raise ValueError("INE: Data debe ser una lista")
        for item in series["Data"]:
            if not isinstance(item, dict) or not {"Fecha", "Valor"} <= item.keys():
                raise ValueError("INE: observación sin Fecha o Valor")
            observations += 1
            numeric += isinstance(item["Valor"], (int, float)) and not isinstance(item["Valor"], bool)
    if not observations or not numeric:
        raise ValueError("INE: respuesta sin observaciones numéricas")
    return {"series": len(payload), "observations": observations}


def validate_istac(body: bytes, table_id: str) -> dict[str, int | str]:
    """Valida forma mínima de un dataset de la API de recursos estadísticos.

    Las observaciones son un texto con una celda por combinación de dimensiones,
    en el orden de estas y separadas por « | »; las que faltan van vacías. Si el
    número de celdas no cuadra, los valores no se pueden asignar a su periodo.
    """
    payload = json.loads(body)
    if not isinstance(payload, dict) or payload.get("id") != table_id:
        raise ValueError(f"ISTAC: se esperaba el dataset {table_id}")
    try:
        sizes = {}
        for dimension in payload["data"]["dimensions"]["dimension"]:
            representations = dimension["representations"]
            codes = [item["code"] for item in representations["representation"]]
            if not codes or len(codes) != representations["total"]:
                raise ValueError(f"ISTAC: dimensión incompleta: {dimension['dimensionId']}")
            sizes[dimension["dimensionId"]] = len(codes)
        cells = payload["data"]["observations"].split(" | ")
        version = payload["urn"]
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"ISTAC: estructura inesperada ({type(error).__name__}: {error})") from error
    if "TIME_PERIOD" not in sizes:
        raise ValueError("ISTAC: dataset sin dimensión TIME_PERIOD")
    if len(cells) != math.prod(sizes.values()):
        raise ValueError(f"ISTAC: {len(cells)} celdas para {math.prod(sizes.values())} combinaciones")
    observations = sum(1 for cell in cells if _is_number(cell))
    if not observations:
        raise ValueError("ISTAC: respuesta sin observaciones numéricas")
    return {"series": len(cells) // sizes["TIME_PERIOD"], "observations": observations, "source_version": version}


def _is_number(text: str) -> bool:
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


def validate(dataset: Dataset, body: bytes) -> dict[str, int | str]:
    if dataset.provider == "istac":
        return validate_istac(body, dataset.table_id)
    return validate_ine(body)


def write_once(path: Path, body: bytes) -> bool:
    """Publica sin sobrescribir; detecta archivos previos corruptos."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != body:
            raise ValueError(f"Contenido previo incompatible: {path}")
        return False
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(body)
    try:
        # Publicar después de cerrar la escritura, en el mismo directorio.
        # El MVP usa un único escritor (documentado en README).
        os.rename(temporary, path)
        return True
    except FileExistsError:
        if path.read_bytes() != body:
            raise ValueError(f"Contenido previo incompatible: {path}") from None
        return False
    finally:
        temporary.unlink(missing_ok=True)


def ingest(dataset: Dataset, root: Path, *, fetcher=download) -> dict:
    started = datetime.now(UTC)
    run_id = started.strftime("%Y%m%dT%H%M%S%fZ") + "_" + uuid4().hex
    code_hash = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        code_hash.update(path.name.encode())
        code_hash.update(path.read_bytes())
    record = {
        "schema_version": 1,
        "run_id": run_id,
        "started_at": started.isoformat(),
        "pipeline_version": __version__,
        "pipeline_sha256": code_hash.hexdigest(),
        "dataset": asdict(dataset),
        "requested_url": dataset.url,
        "requested_scope": "full_available_table",
        "status": "failed",
    }
    try:
        response = fetcher(dataset.url)
        digest = hashlib.sha256(response.body).hexdigest()
        record.update({
            "http_status": response.status,
            "resolved_url": response.url,
            "response_headers": response.headers,
            "sha256": digest,
            "size_bytes": len(response.body),
        })
        try:
            if response.status != 200:
                raise ValueError(f"Estado HTTP inesperado: {response.status}")
            record["validation"] = validate(dataset, response.body)
        except (ValueError, TypeError) as error:
            quarantine = Path("quarantine") / dataset.provider / dataset.id / f"{digest}.bin"
            write_once(root / quarantine, response.body)
            record["quarantine_path"] = quarantine.as_posix()
            raise ValueError(f"Respuesta no válida: {error}") from error
        relative = Path("raw") / dataset.provider / dataset.id / f"{digest}.json"
        created = write_once(root / relative, response.body)
        record.update({"status": "succeeded", "raw_path": relative.as_posix(), "new_content": created})
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {error}"
    record["finished_at"] = datetime.now(UTC).isoformat()
    manifest = root / "runs" / f"{run_id}.json"
    write_once(manifest, (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return record
