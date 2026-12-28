"""Página HTML autocontenida del análisis bursátil: sin JavaScript ni red."""

from datetime import date
from html import escape
from math import ceil, floor, log10

ESTILO = """
:root{--fondo:#f3f5f6;--sup:#fff;--tinta:#14212b;--tenue:#55656f;--linea:#cdd6dc;--a:#1d5c7a;--b:#7b8b95;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--fondo:#0f1a21;--sup:#15232c;--tinta:#e6ecef;--tenue:#9aaab4;--linea:#2a3a44;
--a:#7fbcd8;--b:#8b9ba5}}
*{box-sizing:border-box}body{margin:0;background:var(--fondo);color:var(--tinta);font:17px/1.55 system-ui,'Segoe UI',sans-serif;
font-variant-numeric:tabular-nums}main{max-width:62rem;margin:auto;padding:2.5rem 1.25rem 4rem}
h1,h2,h3{font-family:Charter,Cambria,Georgia,serif;line-height:1.15;text-wrap:balance;margin:0}h1{font-size:clamp(1.9rem,5vw,3rem)}
h2{font-size:1.65rem;margin-top:3.5rem}h3{font-size:1.15rem;margin-top:2rem}p,li{max-width:68ch}.tenue,figcaption{color:var(--tenue)}
.cifras{display:grid;grid-template-columns:repeat(auto-fit,minmax(11rem,1fr));gap:1.25rem;margin:1.5rem 0;padding:0}
.cifras div{border-top:2px solid var(--linea);padding-top:.5rem}.cifras dt{color:var(--tenue);font-size:.9rem}
.cifras dd{margin:0;font-size:1.6rem;font-weight:600}.cifras small{display:block;font-size:.85rem;font-weight:400;color:var(--tenue)}
figure{margin:1.5rem 0}svg{display:block;width:100%;height:auto;background:var(--sup)}svg text{fill:var(--tenue);font-size:13px}
svg .nombre{fill:var(--tinta);font-weight:600}.tabla{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem;
background:var(--sup)}th,td{padding:.45rem .7rem;text-align:right;border-bottom:1px solid var(--linea);white-space:nowrap}
th{color:var(--tenue);font-weight:600;white-space:normal;vertical-align:bottom}td.t,th.t{text-align:left}.empresa{white-space:normal;min-width:11rem}
.clave{display:flex;flex-wrap:wrap;gap:.3rem 1.2rem;margin-bottom:.5rem}.clave i{display:inline-block;width:.8rem;height:.8rem;
margin-right:.4rem;border-radius:2px}
"""


def pct(valor, signo=True) -> str:
    if valor is None:
        return "s. d."
    texto = f"{valor * 100:+.1f}" if signo else f"{valor * 100:.1f}"
    return texto.replace(".", ",").replace("-", "\u2212") + "\u00a0%"


def dinero(multiplo: float, moneda: str) -> str:
    return f"{multiplo * 1000:,.0f}".replace(",", ".") + ("\u00a0€" if moneda == "EUR" else "\u00a0$")


def fecha(iso: str) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y")


def lineas(curva: list[dict], moneda: str) -> str:
    """Valor de 1.000 en escala logarítmica: igual pendiente, igual rentabilidad."""
    ancho, alto, izq, der, arr, aba = 900, 380, 80, 190, 20, 36
    puntos = [{"anio": curva[0]["anio"] - 1, "estrategia": 1.0, "referencia": 1.0}, *curva]
    valores = [p[k] for p in puntos for k in ("estrategia", "referencia")]
    bajo, alto_v = floor(log10(min(valores) * 0.95)), ceil(log10(max(valores) * 1.05))

    def x(i):
        return izq + i * (ancho - izq - der) / (len(puntos) - 1)

    def y(v):
        return arr + (alto_v - log10(v)) / (alto_v - bajo) * (alto - arr - aba)

    partes = []
    for exponente in range(bajo, alto_v + 1):
        v = 10.0 ** exponente
        partes.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="var(--linea)"/>'
                      f'<text x="{izq - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{dinero(v, moneda)}</text>')
    paso = max(1, ceil(len(puntos) / 10))
    for i in range(0, len(puntos), paso):
        partes.append(f'<text x="{x(i):.1f}" y="{alto - 10}" text-anchor="middle">{puntos[i]["anio"]}</text>')
    finales = {k: y(puntos[-1][k]) for k in ("estrategia", "referencia")}
    if abs(finales["estrategia"] - finales["referencia"]) < 36:  # que las etiquetas no se pisen
        arriba, abajo = sorted(finales, key=lambda k: finales[k])
        centro = sum(finales.values()) / 2
        finales[arriba], finales[abajo] = centro - 18, centro + 18
    for clave, color, nombre in (("referencia", "--b", "Índice"), ("estrategia", "--a", "Ganadora anterior")):
        trazo = " ".join(f"{x(i):.1f},{y(p[clave]):.1f}" for i, p in enumerate(puntos))
        partes.append(f'<polyline points="{trazo}" fill="none" stroke="var({color})" stroke-width="2"/>')
        for i, p in enumerate(puntos):
            partes.append(f'<circle cx="{x(i):.1f}" cy="{y(p[clave]):.1f}" r="4" fill="var({color})">'
                          f'<title>{nombre}, cierre de {p["anio"]}: {dinero(p[clave], moneda)}</title></circle>')
        partes.append(f'<text class="nombre" x="{ancho - der + 12}" y="{finales[clave]:.1f}">{nombre}</text>'
                      f'<text x="{ancho - der + 12}" y="{finales[clave] + 16:.1f}">{dinero(puntos[-1][clave], moneda)}</text>')
    return (f'<svg viewBox="0 0 {ancho} {alto}" role="img" aria-label="Evolución de 1.000 invertidos">'
            + "".join(partes) + "</svg>")


