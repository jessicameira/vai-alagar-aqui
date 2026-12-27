"""Gráficos da análise de Drenagem x chuva. Cada função devolve uma Figure do matplotlib."""
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

# cores: chuva/dia chuvoso = azul, dia seco = laranja, moderado e solicitações = cinza
AZUL = "#257de0"
LARANJA = "#f47230"
CINZA = "#8c8c8c"
TEXTO = "#191919"
TEXTO_2 = "#666666"
GRADE = "#e6e6e6"
CORES_TIPO = {"seco": LARANJA, "moderado": CINZA, "chuvoso": AZUL}
NOMES_TIPO = {"seco": "Seco\n(< 1 mm)", "moderado": "Moderado\n(1 a 10 mm)", "chuvoso": "Chuvoso\n(≥ 10 mm)"}

plt.rcParams.update({
    "figure.dpi": 110,
    "savefig.dpi": 200,
    "font.size": 10,
    "text.color": TEXTO,
    "axes.labelcolor": TEXTO_2,
    "axes.edgecolor": GRADE,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "grid.color": GRADE,
    "grid.linewidth": 0.8,
    "axes.axisbelow": True,
    "xtick.color": TEXTO_2,
    "ytick.color": TEXTO_2,
    "xtick.major.size": 0,
    "ytick.major.size": 0,
    "legend.frameon": False,
})


def _br(valor: float, casas: int = 1) -> str:
    """Formata número no padrão brasileiro (vírgula decimal, ponto de milhar)."""
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _nome_bairro(nome: str) -> str:
    """'JARDIM DAS AMERICAS' -> 'Jardim das Americas'."""
    minusculas = {"da", "das", "de", "do", "dos", "e"}
    palavras = nome.title().split()
    return " ".join(p.lower() if i and p.lower() in minusculas else p for i, p in enumerate(palavras))


def _titulo(fig, titulo: str, subtitulo: str) -> None:
    fig.text(0.02, 0.97, titulo, fontsize=13, fontweight="bold", va="top")
    fig.text(0.02, 0.91, subtitulo, fontsize=9.5, color=TEXTO_2, va="top")


def _fonte(fig, texto: str = "Fonte: Central 156 (Prefeitura de Curitiba) e INMET, estação A807.") -> None:
    fig.text(0.02, 0.015, texto, fontsize=8, color=TEXTO_2)


def grafico_media_por_tipo_dia(r: dict):
    """Barras: média de solicitações de Drenagem por dia, por tipo de dia."""
    dados = r["por_tipo_dia"]
    tipos = [t for t in ("seco", "moderado", "chuvoso") if t in dados.index]

    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    fig.subplots_adjust(top=0.80, bottom=0.17, left=0.09, right=0.97)
    barras = ax.bar(
        [NOMES_TIPO[t] for t in tipos],
        dados.loc[tipos, "media"],
        width=0.5,
        color=[CORES_TIPO[t] for t in tipos],
    )
    for barra, t in zip(barras, tipos):
        ax.annotate(
            f"{_br(dados.loc[t, 'media'])}",
            (barra.get_x() + barra.get_width() / 2, barra.get_height()),
            xytext=(0, 4), textcoords="offset points", ha="center", fontsize=11, fontweight="bold",
        )
        ax.annotate(
            f"{int(dados.loc[t, 'dias'])} dias",
            (barra.get_x() + barra.get_width() / 2, 0),
            xytext=(0, 6), textcoords="offset points", ha="center", fontsize=8.5, color="white",
        )
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("Solicitações por dia (média)")
    ax.margins(y=0.15)

    aumento = dados.loc["chuvoso", "media"] / dados.loc["seco", "media"] - 1
    _titulo(fig, f"Dias chuvosos têm {aumento:.0%} mais reclamações de drenagem que dias secos",
            "Média diária de solicitações de Drenagem no 156 de Curitiba, por chuva do dia + dia anterior")
    _fonte(fig)
    return fig


