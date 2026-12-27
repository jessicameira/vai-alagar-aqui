"""Relaciona as solicitações de Drenagem do 156 (Curitiba) com a chuva medida pelo INMET.

Saídas (pasta `saida/`):
- comparacao_bairros.csv: média de solicitações por dia em dias secos x chuvosos, por bairro
- incidentes_dias_chuvosos.csv: solicitações por bairro em cada dia chuvoso
- chuva_diaria.csv: chuva diária (horário de Brasília) e classificação de cada dia
"""
import sys
from datetime import date
from pathlib import Path

import pandas as pd

PASTA_DADOS = Path(__file__).parent / "data"
PASTA_SAIDA = Path(__file__).parent / "saida"
ANO_INICIAL = 2024
ANOS = tuple(range(ANO_INICIAL, date.today().year + 1))  # do ano inicial até o ano atual

ASSUNTO = "Drenagem"
FUSO = "America/Sao_Paulo"
COL_CHUVA = "PRECIPITAÇÃO TOTAL, HORÁRIO (mm)"

JANELA_DIAS = 2               # chuva do próprio dia + dia anterior (reclamações chegam com atraso)
LIMIAR_CHUVOSO_MM = 10        # janela com >= 10 mm  -> dia chuvoso
LIMIAR_SECO_MM = 1            # janela com <  1 mm   -> dia seco
MIN_HORAS_VALIDAS = 20        # dias com menos horas medidas ficam sem valor de chuva
MIN_SOLICITACOES_BAIRRO = 30  # bairros com menos solicitações não entram no ranking


# ---------------------------------------------------------------- leitura

def anos_com_arquivo(padrao: str) -> list[int]:
    """Anos de ANOS que já têm arquivo baixado (ex.: o INMET do ano novo demora a sair)."""
    anos = [a for a in ANOS if (PASTA_DADOS / padrao.format(ano=a)).exists()]
    if not anos:
        raise SystemExit(f"Nenhum arquivo {padrao} em {PASTA_DADOS}. Rode antes: python baixar_dados.py")
    return anos


def carregar_solicitacoes(ano: int) -> pd.DataFrame:
    """Solicitações do assunto escolhido, com data de criação, bairro, subtipo e rua."""
    df = pd.read_csv(
        PASTA_DADOS / f"156-{ano}.csv",
        sep=";",
        encoding="utf-8-sig",
        usecols=["DataCriacao", "Assunto", "Subdivisao", "Logradouro", "Bairro"],
    )
    df = df[df["Assunto"] == ASSUNTO].dropna(subset=["Bairro"])
    df["data"] = pd.to_datetime(df["DataCriacao"], dayfirst=True, errors="coerce")
    return df.dropna(subset=["data"])[["data", "Bairro", "Subdivisao", "Logradouro"]]


def carregar_chuva_horaria(ano: int) -> pd.DataFrame:
    """Chuva hora a hora do INMET, convertida de UTC para o horário local."""
    df = pd.read_csv(
        PASTA_DADOS / f"INMET_CURITIBA_{ano}.CSV",
        sep=";",
        skiprows=8,          # metadados da estação
        encoding="latin-1",
        decimal=",",
        usecols=["Data", "Hora UTC", COL_CHUVA],
    )
    instante_utc = pd.to_datetime(
        df["Data"] + " " + df["Hora UTC"].str.removesuffix(" UTC"),
        format="%Y/%m/%d %H%M",
        utc=True,
    )
    return pd.DataFrame({
        "instante_local": instante_utc.dt.tz_convert(FUSO).dt.tz_localize(None),
        "chuva_mm": df[COL_CHUVA],
    })


# ---------------------------------------------------------------- processamento

def chuva_diaria(horaria: pd.DataFrame) -> pd.DataFrame:
    """Soma a chuva por dia local, descarta dias com medição incompleta e classifica o dia."""
    horaria = horaria.assign(data=horaria["instante_local"].dt.normalize())
    diaria = horaria.groupby("data")["chuva_mm"].agg(chuva_dia_mm="sum", horas_validas="count")

    # sem isso, horas sem medição seriam somadas como 0 e o dia pareceria seco
    diaria.loc[diaria["horas_validas"] < MIN_HORAS_VALIDAS, "chuva_dia_mm"] = float("nan")

    diaria = diaria.asfreq("D")  # garante dias consecutivos para a janela móvel
    diaria["chuva_janela_mm"] = diaria["chuva_dia_mm"].rolling(JANELA_DIAS).sum()
    diaria["tipo_dia"] = pd.cut(
        diaria["chuva_janela_mm"],
        bins=[-float("inf"), LIMIAR_SECO_MM, LIMIAR_CHUVOSO_MM, float("inf")],
        labels=["seco", "moderado", "chuvoso"],
        right=False,
    )
    return diaria


def matriz_dia_bairro(solicitacoes: pd.DataFrame, dias: pd.DatetimeIndex) -> pd.DataFrame:
    """Linhas = dias, colunas = bairros, valores = nº de solicitações (0 quando não houve)."""
    contagem = solicitacoes.groupby(["data", "Bairro"]).size().unstack(fill_value=0)
    return contagem.reindex(dias, fill_value=0)