def barras(filas: list[dict]) -> str:
    """Rentabilidad anual del IBEX 35 y del S&P 500, ambos en euros."""
    ancho, alto, izq, arr, aba = 900, 320, 60, 16, 32
    valores = [f[k] for f in filas for k in ("ibex35", "sp500_eur")]
    maximo, minimo = ceil(max(*valores, 0.1) * 5) / 5, floor(min(*valores, 0) * 5) / 5

    def y(v):
        return arr + (maximo - v) / (maximo - minimo) * (alto - arr - aba)

    partes = []
    for n in range(round(minimo * 5), round(maximo * 5) + 1):
        etiqueta = f"{n * 20} %".replace("-", "\u2212")
        partes.append(f'<line x1="{izq}" x2="{ancho - 8}" y1="{y(n / 5):.1f}" y2="{y(n / 5):.1f}" '
                      f'stroke="var({"--tenue" if n == 0 else "--linea"})"/>'
                      f'<text x="{izq - 8}" y="{y(n / 5) + 4:.1f}" text-anchor="end">{etiqueta}</text>')
    hueco = (ancho - 8 - izq) / len(filas)
    grosor = min(18, hueco * 0.36)
    for i, f in enumerate(filas):
        centro = izq + hueco * (i + 0.5)
        for desplaza, clave, color, nombre in ((-grosor - 1, "ibex35", "--a", "IBEX 35"), (1, "sp500_eur", "--b", "S&amp;P 500")):
            v = f[clave]
            partes.append(f'<rect x="{centro + desplaza:.1f}" y="{min(y(v), y(0)):.1f}" width="{grosor:.1f}" '
                          f'height="{max(abs(y(v) - y(0)), 1):.1f}" rx="2" fill="var({color})">'
                          f'<title>{nombre} en {f["anio"]}: {pct(v)}</title></rect>')
        if len(filas) <= 14 or i % 2 == 0:
            partes.append(f'<text x="{centro:.1f}" y="{alto - 8}" text-anchor="middle">{f["anio"]}</text>')
    return f'<svg viewBox="0 0 {ancho} {alto}" role="img" aria-label="Rentabilidad anual">' + "".join(partes) + "</svg>"


def seccion_indice(datos: dict) -> str:
    r, moneda, nombre = datos["resumen"], datos["moneda"], escape(datos["nombre"])
    if not r:
        return f"<section><h2>{nombre}</h2><p>Sin datos suficientes.</p></section>"
    peor, mejor = r["peor"], r["mejor"]
    filas = []
    for a in reversed(datos["anios"]):
        notas = "".join([" *" if a["parcial"] else "", " †" if a["dejo_de_cotizar"] else "",
                         " ‡" if a["revisar_nombre"] else ""])
        filas.append(
            f'<tr><td class="t">{a["anio"]}{notas}</td><td class="t empresa">{escape(a["empresa"])} ({escape(a["codigo"])})</td>'
            f'<td>{pct(a["rent_previa"])}</td><td><strong>{pct(a["rent"])}</strong></td><td>{pct(a["referencia"])}</td>'
            f'<td>{pct(a["diez"])}</td><td>{pct(a["mediana"])}</td><td>{a["con_datos"]} de {a["miembros"]}</td></tr>')
    return f"""<section><h2>{nombre}: comprar cada enero la ganadora del año anterior</h2>
<dl class="cifras">
<div><dt>1.000 desde enero de {r["desde"]}</dt><dd>{dinero(r["final"]["estrategia"], moneda)}
<small>índice: {dinero(r["final"]["referencia"], moneda)}</small></dd></div>
<div><dt>Rentabilidad anualizada</dt><dd>{pct(r["anual"]["estrategia"])}<small>índice: {pct(r["anual"]["referencia"])}</small></dd></div>
<div><dt>Años por encima del índice</dt><dd>{r["anios_por_encima"]} de {r["anios"]}</dd></div>
<div><dt>Mayor caída desde máximos</dt><dd>{pct(r["caida_maxima"])}<small>con cierres diarios</small></dd></div>
</dl>
<p>El peor año fue {peor["anio"]}, con {escape(peor["empresa"])}: {pct(peor["rent"])}. El más favorable frente al índice,
{mejor["anio"]}, con {escape(mejor["empresa"])}: {pct(mejor["rent"])}. Si ese año se hubiera ganado solo lo que ganó el índice,
los 1.000 iniciales serían {dinero(r["final_sin_mejor"], moneda)}. Repartir entre las diez mejores del año anterior
habría dado {dinero(r["final"]["diez"], moneda)}.</p>
<figure>{lineas(datos["curva"], moneda)}<figcaption>Valor de 1.000 al cierre de cada año, en escala logarítmica.
Índice: {escape(datos["referencia_nota"])}. Sin impuestos ni comisiones de compraventa.</figcaption></figure>
<div class="tabla"><table><thead><tr><th class="t">Año</th><th class="t">Ganadora del año anterior</th><th>Lo que había subido</th>
<th>Lo que hizo después</th><th>Índice</th><th>Diez mejores</th><th>Acción mediana</th><th>Con datos</th></tr></thead>
<tbody>{"".join(filas)}</tbody></table></div></section>"""