def grafico_bairros(r: dict, n: int = 15):
    """Halteres: média por dia seco x chuvoso nos bairros com maior aumento absoluto."""
    comp = r["comparacao"].sort_values("aumento_por_dia_chuvoso", ascending=False).head(n)
    comp = comp.iloc[::-1]  # maior aumento no topo
    y = range(len(comp))

    fig, ax = plt.subplots(figsize=(8, 6.5))
    fig.subplots_adjust(top=0.84, bottom=0.10, left=0.25, right=0.93)
    ax.hlines(y, comp["media_dia_seco"], comp["media_dia_chuvoso"], color=GRADE, linewidth=2.5, zorder=1)
    ax.scatter(comp["media_dia_seco"], y, s=55, color=LARANJA, label="Dia seco",
               edgecolor="white", linewidth=1.5, zorder=2)
    ax.scatter(comp["media_dia_chuvoso"], y, s=55, color=AZUL, label="Dia chuvoso",
               edgecolor="white", linewidth=1.5, zorder=2)
    for yi, (_, linha) in zip(y, comp.iterrows()):
        ax.annotate(f"+{_br(linha['aumento_por_dia_chuvoso'])}  (×{_br(linha['razao_chuvoso_seco'])})",
                    (linha["media_dia_chuvoso"], yi), xytext=(8, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=TEXTO_2)
    ax.set_yticks(list(y), [_nome_bairro(b) for b in comp.index], color=TEXTO)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, comp["media_dia_chuvoso"].max() * 1.3)
    ax.set_xlabel("Solicitações de Drenagem por dia (média)")
    ax.legend(loc="lower right", ncols=2, handletextpad=0.3)

    _titulo(fig, f"Os {n} bairros onde a chuva mais aumenta as reclamações",
            "Ordenados pelo aumento absoluto por dia chuvoso; entre parênteses, quantas vezes a média do dia seco")
    _fonte(fig)
    return fig


def grafico_serie_semanal(r: dict):
    """Dois painéis com o mesmo eixo de tempo: chuva semanal (mm) e solicitações semanais."""
    chuva_dia = r["diaria"]["chuva_dia_mm"]
    fim = chuva_dia.last_valid_index()  # a série acaba onde acaba a medição de chuva
    solicitacoes = r["solicitacoes"].groupby("data").size().loc[:fim]
    solicitacoes = solicitacoes.resample("W").sum()
    semanas = solicitacoes.index
    chuva = chuva_dia.loc[:fim].resample("W").sum(min_count=1).reindex(semanas)
    dias_sem_dado = chuva_dia.loc[:fim].isna().resample("W").sum().reindex(semanas, fill_value=0)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6), sharex=True, height_ratios=[1, 1.3])
    fig.subplots_adjust(top=0.85, bottom=0.10, left=0.08, right=0.98, hspace=0.25)

    # semanas com algum dia sem medição: faixa cinza nos dois painéis
    for semana in semanas[dias_sem_dado > 0]:
        for ax in (ax1, ax2):
            ax.axvspan(semana - pd.Timedelta(days=6.5), semana + pd.Timedelta(days=0.5),
                       color="#f0f0f0", linewidth=0, zorder=0)
    ax1.bar(chuva.index, chuva.values, width=5, color=AZUL)
    ax1.set_ylabel("Chuva na semana (mm)")
    ax1.grid(axis="x", visible=False)
    lacuna = dias_sem_dado.idxmax()
    ax1.annotate("faixa cinza = semana com\ndias sem medição", (lacuna, ax1.get_ylim()[1] * 0.95),
                 ha="center", va="top", fontsize=8, color=TEXTO_2)

    ax2.plot(solicitacoes.index, solicitacoes.values, color=TEXTO, linewidth=1.8)
    ax2.set_ylabel("Solicitações na semana")
    ax2.set_ylim(bottom=0)
    ax2.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m/%Y"))

    pico = solicitacoes.idxmax()
    ax2.annotate(f"Pico: {_br(solicitacoes.max(), 0)} na semana de {pico:%d/%m/%Y}",
                 (pico, solicitacoes.max()), xytext=(10, -4), textcoords="offset points",
                 fontsize=8.5, color=TEXTO_2, va="top")

    _titulo(fig, "Picos de reclamações acompanham as semanas de chuva forte",
            "Totais semanais: chuva medida pelo INMET (acima) e solicitações de Drenagem no 156 (abaixo)")
    _fonte(fig, "Fonte: Central 156 (Prefeitura de Curitiba) e INMET, estação A807. "
                "Semanas com horas sem medição podem subestimar a chuva.")
    return fig


GRAFICOS = {
    "grafico_1_media_por_tipo_dia.png": grafico_media_por_tipo_dia,
    "grafico_2_bairros.png": grafico_bairros,
    "grafico_3_serie_semanal.png": grafico_serie_semanal,
}


def salvar_graficos(r: dict, pasta: Path) -> None:
    pasta.mkdir(exist_ok=True)
    for nome, funcao in GRAFICOS.items():
        fig = funcao(r)
        fig.savefig(pasta / nome, facecolor="white")
        plt.close(fig)
