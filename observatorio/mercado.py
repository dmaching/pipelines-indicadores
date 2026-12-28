"""Descarga bursátil y análisis de «comprar cada año la ganadora del anterior».

    python -m observatorio.mercado descargar      precios y composición histórica
    python -m observatorio.mercado informe        resultado en JSON y página HTML

Separado del catálogo oficial a propósito: Yahoo Finance no es una fuente
oficial ni estable y sus precios no se redistribuyen. Sin dependencias externas.
"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
import time
import tomllib
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from urllib.error import HTTPError
from urllib.parse import quote, urlencode

from . import __version__
from .ingest import download, write_once

PROJECT_ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = f"Mozilla/5.0 (compatible; ObservatorioEconomico/{__version__})"
INDICES = ("sp500", "ibex35")


class LimiteDePeticiones(RuntimeError):
    """El proveedor pide parar. Se conserva lo descargado y se reanuda después."""


# ---------------------------------------------------------------- composición


@dataclass(frozen=True)
class Miembro:
    codigo: str  # código que cotizaba en la fecha pedida
    empresa: str
    simbolo: str | None  # símbolo actual en Yahoo; None si la empresa ya no cotiza


@dataclass
class ComposicionSP500:
    """Miembros del S&P 500 en cada fecha, con los códigos de entonces."""

    intervalos: list[dict]
    cambios: list[dict]
    _salidas: dict = field(init=False)

    def __post_init__(self):
        self._salidas = {}
        for fila in self.cambios:
            if fila["action"] == "remove":
                self._salidas.setdefault(fila["ticker"], []).append(fila)
        for filas in self._salidas.values():
            filas.sort(key=lambda f: f["date"])

    def en(self, dia: date) -> list[Miembro]:
        clave = dia.isoformat()
        return [
            Miembro(f["ticker"], f["company"], self._simbolo(f["ticker"], clave))
            for f in self.intervalos
            if f["start_date"] <= clave and (not f["end_date"] or f["end_date"] > clave)
        ]

    def _simbolo(self, codigo: str, desde: str) -> str | None:
        """Sigue los cambios de código hasta hoy.

        Si la empresa fue absorbida o quebró, su código puede pertenecer hoy a
        otra: se descarta en vez de atribuirle precios ajenos.
        """
        vistos = set()
        while (codigo, desde) not in vistos:
            vistos.add((codigo, desde))
            salida = next((f for f in self._salidas.get(codigo, []) if f["date"] > desde), None)
            if salida is None:
                break
            if salida["reason"] == "rename" and salida["related"]:
                codigo, desde = salida["related"], salida["date"]
                continue
            if salida["reason"] in ("acquired", "bankruptcy"):
                return None
            # Salió del índice, pero pudo seguir cotizando. Si otra empresa entró
            # después con el mismo código, el símbolo ya no es suyo.
            empresa = next((f["company"] for f in self.intervalos
                            if f["ticker"] == codigo and f["end_date"] == salida["date"]), None)
            if any(f["ticker"] == codigo and f["start_date"] > salida["date"] and f["company"] != empresa
                   for f in self.intervalos):
                return None
            break
        return codigo.replace(".", "-")


@dataclass
class ComposicionIbex:
    """Reconstruye el IBEX 35 desde la composición actual hacia atrás.

    El documento de BME lista los códigos afectados en cada revisión. Yendo
    hacia atrás no hay ambigüedad: si el código está en el índice, entró ese
    día; si no está, salió.
    """

    actuales: list[str]
    cambios: list[tuple[str, list[str]]]
    renombrados: dict[str, str]

    def codigos(self, dia: date) -> set[str]:
        miembros = set(self.actuales)
        for fecha, codigos in sorted(self.cambios, reverse=True):
            if fecha <= dia.isoformat():
                break
            miembros ^= set(codigos)
        return miembros

    def en(self, dia: date) -> list[Miembro]:
        return [
            Miembro(c, c, self.renombrados.get(c, c).replace(".", "-") + ".MC")
            for c in sorted(self.codigos(dia))
        ]


# ------------------------------------------------------------------- precios


def leer_precios(cuerpo: bytes) -> dict:
    """Extrae cierres ajustados (dividendos y desdobles). Falla si no hay ninguno."""
    grafico = json.loads(cuerpo)["chart"]
    if grafico.get("error") or not grafico.get("result"):
        raise ValueError(f"Yahoo: {grafico.get('error')}")
    datos = grafico["result"][0]
    meta = datos["meta"]
    ajustados = datos["indicators"].get("adjclose") or [{}]
    cierres = ajustados[0].get("adjclose")
    if cierres is None:  # índices y divisas pueden no traer cierre ajustado
        if meta.get("instrumentType") not in ("INDEX", "CURRENCY"):
            raise ValueError("Yahoo: acción sin cierres ajustados")
        cierres = datos["indicators"]["quote"][0].get("close", [])
    momentos = datos.get("timestamp") or []
    if len(momentos) != len(cierres):
        raise ValueError("Yahoo: fechas y cierres de distinta longitud")
    desfase = meta.get("gmtoffset", 0)
    serie = {}
    for momento, cierre in zip(momentos, cierres, strict=True):
        if isinstance(cierre, (int, float)) and cierre > 0:
            serie[datetime.fromtimestamp(momento + desfase, UTC).date()] = float(cierre)
    if not serie:
        raise ValueError("Yahoo: sin cierres válidos")
    return {
        "nombre": meta.get("longName") or meta.get("shortName") or meta["symbol"],
        "moneda": meta.get("currency"),
        "fechas": sorted(serie),
        "cierres": [serie[d] for d in sorted(serie)],
    }


def url_precios(simbolo: str, desde: date, hasta: date) -> str:
    def segundos(dia):
        return int(datetime(dia.year, dia.month, dia.day, tzinfo=UTC).timestamp())

    consulta = urlencode({
        "period1": segundos(desde), "period2": segundos(hasta + timedelta(days=1)),
        "interval": "1d", "events": "div,splits",
    })
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(simbolo, safe='')}?{consulta}"


def cargar_config(raiz: Path = PROJECT_ROOT) -> dict:
    with (raiz / "config" / "mercado.toml").open("rb") as archivo:
        config = tomllib.load(archivo)
    if config.get("schema_version") != 1:
        raise ValueError("Versión de mercado.toml no admitida")
    with (raiz / "config" / "ibex35_cambios.csv").open(encoding="utf-8", newline="") as archivo:
        config["ibex35"]["cambios"] = [(f["fecha"], f["codigos"].split()) for f in csv.DictReader(archivo)]
    return config


class Almacen:
    """RAW comprimido e índice de cada descarga, identificada por su fecha final."""

    def __init__(self, data_dir: Path, hasta: date):
        self.raiz = Path(data_dir)
        self.ruta_indice = self.raiz / "mercado" / "descargas" / f"{hasta}.json"
        self.indice = {"schema_version": 1, "hasta": hasta.isoformat(), "archivos": {}}
        if self.ruta_indice.exists():
            self.indice = json.loads(self.ruta_indice.read_text("utf-8"))

    @property
    def archivos(self) -> dict:
        return self.indice["archivos"]

    def guardar(self, clave: str, url: str, cuerpo: bytes) -> None:
        huella = hashlib.sha256(cuerpo).hexdigest()
        proveedor = "yahoo" if "yahoo" in url else "github"
        relativa = Path("raw") / proveedor / quote(clave, safe="") / f"{huella}.gz"
        # mtime=0: mismo contenido, mismo archivo. La huella es la del original.
        write_once(self.raiz / relativa, gzip.compress(cuerpo, mtime=0))
        self._anotar(clave, {"estado": "ok", "url": url, "sha256": huella, "raw_path": relativa.as_posix()})

    def anotar_ausente(self, clave: str, url: str, motivo: str) -> None:
        self._anotar(clave, {"estado": "sin_datos", "url": url, "motivo": motivo})

    def _anotar(self, clave: str, datos: dict) -> None:
        self.archivos[clave] = datos | {"descargado": datetime.now(UTC).isoformat()}

    def cerrar(self) -> None:
        """Publica el índice entero o nada, para poder reanudar tras un corte."""
        self.ruta_indice.parent.mkdir(parents=True, exist_ok=True)
        temporal = self.ruta_indice.with_suffix(".tmp")
        temporal.write_text(json.dumps(self.indice, ensure_ascii=False, indent=1), "utf-8")
        os.replace(temporal, self.ruta_indice)

    def leer(self, clave: str) -> bytes | None:
        entrada = self.archivos.get(clave)
        if not entrada or entrada["estado"] != "ok":
            return None
        cuerpo = gzip.decompress((self.raiz / entrada["raw_path"]).read_bytes())
        if hashlib.sha256(cuerpo).hexdigest() != entrada["sha256"]:
            raise ValueError(f"RAW alterado: {entrada['raw_path']}")
        return cuerpo


def composiciones_ibex(config: dict) -> ComposicionIbex:
    ibex = config["ibex35"]
    return ComposicionIbex(ibex["actuales"], ibex["cambios"], ibex["renombrados"])


def composiciones(config: dict, almacen: Almacen) -> dict:
    def filas(clave):
        cuerpo = almacen.leer(clave)
        if cuerpo is None:
            raise ValueError(f"Falta {clave}: ejecuta antes «descargar»")
        return list(csv.DictReader(io.StringIO(cuerpo.decode("utf-8-sig"))))

    return {
        "sp500": ComposicionSP500(filas("sp500_componentes"), filas("sp500_cambios")),
        "ibex35": composiciones_ibex(config),
    }


def simbolos_necesarios(config: dict, comps: dict, hasta: date) -> list[str]:
    primero = date.fromisoformat(config["precios"]["desde"]).year + 1
    simbolos = {config[i]["referencia"]: None for i in INDICES} | {config["divisa"]["simbolo"]: None}
    # Orden estable: referencias, IBEX (corto) y S&P 500.
    for indice in ("ibex35", "sp500"):
        for anio in range(primero, hasta.year + 1):
            for miembro in comps[indice].en(min(date(anio, 12, 31), hasta)):
                if miembro.simbolo:
                    simbolos[miembro.simbolo] = None
    return list(simbolos)


def descargar(config: dict, data_dir: Path, hasta: date, *, fetcher=None, pausa=None, avisar=print) -> dict:
    """Descarga lo que falte para `hasta`. Repetirla solo pide lo pendiente."""
    if fetcher is None:
        def fetcher(url):
            return download(url, user_agent=USER_AGENT)
    pausa = config["precios"]["pausa_segundos"] if pausa is None else pausa
    almacen = Almacen(data_dir, hasta)
    fallos = []
    try:
        for clave, campo in (("sp500_componentes", "componentes_url"), ("sp500_cambios", "cambios_url")):
            if clave not in almacen.archivos:
                url = config["sp500"][campo]
                cuerpo = fetcher(url).body
                if b"ticker" not in cuerpo[:200]:
                    raise ValueError(f"{clave}: no es el CSV esperado")
                almacen.guardar(clave, url, cuerpo)
        desde = date.fromisoformat(config["precios"]["desde"])
        simbolos = simbolos_necesarios(config, composiciones(config, almacen), hasta)
        pendientes = [s for s in simbolos if s not in almacen.archivos]
        avisar(f"{len(simbolos)} símbolos, {len(pendientes)} pendientes")
        for n, simbolo in enumerate(pendientes, 1):
            url = url_precios(simbolo, desde, hasta)
            try:
                cuerpo = fetcher(url).body
                leer_precios(cuerpo)
                almacen.guardar(simbolo, url, cuerpo)
            except HTTPError as error:
                if error.code in (401, 403, 429):
                    raise LimiteDePeticiones(
                        f"Yahoo responde {error.code}. Espera un rato y repite: seguirá donde estaba."
                    ) from error
                if error.code in (400, 404):  # excluida de bolsa o sin historia en el periodo
                    almacen.anotar_ausente(simbolo, url, f"HTTP {error.code}")
                else:
                    fallos.append(simbolo)
            except (ValueError, KeyError, TypeError) as error:
                almacen.anotar_ausente(simbolo, url, str(error))
            except OSError as error:  # red: queda pendiente para la próxima vez
                fallos.append(simbolo)
                avisar(f"{simbolo}: {error}")
                if len(fallos) >= 10:
                    raise
            if n % 25 == 0:
                almacen.cerrar()
                avisar(f"{n}/{len(pendientes)}")
            time.sleep(pausa)
    finally:
        almacen.cerrar()
    estados = [a["estado"] for a in almacen.archivos.values()]
    return {"ok": estados.count("ok"), "sin_datos": estados.count("sin_datos"), "fallos": fallos}


# ------------------------------------------------------------------ análisis


class Precios:
    def __init__(self, almacen: Almacen):
        self.almacen = almacen
        self._series = {}

    def serie(self, simbolo: str | None) -> dict | None:
        if simbolo is None:
            return None
        if simbolo not in self._series:
            cuerpo = self.almacen.leer(simbolo)
            self._series[simbolo] = leer_precios(cuerpo) if cuerpo else None
        return self._series[simbolo]

    def cierre(self, simbolo, dia: date, margen: int = 10):
        """Último cierre hasta `dia`, si es de los `margen` días anteriores."""
        serie = self.serie(simbolo)
        if not serie:
            return None
        n = bisect_left(serie["fechas"], dia + timedelta(days=1)) - 1
        if n < 0 or serie["fechas"][n] < dia - timedelta(days=margen):
            return None
        return serie["cierres"][n]

    def rentabilidad(self, simbolo, inicio: date, fin: date):
        a, b = self.cierre(simbolo, inicio), self.cierre(simbolo, fin)
        return b / a - 1 if a and b else None

    def tramo(self, simbolo, inicio: date, fin: date) -> list[float]:
        """Cierres relativos al de `inicio`, hasta `fin` o hasta dejar de cotizar."""
        base, serie = self.cierre(simbolo, inicio), self.serie(simbolo)
        if not base:
            return []
        i, j = bisect_left(serie["fechas"], inicio + timedelta(days=1)), bisect_left(
            serie["fechas"], fin + timedelta(days=1))
        return [c / base for c in serie["cierres"][i:j]]


def parecidos(a: str, b: str) -> bool:
    """¿Comparten alguna palabra propia? Detecta símbolos reutilizados."""
    comunes = {"inc", "corp", "corporation", "company", "co", "the", "group", "holdings", "plc",
               "international", "technologies", "technology", "sa", "s", "a", "ltd", "and", "of", "class"}

    def palabras(texto):
        limpio = "".join(c if c.isalnum() else " " for c in texto.lower())
        return set(limpio.split()) - comunes

    return bool(palabras(a) & palabras(b)) or not palabras(a)


def analizar_indice(clave: str, config: dict, comp, precios: Precios, hasta: date, desde_anio: int) -> dict:
    """Con los miembros a 31/12 del año A-1, compra al cierre la mejor de A-1 y la mantiene en A.

    No usa información posterior a la compra.
    """
    datos = config[clave]
    anios, curva, valor, pico, caida_maxima = [], [], 1.0, 1.0, 0.0
    for anio in range(desde_anio, hasta.year + 1):
        previo, inicio, fin = date(anio - 2, 12, 31), date(anio - 1, 12, 31), min(date(anio, 12, 31), hasta)
        miembros = comp.en(inicio)
        ranking = []  # (rentabilidad en A-1, miembro)
        for m in miembros:
            r = precios.rentabilidad(m.simbolo, previo, inicio)
            if r is not None:
                ranking.append((r, m))
        ranking.sort(key=lambda x: (-x[0], x[1].codigo))
        if not ranking:
            continue
        previa, elegida = ranking[0]
        tramo = precios.tramo(elegida.simbolo, inicio, fin)
        if not tramo:
            continue
        for relativo in tramo:
            pico = max(pico, valor * relativo)
            caida_maxima = min(caida_maxima, valor * relativo / pico - 1)
        rent = tramo[-1] - 1
        diez = [t[-1] - 1 for _, m in ranking[:10] if (t := precios.tramo(m.simbolo, inicio, fin))]
        todas = [t[-1] - 1 for _, m in ranking if (t := precios.tramo(m.simbolo, inicio, fin))]
        referencia = precios.rentabilidad(datos["referencia"], inicio, fin)
        valor *= 1 + rent
        nombre = precios.serie(elegida.simbolo)["nombre"]
        anios.append({
            "anio": anio,
            "parcial": fin < date(anio, 12, 31),
            "codigo": elegida.codigo,
            "simbolo": elegida.simbolo,
            "empresa": elegida.empresa if elegida.empresa != elegida.codigo else nombre,
            "revisar_nombre": elegida.empresa != elegida.codigo and not parecidos(elegida.empresa, nombre),
            "dejo_de_cotizar": precios.cierre(elegida.simbolo, fin) is None,
            "rent_previa": previa,
            "rent": rent,
            "referencia": referencia,
            "diez": sum(diez) / len(diez),
            "mediana": median(todas),
            "siguientes": [{"codigo": m.codigo, "rent_previa": r} for r, m in ranking[1:3]],
            "miembros": len(miembros),
            "con_datos": len(ranking),
        })
    comparables = [a for a in anios if a["referencia"] is not None]
    v = {"estrategia": 1.0, "diez": 1.0, "referencia": 1.0}
    for a in comparables:
        v["estrategia"] *= 1 + a["rent"]
        v["diez"] *= 1 + a["diez"]
        v["referencia"] *= 1 + a["referencia"]
        curva.append({"anio": a["anio"], **v})
    resumen = None
    if comparables:
        inicio = date(comparables[0]["anio"] - 1, 12, 31)
        duracion = (hasta - inicio).days / 365.25
        mejor = max(comparables, key=lambda a: (1 + a["rent"]) / (1 + a["referencia"]))
        resumen = {
            "desde": comparables[0]["anio"],
            "final": v,
            "anual": {k: x ** (1 / duracion) - 1 for k, x in v.items()},
            "anios": len(comparables),
            "anios_por_encima": sum(a["rent"] > a["referencia"] for a in comparables),
            "peor": min(comparables, key=lambda a: a["rent"]),
            "mejor": mejor,
            # Qué queda si el año más favorable se hubiera ganado solo lo del índice.
            "final_sin_mejor": v["estrategia"] / (1 + mejor["rent"]) * (1 + mejor["referencia"]),
            "caida_maxima": caida_maxima,
        }
    return {"nombre": datos["nombre"], "moneda": datos["moneda"], "referencia_nota": datos["referencia_nota"],
            "anios": anios, "curva": curva, "resumen": resumen}


def comparar_mercados(config: dict, precios: Precios, hasta: date, desde_anio: int) -> list[dict]:
    """IBEX 35 y S&P 500 con dividendos, ambos en euros."""
    filas = []
    for anio in range(desde_anio, hasta.year + 1):
        inicio, fin = date(anio - 1, 12, 31), min(date(anio, 12, 31), hasta)
        eeuu = precios.rentabilidad(config["sp500"]["referencia"], inicio, fin)
        espana = precios.rentabilidad(config["ibex35"]["referencia"], inicio, fin)
        divisa = precios.rentabilidad(config["divisa"]["simbolo"], inicio, fin)
        if None in (eeuu, espana, divisa):
            continue
        filas.append({"anio": anio, "ibex35": espana, "sp500_usd": eeuu, "sp500_eur": (1 + eeuu) / (1 + divisa) - 1})
    return filas


def analizar(config: dict, data_dir: Path, hasta: date, desde_anio: int = 2007) -> dict:
    minimo = date.fromisoformat(config["precios"]["desde"]).year + 2
    if desde_anio < minimo:
        raise ValueError(f"Con esos precios, el primer año posible es {minimo}")
    almacen = Almacen(data_dir, hasta)
    comps, precios = composiciones(config, almacen), Precios(almacen)
    return {
        "generado": datetime.now(UTC).isoformat(),
        "hasta": hasta.isoformat(),
        "indices": {i: analizar_indice(i, config, comps[i], precios, hasta, desde_anio) for i in INDICES},
        "mercados": comparar_mercados(config, precios, hasta, desde_anio),
    }


def informe(config: dict, data_dir: Path, hasta: date, desde_anio: int = 2007) -> Path:
    from .mercado_informe import pagina

    resultado = analizar(config, data_dir, hasta, desde_anio)
    carpeta = Path(data_dir) / "mercado" / "informes" / hasta.isoformat()
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), "utf-8")
    destino = carpeta / "index.html"
    destino.write_text(pagina(resultado), "utf-8")
    return destino


def ultima_descarga(data_dir: Path) -> date:
    indices = sorted((Path(data_dir) / "mercado" / "descargas").glob("*.json"))
    if not indices:
        raise ValueError("No hay descargas: ejecuta antes «descargar»")
    return date.fromisoformat(indices[-1].stem)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m observatorio.mercado", description="Mercado bursátil")
    parser.add_argument("--data-dir", type=Path, default=PROJECT_ROOT / "data")
    ordenes = parser.add_subparsers(dest="orden", required=True)
    for nombre in ("descargar", "informe"):
        orden = ordenes.add_parser(nombre)
        orden.add_argument("--hasta", type=date.fromisoformat, help="AAAA-MM-DD, último día incluido")
        if nombre == "informe":
            orden.add_argument("--desde", type=int, default=2007, help="Primer año de inversión")
    args = parser.parse_args(argv)
    try:
        config = cargar_config()
        if args.orden == "descargar":
            hasta = args.hasta or date.today() - timedelta(days=1)
            resultado = descargar(config, args.data_dir, hasta)
            print(f"Hasta {hasta}: {resultado['ok']} con datos, {resultado['sin_datos']} sin datos, "
                  f"{len(resultado['fallos'])} fallos")
            return int(bool(resultado["fallos"]))
        print(informe(config, args.data_dir, args.hasta or ultima_descarga(args.data_dir), args.desde))
        return 0
    except (LimiteDePeticiones, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