def pagina(resultado: dict) -> str:
    mercados = resultado["mercados"]
    comparacion = ""
    if mercados:
        acumulado = {k: 1.0 for k in ("ibex35", "sp500_eur", "sp500_usd")}
        for f in mercados:
            for k in acumulado:
                acumulado[k] *= 1 + f[k]
        mejores = sum(f["ibex35"] > f["sp500_eur"] for f in mercados)
        cuerpo = "".join(f'<tr><td class="t">{f["anio"]}</td><td>{pct(f["ibex35"])}</td><td>{pct(f["sp500_eur"])}</td>'
                         f'<td>{pct(f["sp500_usd"])}</td></tr>' for f in reversed(mercados))
        comparacion = f"""<section><h2>España frente a Estados Unidos, en euros</h2>
<p>El IBEX 35 superó al S&amp;P 500 en {mejores} de {len(mercados)} años. 1.000 € invertidos en enero de {mercados[0]["anio"]}
serían hoy {dinero(acumulado["ibex35"], "EUR")} en el IBEX 35 y {dinero(acumulado["sp500_eur"], "EUR")} en el S&amp;P 500,
ambos con dividendos.</p>
<figure><div class="clave"><span><i style="background:var(--a)"></i>IBEX 35</span>
<span><i style="background:var(--b)"></i>S&amp;P 500 en euros</span></div>{barras(mercados)}
<figcaption>Rentabilidad de cada año. El S&amp;P 500 en euros incluye el efecto del tipo de cambio, sin cobertura.</figcaption></figure>
<div class="tabla"><table><thead><tr><th class="t">Año</th><th>IBEX 35</th><th>S&amp;P 500 en euros</th><th>S&amp;P 500 en dólares</th></tr></thead>
<tbody>{cuerpo}</tbody></table></div></section>"""
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>¿Y si cada enero compras la mejor acción del año anterior?</title><style>{ESTILO}</style></head>
<body><main><h1>¿Y si cada enero compras la mejor acción del año anterior?</h1>
<p>La regla, aplicada al S&amp;P 500 y al IBEX 35 con las empresas que formaban cada índice en cada momento.
Datos hasta el {fecha(resultado["hasta"])}.</p>
{seccion_indice(resultado["indices"]["sp500"])}{seccion_indice(resultado["indices"]["ibex35"])}{comparacion}
<section><h2>Cómo leerlo</h2><ul>
<li>Se compra al cierre del último día de cada año la acción que más subió en él, dividendos incluidos, y se vende al
cierre del año siguiente. Solo cuentan las empresas que estaban en el índice ese 31 de diciembre.</li>
<li>Faltan empresas. Yahoo Finance no conserva las que dejaron de cotizar por quiebra o compra. La columna «Con datos» indica
cuántas pudieron compararse cada año. Si la ganadora real falta, la tabla muestra a la siguiente, y el resultado puede estar
sesgado en cualquier sentido.</li>
<li>Una sola acción al año son muy pocas observaciones. Unos pocos aciertos explican casi todo el resultado y no
permiten afirmar que la regla vaya a funcionar en el futuro.</li>
<li>* Año sin terminar. † Dejó de cotizar durante el año: se usa su último precio y el dinero queda parado hasta diciembre.
‡ El nombre en Yahoo no coincide con el de la empresa del índice: hay que comprobar que el símbolo no se ha reutilizado.</li>
</ul></section>
<section><h2>Fuentes</h2><ul><li>Precios ajustados: Yahoo Finance. Fuente no oficial, solo para uso personal.</li>
<li>Composición histórica del S&amp;P 500: <a href="https://github.com/fja05680/sp500">fja05680/sp500</a> (licencia MIT).</li>
<li>Composición histórica del IBEX 35: elaboración propia con el
<a href="https://www.bolsasymercados.es/dam/descargas/indices/composicion-ibex-35-es-en.pdf">documento de altas y bajas de BME</a>.</li>
</ul><p class="tenue">Análisis histórico con fines de aprendizaje. No es una recomendación de inversión.</p></section>
</main></body></html>"""
