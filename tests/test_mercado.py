"""Mercado bursátil sin red. Precios y empresas sintéticos, salvo la composición del IBEX."""

import io
import json
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit

from observatorio import mercado
from observatorio.ingest import Response

HASTA = date(2009, 6, 30)

INTERVALOS = """ticker,company,start_date,end_date
AAA,Alfa Corp,1996-01-02,
OLD,Beta Inc.,1996-01-02,2008-06-02
NEW,Beta Renamed Inc.,2008-06-02,
DEAD,Gamma Co,1996-01-02,2008-03-03
FUT,Futura Inc,2008-02-01,
"""
CAMBIOS = """date,action,ticker,company,reason,related,note,source
2008-06-02,remove,OLD,Beta Inc.,rename,NEW,,
2008-06-02,add,NEW,Beta Renamed Inc.,rename,OLD,,
2008-03-03,remove,DEAD,Gamma Co,acquired,,,
"""


def cuerpo_yahoo(simbolo, puntos, tipo="EQUITY"):
    """puntos: {fecha: cierre}, con la forma observada en la respuesta real."""
    momentos = [int(datetime(d.year, d.month, d.day, 14, 30, tzinfo=UTC).timestamp()) for d in puntos]
    return json.dumps({"chart": {"result": [{
        "meta": {"symbol": simbolo, "currency": "USD", "gmtoffset": -18000, "instrumentType": tipo,
                 "longName": simbolo},
        "timestamp": momentos,
        "indicators": {"quote": [{"close": list(puntos.values())}], "adjclose": [{"adjclose": list(puntos.values())}]},
    }], "error": None}}).encode()


def anual(c2005, c2006, c2007, c2008, c2009):
    return {date(2005, 12, 30): c2005, date(2006, 12, 29): c2006, date(2007, 12, 31): c2007,
            date(2008, 12, 31): c2008, date(2009, 6, 30): c2009}


PRECIOS = {
    "AAA": anual(10, 11, 22, 11, 22),
    "NEW": anual(10, 30, 15, 60, 30),
    # Con precios, pero no estaba en el índice a 31/12/2007: no puede elegirse para 2008.
    "FUT": anual(1, 1, 100, 100, 100),
    "^SP500TR": anual(100, 110, 121, 121, 133.1),
}


class Falso:
    def __init__(self, limite=None):
        self.pedidos, self.limite = [], limite

    def __call__(self, url):
        self.pedidos.append(url)
        if self.limite is not None and len(self.pedidos) > self.limite:
            raise HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())
        if "Intervals" in url:
            return Response(INTERVALOS.encode(), url, {})
        if "changes" in url:
            return Response(CAMBIOS.encode(), url, {})
        simbolo = unquote(urlsplit(url).path.rsplit("/", 1)[1])
        if simbolo not in PRECIOS:
            raise HTTPError(url, 404, "Not Found", {}, io.BytesIO())
        return Response(cuerpo_yahoo(simbolo, PRECIOS[simbolo]), url, {})


class MercadoTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.datos = Path(temporal.name)
        self.config = mercado.cargar_config()

    def descargar(self, fetcher):
        return mercado.descargar(self.config, self.datos, HASTA, fetcher=fetcher, pausa=0, avisar=lambda _: None)

    def test_regla_elige_la_ganadora_del_anio_anterior(self):
        self.descargar(Falso())
        r = mercado.analizar(self.config, self.datos, HASTA)["indices"]["sp500"]
        elegidas = [(a["anio"], a["codigo"], round(a["rent"], 6)) for a in r["anios"]]
        # 2007: Beta (+200 % en 2006) cae 50 %, con el código de entonces, OLD.
        # 2008: Alfa (+100 %) cae 50 %. 2009, parcial: Beta (+300 %) cae 50 %.
        self.assertEqual(elegidas, [(2007, "OLD", -0.5), (2008, "AAA", -0.5), (2009, "NEW", -0.5)])
        self.assertEqual([a["parcial"] for a in r["anios"]], [False, False, True])
        self.assertAlmostEqual(r["resumen"]["final"]["estrategia"], 0.125)
        self.assertAlmostEqual(r["resumen"]["final"]["referencia"], 1.21)
        self.assertAlmostEqual(r["resumen"]["caida_maxima"], -0.875)

    def test_cobertura_cuenta_las_empresas_sin_precio(self):
        self.descargar(Falso())
        primero = mercado.analizar(self.config, self.datos, HASTA)["indices"]["sp500"]["anios"][0]
        self.assertEqual((primero["con_datos"], primero["miembros"]), (2, 3))

    def test_empresa_absorbida_no_hereda_un_simbolo_reutilizado(self):
        comp = mercado.ComposicionSP500(
            [{"ticker": "DEAD", "company": "Gamma Co", "start_date": "1996-01-02", "end_date": "2008-03-03"}],
            [{"date": "2008-03-03", "action": "remove", "ticker": "DEAD", "reason": "acquired", "related": ""}])
        self.assertIsNone(comp.en(date(2007, 12, 31))[0].simbolo)

    def test_descarga_interrumpida_se_reanuda(self):
        with self.assertRaises(mercado.LimiteDePeticiones):
            self.descargar(Falso(limite=10))
        segundo = Falso()
        self.descargar(segundo)
        self.assertFalse(any("Intervals" in u for u in segundo.pedidos))
        tercero = Falso()
        self.descargar(tercero)
        self.assertEqual(tercero.pedidos, [])

    def test_raw_alterado_se_detecta(self):
        self.descargar(Falso())
        almacen = mercado.Almacen(self.datos, HASTA)
        ruta = self.datos / almacen.archivos["AAA"]["raw_path"]
        ruta.write_bytes((self.datos / almacen.archivos["NEW"]["raw_path"]).read_bytes())
        with self.assertRaises(ValueError):
            almacen.leer("AAA")

    def test_accion_sin_cierre_ajustado_se_rechaza(self):
        datos = json.loads(cuerpo_yahoo("AAA", PRECIOS["AAA"]))
        del datos["chart"]["result"][0]["indicators"]["adjclose"]
        with self.assertRaises(ValueError):
            mercado.leer_precios(json.dumps(datos).encode())

    def test_informe_se_genera_sin_recursos_externos(self):
        self.descargar(Falso())
        html = mercado.informe(self.config, self.datos, HASTA).read_text("utf-8")
        self.assertIn("Beta Inc.", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("src=", html)


class IbexTests(unittest.TestCase):
    def setUp(self):
        self.ibex = mercado.composiciones_ibex(mercado.cargar_config())

    def test_composicion_actual(self):
        self.assertEqual(len(set(self.ibex.actuales)), 35)
        actual = self.ibex.codigos(date(2026, 12, 21))
        self.assertIn("TRE", actual)
        self.assertNotIn("ANE", actual)
        self.assertIn("ANE", self.ibex.codigos(date(2026, 12, 20)))

    def test_reconstruccion_mantiene_el_tamano(self):
        # Entre la exclusión de un valor y su relevo puede faltar o sobrar alguno.
        dia = date(1991, 1, 2)
        while dia < date(2026, 12, 28):
            self.assertIn(len(self.ibex.codigos(dia)), range(33, 37), dia)
            dia += timedelta(days=30)

    def test_codigos_antiguos_apuntan_al_simbolo_actual(self):
        simbolos = {m.codigo: m.simbolo for m in self.ibex.en(date(2017, 12, 31))}
        self.assertEqual(simbolos["GAS"], "NTGY.MC")
        self.assertEqual(simbolos["REE"], "RED.MC")


if __name__ == "__main__":
    unittest.main()
