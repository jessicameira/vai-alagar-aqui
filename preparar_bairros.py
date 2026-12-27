"""Converte a divisa oficial de bairros do IPPUC (shapefile em SIRGAS 2000 / UTM 22S) para o mapa do site.

Entrada: data/DIVISA_DE_BAIRROS_SIRGAS.zip (https://ippuc.org.br/geodownloads/geo.htm)
Saída:   data/bairros_curitiba.geojson, com contornos simplificados em latitude/longitude e o centro de cada bairro.
"""
import io
import json
import zipfile
from pathlib import Path

import shapefile
from pyproj import Transformer

from atualizar_banco import normalizar

PASTA_DADOS = Path(__file__).parent / "data"
ENTRADA = PASTA_DADOS / "DIVISA_DE_BAIRROS_SIRGAS.zip"
SAIDA = PASTA_DADOS / "bairros_curitiba.geojson"
TOLERANCIA_M = 12  # simplificação do contorno (metros); o mapa do site não precisa de mais detalhe
PARA_LATLON = Transformer.from_crs("EPSG:31982", "EPSG:4326", always_xy=True)
NOMES_156 = {"CIDADE INDUSTRIAL DE CURITIBA": "CIDADE INDUSTRIAL"}  # nome IPPUC -> nome usado no 156


def nome_bonito(nome: str) -> str:
    """'JARDIM DAS AMÉRICAS' -> 'Jardim das Américas'."""
    minusculas = {"da", "das", "de", "do", "dos", "e"}
    palavras = nome.title().split()
    return " ".join(p.lower() if i and p.lower() in minusculas else p for i, p in enumerate(palavras))


def simplificar(pontos: list, tol: float) -> list:
    """Douglas-Peucker: remove pontos que se afastam menos de `tol` metros da linha."""
    if len(pontos) < 3:
        return pontos
    (x1, y1), (x2, y2) = pontos[0], pontos[-1]
    dx, dy = x2 - x1, y2 - y1
    comp = (dx * dx + dy * dy) ** 0.5 or 1e-9
    dist = [abs(dy * x - dx * y + x2 * y1 - y2 * x1) / comp for x, y in pontos[1:-1]]
    i = max(range(len(dist)), key=dist.__getitem__)
    if dist[i] <= tol:
        return [pontos[0], pontos[-1]]
    return simplificar(pontos[: i + 2], tol)[:-1] + simplificar(pontos[i + 1:], tol)


def simplificar_anel(anel: list, tol: float) -> list:
    """Anel fechado: divide no ponto mais distante do início e simplifica as duas metades."""
    x0, y0 = anel[0]
    k = max(range(len(anel)), key=lambda i: (anel[i][0] - x0) ** 2 + (anel[i][1] - y0) ** 2)
    return simplificar(anel[: k + 1], tol)[:-1] + simplificar(anel[k:], tol)


def area_e_centroide(anel: list) -> tuple[float, float, float]:
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(anel, anel[1:]):
        f = x1 * y2 - x2 * y1
        a += f
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    a /= 2
    return a, cx / (6 * a), cy / (6 * a)


def main() -> None:
    with zipfile.ZipFile(ENTRADA) as z:
        arq = {ext: io.BytesIO(z.read(f"DIVISA_DE_BAIRROS.{ext}")) for ext in ("shp", "shx", "dbf")}
    leitor = shapefile.Reader(**arq, encoding="cp1252")

    features = []
    for forma, registro in zip(leitor.shapes(), leitor.records()):
        partes = list(forma.parts) + [len(forma.points)]
        aneis = [forma.points[i:j] for i, j in zip(partes, partes[1:])]
        # centro = centroide do maior anel (em metros, antes de reprojetar)
        _, cx, cy = max((area_e_centroide(a) for a in aneis), key=lambda t: abs(t[0]))
        lon_c, lat_c = PARA_LATLON.transform(cx, cy)

        coords = []
        for anel in aneis:
            simples = simplificar_anel(anel, TOLERANCIA_M)
            if len(simples) >= 4:
                coords.append([[round(c, 5) for c in PARA_LATLON.transform(x, y)] for x, y in simples])
        nome = registro["NOME"].strip()
        features.append({
            "type": "Feature",
            "properties": {"bairro": NOMES_156.get(normalizar(nome), normalizar(nome)), "nome": nome_bonito(nome),
                           "centro": [round(lat_c, 5), round(lon_c, 5)]},
            # shapefile: anel externo em sentido horário, buracos em anti-horário (o Leaflet aceita assim)
            "geometry": {"type": "Polygon", "coordinates": coords},
        })

    SAIDA.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
                     encoding="utf-8")
    print(f"{len(features)} bairros -> {SAIDA} ({SAIDA.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
