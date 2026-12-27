"""Calcula o risco de alagamento por bairro e grava no PostgreSQL (DATABASE_URL).

"Alagamento" aqui = solicitação de Drenagem no 156 dos subtipos que mais aumentam com chuva:
Alagamentos, Limpeza de tubulação e Limpeza/desobstrução de caixa de captação (bueiro).

Probabilidade = chance de o bairro ter ao menos uma dessas solicitações no dia, dado quanto choveu
no dia + dia anterior. Estimada com os dias desde 2024 e suavizada para bairros/faixas com poucos dias.

Grava (esquema.sql): bairros, chance_por_faixa, ocorrencias_alagamento, registros_meteorologicos
(chuva medida do INMET e chuva prevista do Open-Meteo por bairro), alertas_gerados e metadados.
O site lê esses dados pela API (pasta api/).

Uso: DATABASE_URL=postgresql://... python atualizar_banco.py
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

import analise_incidentes as ai

ARQUIVO_BAIRROS = Path(__file__).parent / "data" / "bairros_curitiba.geojson"
ARQUIVO_ESQUEMA = Path(__file__).parent / "esquema.sql"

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

# nível de risco = quantos pontos percentuais a chuva soma à chance de um dia seco (mesma regra do site)
NIVEIS = [(10, "baixo"), (20, "moderado"), (35, "alto"), (float("inf"), "muito alto")]
DIAS_PREVISAO = 7

TIPOS_LOGRADOURO = {
    "RUA", "R", "AVENIDA", "AV", "AVE", "TRAVESSA", "TV", "TRAV", "ALAMEDA", "AL", "ESTRADA", "EST",
    "RODOVIA", "ROD", "PRACA", "PC", "LARGO", "LGO", "VIA", "BECO", "VILA", "LINHA", "MARGINAL",
}


# ---------------------------------------------------------------- cálculo

def normalizar(texto: str) -> str:
    """Maiúsculas, sem acentos e sem pontuação (mesma regra usada no app.js)."""
    texto = unicodedata.normalize("NFD", str(texto)).encode("ascii", "ignore").decode()
    texto = re.sub(r"[^A-Z0-9 ]", " ", texto.upper())
    return re.sub(r"\s+", " ", texto).strip()


def normalizar_rua(nome) -> str:
    """'Rua Profª Maria do Belém França' -> 'PROF MARIA DO BELEM FRANCA' (sem o tipo de logradouro)."""
    if pd.isna(nome):
        return ""
    palavras = normalizar(nome).split()
    while len(palavras) > 1 and palavras[0] in TIPOS_LOGRADOURO:
        palavras = palavras[1:]
    return " ".join(palavras)


def faixa_de(chuva_mm: float) -> int:
    return max(i for i, limite in enumerate(FAIXAS_MM) if chuva_mm >= limite) if chuva_mm >= 0 else 0


def nivel_de(prob_faixa: float, prob_seco: float) -> str:
    aumento = (prob_faixa - prob_seco) * 100
    return next(nome for ate, nome in NIVEIS if aumento <= ate)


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


def limiar_critico(prob_bairro) -> float | None:
    """Menor chuva (início da faixa) em que o bairro passa a ter risco alto."""
    for faixa, p in enumerate(prob_bairro):
        if nivel_de(p, prob_bairro[0]) in ("alto", "muito alto"):
            return float(FAIXAS_MM[faixa])
    return None


def calcular() -> dict:
    solicitacoes = pd.concat([ai.carregar_solicitacoes(a) for a in ai.anos_com_arquivo("156-{ano}.csv")],
                             ignore_index=True)
    eventos = solicitacoes[solicitacoes["Subdivisao"].isin(SUBTIPOS_ALAGAMENTO)]

    diaria = ai.chuva_diaria(pd.concat([ai.carregar_chuva_horaria(a)
                                        for a in ai.anos_com_arquivo("INMET_CURITIBA_{ano}.CSV")], ignore_index=True))
    periodo = diaria.loc[eventos["data"].min():eventos["data"].max()].dropna(subset=["chuva_janela_mm"])
    faixa_dia = pd.Series(
        pd.cut(periodo["chuva_janela_mm"], bins=FAIXAS_MM + [float("inf")], labels=False, right=False),
        index=periodo.index, name="faixa",
    )
    eventos = eventos[eventos["data"].isin(periodo.index)]
    prob, dias_faixa = probabilidades(eventos, faixa_dia)

    mapa = json.loads(ARQUIVO_BAIRROS.read_text(encoding="utf-8"))
    geo = {f["properties"]["bairro"]: f for f in mapa["features"]}
    sem_contorno = set(prob.index) - set(geo)
    if sem_contorno:
        raise SystemExit(f"Bairros sem contorno no mapa: {sem_contorno}")

    chuvosos = set(periodo.index[periodo["chuva_janela_mm"] >= ai.LIMIAR_CHUVOSO_MM])
    return {
        "prob": prob, "dias_faixa": dias_faixa, "eventos": eventos, "geo": geo,
        "chuvosos": chuvosos, "diaria": diaria, "periodo": periodo,
    }


def previsao(pontos: list[tuple[float, float]]) -> list[list[dict]]:
    """Previsão diária do Open-Meteo para vários pontos; por ponto, os dias a partir de hoje
    com a chuva do dia e a da janela (dia + dia anterior)."""
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": ",".join(f"{p[0]:.4f}" for p in pontos),
        "longitude": ",".join(f"{p[1]:.4f}" for p in pontos),
        "daily": "precipitation_sum", "timezone": "America/Sao_Paulo",
        "past_days": 1, "forecast_days": DIAS_PREVISAO,
    })
    for tentativa in range(1, 5):  # o serviço às vezes demora a responder: tenta de novo com espera
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                corpo = json.load(resp)
            break
        except OSError:
            if tentativa == 4:
                raise
            time.sleep(15 * tentativa)
    saida = []
    for local in (corpo if isinstance(corpo, list) else [corpo]):
        d = local["daily"]
        chuva = [x or 0.0 for x in d["precipitation_sum"]]
        saida.append([{"data": d["time"][i], "chuva_dia": chuva[i], "chuva_janela": chuva[i] + chuva[i - 1]}
                      for i in range(1, len(d["time"]))])
    return saida


# ---------------------------------------------------------------- gravação

def gravar(con: psycopg.Connection, r: dict) -> None:
    prob, geo, eventos = r["prob"], r["geo"], r["eventos"]
    ocorrencias = eventos["Bairro"].value_counts()
    alagamentos = eventos.loc[eventos["Subdivisao"] == "Alagamentos", "Bairro"].value_counts()

    with con.cursor() as cur:
        cur.execute(ARQUIVO_ESQUEMA.read_text(encoding="utf-8"))

        ids = {}
        for chave in prob.index:
            props = geo[chave]["properties"]
            cur.execute(
                """INSERT INTO bairros (chave, nome, centro_lat, centro_lon, contorno, limiar_critico_mm,
                                        total_ocorrencias, total_alagamentos)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (chave) DO UPDATE SET nome = excluded.nome, centro_lat = excluded.centro_lat,
                       centro_lon = excluded.centro_lon, contorno = excluded.contorno,
                       limiar_critico_mm = excluded.limiar_critico_mm,
                       total_ocorrencias = excluded.total_ocorrencias, total_alagamentos = excluded.total_alagamentos
                   RETURNING id""",
                (chave, props["nome"], props["centro"][0], props["centro"][1], Jsonb(geo[chave]["geometry"]),
                 limiar_critico(list(prob.loc[chave])), int(ocorrencias.get(chave, 0)),
                 int(alagamentos.get(chave, 0))),
            )
            ids[chave] = cur.fetchone()[0]

        cur.execute("DELETE FROM chance_por_faixa")
        cur.executemany(
            "INSERT INTO chance_por_faixa VALUES (%s, %s, %s, %s, %s)",
            [(ids[b], f, FAIXAS_MM[f], FAIXAS_MM[f + 1] if f + 1 < len(FAIXAS_MM) else None,
              round(float(prob.loc[b, f]), 4))
             for b in prob.index for f in range(len(FAIXAS_MM))],
        )

        # ocorrências: a base inteira é refeita a cada execução (o 156 corrige registros antigos)
        cur.execute("DELETE FROM ocorrencias_alagamento")
        with cur.copy("COPY ocorrencias_alagamento (bairro_id, data_hora, subtipo, rua, validado_chuva) "
                      "FROM STDIN") as copia:
            for linha in eventos.itertuples(index=False):
                copia.write_row((ids[linha.Bairro], linha.data.date(), linha.Subdivisao,
                                 normalizar_rua(linha.Logradouro), linha.data in r["chuvosos"]))

        medida = r["diaria"]["chuva_dia_mm"].dropna()
        cur.executemany(
            """INSERT INTO registros_meteorologicos (bairro_id, data, precipitacao_mm, fonte)
               VALUES (NULL, %s, %s, 'INMET A807')
               ON CONFLICT (coalesce(bairro_id, 0), data, fonte) DO UPDATE SET precipitacao_mm = excluded.precipitacao_mm""",
            [(d.date(), round(float(v), 1)) for d, v in medida.items()],
        )

        metadados = {
            "gerado_em": date.today().isoformat(),
            "periodo": [r["periodo"].index.min().date().isoformat(), r["periodo"].index.max().date().isoformat()],
            "faixas_mm": FAIXAS_MM,
            "nomes_faixas": NOMES_FAIXAS,
            "dias_por_faixa": [int(n) for n in r["dias_faixa"]],
            "subtipos": SUBTIPOS_ALAGAMENTO,
            "tipos_logradouro": sorted(TIPOS_LOGRADOURO),
        }
        for chave, valor in metadados.items():
            cur.execute("INSERT INTO metadados VALUES (%s, %s) ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor",
                        (chave, Jsonb(valor)))


def gravar_alertas(con: psycopg.Connection) -> int:
    """Consulta a previsão de cada bairro e registra chuva prevista e alertas do dia."""
    with con.cursor() as cur:
        cur.execute("SELECT id, centro_lat, centro_lon FROM bairros ORDER BY id")
        bairros = cur.fetchall()
        cur.execute("SELECT bairro_id, array_agg(probabilidade ORDER BY faixa) FROM chance_por_faixa GROUP BY bairro_id")
        chances = {b: [float(p) for p in ps] for b, ps in cur.fetchall()}
        dias = previsao([(lat, lon) for _, lat, lon in bairros])
        hoje = date.today()
        prevista, alertas = [], []
        for (bairro_id, _, _), previstos in zip(bairros, dias):
            prob = chances[bairro_id]
            for dia in previstos:
                faixa = faixa_de(dia["chuva_janela"])
                prevista.append((bairro_id, dia["data"], round(dia["chuva_dia"], 1)))
                alertas.append((bairro_id, dia["data"], hoje, round(dia["chuva_janela"], 1), prob[faixa],
                                nivel_de(prob[faixa], prob[0])))
        cur.executemany(
            """INSERT INTO registros_meteorologicos (bairro_id, data, precipitacao_mm, fonte)
               VALUES (%s, %s, %s, 'Open-Meteo')
               ON CONFLICT (coalesce(bairro_id, 0), data, fonte) DO UPDATE SET precipitacao_mm = excluded.precipitacao_mm""",
            prevista,
        )
        cur.executemany(
            """INSERT INTO alertas_gerados (bairro_id, data_referencia, gerado_em, chuva_prevista_mm, probabilidade, nivel)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (bairro_id, data_referencia, gerado_em) DO UPDATE SET
                   chuva_prevista_mm = excluded.chuva_prevista_mm, probabilidade = excluded.probabilidade,
                   nivel = excluded.nivel""",
            alertas,
        )
    return len(alertas)


def main() -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("Defina DATABASE_URL com a conexão do PostgreSQL (ex.: postgresql://usuario:senha@host/banco).")
    r = calcular()
    with psycopg.connect(url) as con:  # uma transação: ou grava tudo, ou nada
        gravar(con, r)
        try:
            n_alertas = gravar_alertas(con)
        except OSError as erro:  # previsão fora do ar não impede gravar a análise
            print(f"Aviso: previsão indisponível, alertas não gerados ({erro})")
            n_alertas = 0
    print(f"Período: {r['periodo'].index.min():%d/%m/%Y} a {r['periodo'].index.max():%d/%m/%Y}  |  "
          f"ocorrências gravadas: {len(r['eventos']):,}  |  bairros: {len(r['prob'])}  |  alertas: {n_alertas}")
    print("Dias por faixa:", dict(zip(NOMES_FAIXAS, (int(n) for n in r["dias_faixa"]))))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # acentos e "≥" no console do Windows
    main()
