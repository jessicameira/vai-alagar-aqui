"""Gera site/dados.js: probabilidade de alagamento por bairro e faixa de chuva + histórico por rua.

"Alagamento" aqui = solicitação de Drenagem no 156 dos subtipos que mais aumentam com chuva:
Alagamentos, Limpeza de tubulação e Limpeza/desobstrução de caixa de captação (bueiro).

Probabilidade = chance de o bairro ter ao menos uma dessas solicitações no dia, dado quanto choveu
no dia + dia anterior. Estimada com os dias de 2024 a 2026 e suavizada para bairros/faixas com poucos dias.
"""
import json
import sys
import re
import unicodedata
from datetime import date
from pathlib import Path

import pandas as pd

import analise_incidentes as ai

PASTA_SITE = Path(__file__).parent / "site"
ARQUIVO_BAIRROS = Path(__file__).parent / "data" / "bairros_curitiba.geojson"

SUBTIPOS_ALAGAMENTO = [
    "Alagamentos",
    "Limpeza de tubulação",
    "Limpeza e desobstrução de caixa de captação",
]
# faixas de chuva (mm no dia + dia anterior); o último limite é aberto
FAIXAS_MM = [0, 1, 10, 25, 50]
NOMES_FAIXAS = ["Sem chuva (< 1 mm)", "Fraca (1–10 mm)", "Moderada (10–25 mm)",
                "Forte (25–50 mm)", "Muito forte (≥ 50 mm)"]
PESO_SUAVIZACAO = 20  # "dias fictícios" que puxam bairros com pouco dado para a média esperada

TIPOS_LOGRADOURO = {
    "RUA", "R", "AVENIDA", "AV", "AVE", "TRAVESSA", "TV", "TRAV", "ALAMEDA", "AL", "ESTRADA", "EST",
    "RODOVIA", "ROD", "PRACA", "PC", "LARGO", "LGO", "VIA", "BECO", "VILA", "LINHA", "MARGINAL",
}


def normalizar(texto: str) -> str:
    """Maiúsculas, sem acentos e sem pontuação (mesma regra usada no app.js)."""
    texto = unicodedata.normalize("NFD", str(texto)).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^A-Z0-9 ]", " ", texto.upper())
    return re.sub(r"\s+", " ", texto).strip()


def normalizar_rua(nome: str) -> str:
    """'Rua Profª Maria do Belém França' -> 'PROF MARIA DO BELEM FRANCA' (sem o tipo de logradouro)."""
    palavras = normalizar(nome).split()
    while len(palavras) > 1 and palavras[0] in TIPOS_LOGRADOURO:
        palavras = palavras[1:]
    return " ".join(palavras)