def comparar_bairros(matriz: pd.DataFrame, tipo_dia: pd.Series) -> pd.DataFrame:
    """Média diária de solicitações em dias secos x chuvosos, por bairro."""
    medias = matriz.groupby(tipo_dia, observed=True).mean().T
    comp = pd.DataFrame({
        "total_solicitacoes": matriz.sum(),
        "media_dia_seco": medias["seco"],
        "media_dia_chuvoso": medias["chuvoso"],
    })
    comp["aumento_por_dia_chuvoso"] = comp["media_dia_chuvoso"] - comp["media_dia_seco"]
    comp["razao_chuvoso_seco"] = comp["media_dia_chuvoso"] / comp["media_dia_seco"]
    comp = comp[comp["total_solicitacoes"] >= MIN_SOLICITACOES_BAIRRO]
    return comp.sort_values("razao_chuvoso_seco", ascending=False).round(3)


def incidentes_em_dias_chuvosos(matriz: pd.DataFrame, diaria: pd.DataFrame) -> pd.DataFrame:
    """Formato longo: um registro por (dia chuvoso, bairro) com pelo menos uma solicitação."""
    dias = diaria.index[diaria["tipo_dia"] == "chuvoso"].intersection(matriz.index)
    longo = matriz.loc[dias].stack().rename("qtd_incidentes").reset_index()
    longo = longo[longo["qtd_incidentes"] > 0]
    longo = longo.merge(diaria[["chuva_dia_mm", "chuva_janela_mm"]], left_on="data", right_index=True)
    return longo.sort_values(["data", "qtd_incidentes"], ascending=[True, False])[
        ["data", "chuva_dia_mm", "chuva_janela_mm", "Bairro", "qtd_incidentes"]
    ]


# ---------------------------------------------------------------- execução

def executar_analise() -> dict[str, pd.DataFrame | pd.Series]:
    """Roda a análise completa e devolve as tabelas (usado pelo script e pelo notebook)."""
    solicitacoes = pd.concat([carregar_solicitacoes(a) for a in anos_com_arquivo("156-{ano}.csv")], ignore_index=True)
    # os anos são unidos antes do cálculo para a janela e o fuso não quebrarem na virada do ano
    diaria = chuva_diaria(pd.concat([carregar_chuva_horaria(a) for a in anos_com_arquivo("INMET_CURITIBA_{ano}.CSV")], ignore_index=True))

    # só dias cobertos pelas duas fontes e com chuva conhecida
    periodo = diaria.loc[solicitacoes["data"].min():solicitacoes["data"].max()]
    periodo = periodo.dropna(subset=["tipo_dia"])
    matriz = matriz_dia_bairro(solicitacoes, periodo.index)
    total_dia = matriz.sum(axis=1)

    return {
        "solicitacoes": solicitacoes,
        "diaria": diaria,
        "periodo": periodo,
        "matriz": matriz,
        "comparacao": comparar_bairros(matriz, periodo["tipo_dia"]),
        "chuvosos": incidentes_em_dias_chuvosos(matriz, periodo),
        "por_tipo_dia": total_dia.groupby(periodo["tipo_dia"], observed=True).agg(dias="size", media="mean"),
        # Spearman = Pearson sobre as posições (evita depender do scipy)
        "correlacao": total_dia.rank().corr(periodo["chuva_janela_mm"].rank()),
    }


def salvar_tabelas(r: dict) -> None:
    PASTA_SAIDA.mkdir(exist_ok=True)
    opcoes = {"sep": ";", "decimal": ",", "encoding": "utf-8-sig"}
    r["comparacao"].to_csv(PASTA_SAIDA / "comparacao_bairros.csv", **opcoes)
    r["chuvosos"].to_csv(PASTA_SAIDA / "incidentes_dias_chuvosos.csv", index=False, **opcoes)
    r["diaria"].to_csv(PASTA_SAIDA / "chuva_diaria.csv", **opcoes)


def imprimir_resumo(r: dict) -> None:
    periodo, matriz = r["periodo"], r["matriz"]
    print(f"Período analisado: {periodo.index.min():%d/%m/%Y} a {periodo.index.max():%d/%m/%Y}")
    print(f"Solicitações de {ASSUNTO}: {int(matriz.values.sum()):,}".replace(",", "."))
    print(f"Dias sem dado de chuva (descartados): {int(r['diaria']['tipo_dia'].isna().sum())}")
    print("\nDias por tipo e média de solicitações por dia (cidade toda):")
    print(r["por_tipo_dia"].round(1))
    print(f"\nCorrelação de Spearman (chuva da janela x solicitações do dia): {r['correlacao']:.2f}")
    print(f"\nBairros mais sensíveis à chuva (mín. {MIN_SOLICITACOES_BAIRRO} solicitações):")
    print(r["comparacao"].head(15).to_string())


def main() -> None:
    import matplotlib

    matplotlib.use("Agg")  # só salva os PNGs, sem abrir janela
    from graficos import salvar_graficos

    resultado = executar_analise()
    salvar_tabelas(resultado)
    imprimir_resumo(resultado)
    salvar_graficos(resultado, PASTA_SAIDA)
    print(f"\nTabelas e gráficos gerados em: {PASTA_SAIDA}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # acentos e "≥" no console do Windows
    main()