def probabilidades(eventos: pd.DataFrame, faixa_dia: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """P(>= 1 ocorrência no bairro no dia | faixa de chuva), suavizada e crescente com a chuva."""
    teve = (eventos.groupby(["data", "Bairro"]).size().unstack(fill_value=0) > 0)
    teve = teve.reindex(faixa_dia.index, fill_value=False)

    dias_faixa = faixa_dia.value_counts().reindex(range(len(FAIXAS_MM)), fill_value=0)
    dias_com = teve.groupby(faixa_dia).sum().reindex(range(len(FAIXAS_MM)), fill_value=0)  # faixa x bairro

    # valor esperado de cada bairro em cada faixa: taxa geral do bairro x efeito médio da faixa na cidade
    taxa_bairro = teve.mean()
    efeito_faixa = dias_com.sum(axis=1) / dias_faixa / (teve.values.sum() / teve.size)
    esperado = pd.DataFrame(
        {b: (taxa_bairro[b] * efeito_faixa).clip(upper=0.97) for b in teve.columns}
    )
    prob = dias_com.add(esperado.mul(PESO_SUAVIZACAO)).div(dias_faixa + PESO_SUAVIZACAO, axis=0)
    prob = prob.cummax()  # mais chuva nunca diminui o risco
    return prob.T, dias_faixa


def historico_ruas(eventos: pd.DataFrame, chuvosos: pd.DatetimeIndex) -> dict:
    """{'RUA|BAIRRO': [total, em dias chuvosos, só 'Alagamentos', último registro]}."""
    ev = eventos.assign(
        rua=eventos["Logradouro"].map(normalizar_rua),
        chuvoso=eventos["data"].isin(chuvosos),
        alag=eventos["Subdivisao"].eq("Alagamentos"),
    )
    ev = ev[ev["rua"] != ""]
    g = ev.groupby(["rua", "Bairro"]).agg(
        total=("data", "size"), chuvoso=("chuvoso", "sum"), alag=("alag", "sum"), ultima=("data", "max")
    )
    return {
        f"{rua}|{bairro}": [int(l.total), int(l.chuvoso), int(l.alag), l.ultima.strftime("%d/%m/%Y")]
        for (rua, bairro), l in g.iterrows()
    }


def main() -> None:
    solicitacoes = pd.concat([ai.carregar_solicitacoes(a) for a in ai.anos_com_arquivo("156-{ano}.csv")], ignore_index=True)
    eventos = solicitacoes[solicitacoes["Subdivisao"].isin(SUBTIPOS_ALAGAMENTO)]

    diaria = ai.chuva_diaria(pd.concat([ai.carregar_chuva_horaria(a) for a in ai.anos_com_arquivo("INMET_CURITIBA_{ano}.CSV")], ignore_index=True))
    periodo = diaria.loc[eventos["data"].min():eventos["data"].max()].dropna(subset=["chuva_janela_mm"])
    faixa_dia = pd.Series(
        pd.cut(periodo["chuva_janela_mm"], bins=FAIXAS_MM + [float("inf")], labels=False, right=False),
        index=periodo.index, name="faixa",
    )
    eventos = eventos[eventos["data"].isin(periodo.index)]

    prob, dias_faixa = probabilidades(eventos, faixa_dia)

    # contorno oficial dos bairros (gerado por preparar_bairros.py a partir do IPPUC)
    mapa = json.loads(ARQUIVO_BAIRROS.read_text(encoding="utf-8"))
    geo = {f["properties"]["bairro"]: f["properties"] for f in mapa["features"]}
    sem_contorno = set(prob.index) - set(geo)
    if sem_contorno:
        raise SystemExit(f"Bairros sem contorno no mapa: {sem_contorno}")
    ocorrencias = eventos["Bairro"].value_counts()
    alagamentos = eventos.loc[eventos["Subdivisao"] == "Alagamentos", "Bairro"].value_counts()
    chuvosos = periodo.index[periodo["chuva_janela_mm"] >= ai.LIMIAR_CHUVOSO_MM]

    dados = {
        "gerado_em": date.today().strftime("%d/%m/%Y"),
        "periodo": [periodo.index.min().strftime("%d/%m/%Y"), periodo.index.max().strftime("%d/%m/%Y")],
        "faixas_mm": FAIXAS_MM,
        "nomes_faixas": NOMES_FAIXAS,
        "dias_por_faixa": [int(n) for n in dias_faixa],
        "subtipos": SUBTIPOS_ALAGAMENTO,
        "bairros": {
            b: {
                "nome": geo[b]["nome"],
                "centro": geo[b]["centro"],
                "prob": [round(float(p), 4) for p in prob.loc[b]],
                "ocorrencias": int(ocorrencias.get(b, 0)),
                "alagamentos": int(alagamentos.get(b, 0)),
            }
            for b in prob.index
        },
        "ruas": historico_ruas(eventos, chuvosos),
        "tipos_logradouro": sorted(TIPOS_LOGRADOURO),
    }

    PASTA_SITE.mkdir(exist_ok=True)
    js = "window.DADOS = " + json.dumps(dados, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (PASTA_SITE / "dados.js").write_text(js, encoding="utf-8")
    contornos = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"bairro": f["properties"]["bairro"]}, "geometry": f["geometry"]}
        for f in mapa["features"]
    ]}
    (PASTA_SITE / "bairros.js").write_text(
        "window.BAIRROS_GEO = " + json.dumps(contornos, separators=(",", ":")) + ";\n", encoding="utf-8")

    print(f"Período: {dados['periodo'][0]} a {dados['periodo'][1]}  |  ocorrências usadas: {len(eventos):,}")
    print("Dias por faixa:", dict(zip(NOMES_FAIXAS, dados["dias_por_faixa"])))
    print(f"Bairros: {len(dados['bairros'])}  |  ruas: {len(dados['ruas']):,}  |  "
          f"dados.js: {len(js.encode()) / 1024:.0f} KB")
    print("\nProbabilidade (%) por faixa — amostra:")
    print((prob * 100).round(0).sort_values(4, ascending=False).iloc[[0, 1, 2, 30, 31, -2, -1]]
          .set_axis(["<1", "1-10", "10-25", "25-50", "50+"], axis=1).to_string())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # acentos e "≥" no console do Windows
    main()
