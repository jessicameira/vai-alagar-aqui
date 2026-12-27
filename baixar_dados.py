"""Baixa os dados brutos das fontes públicas para a pasta data/.

- Central 156 (Prefeitura de Curitiba), pelo espelho de dados abertos da UFPR (C3SL):
  um arquivo por ano, com as solicitações do ano até a data mais recente publicada.
- INMET, dados históricos anuais (estação automática A807 - Curitiba).
- IPPUC, divisa oficial de bairros.

Só baixa de novo o que mudou desde a última vez (o nome do arquivo de origem fica guardado
em data/fontes.json), então pode rodar todo dia. Usado pela atualização automática no GitHub.
"""
import json
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

from analise_incidentes import ANOS, PASTA_DADOS

URL_156 = "https://dadosabertos.c3sl.ufpr.br/curitiba/156/"
URL_INMET = "https://portal.inmet.gov.br/uploads/dadoshistoricos/{ano}.zip"
URL_BAIRROS = "https://ippuc.org.br/geodownloads/SHAPES_SIRGAS/DIVISA_DE_BAIRROS_SIRGAS.zip"
ESTACAO_INMET = "A807"
ARQUIVO_FONTES = PASTA_DADOS / "fontes.json"
CABECALHOS = {"User-Agent": "Mozilla/5.0 (compatible; vai-alagar-aqui/1.0; "
                            "+https://github.com/jessicameira/vai-alagar-aqui)"}


def abrir(url: str, metodo: str = "GET"):
    return urllib.request.urlopen(urllib.request.Request(url, headers=CABECALHOS, method=metodo), timeout=300)


def baixar(url: str, destino: Path) -> None:
    """Baixa para um arquivo temporário e só troca o antigo se o download terminar."""
    temporario = destino.with_name(destino.name + ".parcial")
    print(f"  baixando {url}")
    with abrir(url) as resp, open(temporario, "wb") as saida:
        shutil.copyfileobj(resp, saida, length=1 << 20)
    temporario.replace(destino)


def versao_remota(url: str) -> str:
    """Identifica a versão de um arquivo remoto pelo tamanho e data de modificação."""
    with abrir(url, "HEAD") as resp:
        return f"{resp.headers.get('Content-Length')}|{resp.headers.get('Last-Modified')}"


def atualizar_156(fontes: dict) -> None:
    with abrir(URL_156) as resp:
        indice = resp.read().decode("utf-8", "replace")
    for ano in ANOS:
        # arquivos diários do ano (cada um acumula o ano até aquela data); antes de 2024 havia um por ano
        diarios = sorted(set(re.findall(rf'href="({ano}-\d\d-\d\d_156_-_Base_de_Dados\.csv)"', indice)))
        anual = f"156_-_Base_de_Dados_{ano}.csv"
        origem = diarios[-1] if diarios else (anual if f'href="{anual}"' in indice else None)
        destino = PASTA_DADOS / f"156-{ano}.csv"
        if origem is None:
            print(f"156 {ano}: nenhum arquivo publicado ainda")
            continue
        if fontes.get(destino.name) == origem and destino.exists():
            print(f"156 {ano}: já atualizado ({origem})")
            continue
        print(f"156 {ano}: {origem}")
        baixar(URL_156 + origem, destino)
        fontes[destino.name] = origem


def atualizar_inmet(fontes: dict) -> None:
    for ano in ANOS:
        destino = PASTA_DADOS / f"INMET_CURITIBA_{ano}.CSV"
        url = URL_INMET.format(ano=ano)
        # ano fechado e completo não muda mais: não precisa nem consultar
        if destino.exists() and fontes.get(destino.name, "").endswith(f"31-12-{ano}.CSV"):
            print(f"INMET {ano}: ano completo já baixado")
            continue
        try:
            versao = versao_remota(url)
        except Exception as erro:  # ano novo ainda sem arquivo, ou servidor fora do ar
            print(f"INMET {ano}: indisponível ({erro})")
            continue
        if destino.exists() and fontes.get(destino.name + ":versao") == versao:
            print(f"INMET {ano}: já atualizado ({fontes.get(destino.name)})")
            continue
        arquivo_zip = PASTA_DADOS / f"inmet-{ano}.zip"
        baixar(url, arquivo_zip)
        with zipfile.ZipFile(arquivo_zip) as z:
            nomes = [n for n in z.namelist() if f"_{ESTACAO_INMET}_" in n.upper()]
            if not nomes:
                raise SystemExit(f"Estação {ESTACAO_INMET} não encontrada em {url}")
            destino.write_bytes(z.read(nomes[0]))
        arquivo_zip.unlink()
        print(f"INMET {ano}: {Path(nomes[0]).name}")
        fontes[destino.name] = Path(nomes[0]).name
        fontes[destino.name + ":versao"] = versao


def atualizar_bairros() -> None:
    destino = PASTA_DADOS / "DIVISA_DE_BAIRROS_SIRGAS.zip"
    if destino.exists():
        print("Bairros IPPUC: já baixado")
        return
    baixar(URL_BAIRROS, destino)


def main() -> None:
    PASTA_DADOS.mkdir(exist_ok=True)
    fontes = json.loads(ARQUIVO_FONTES.read_text(encoding="utf-8")) if ARQUIVO_FONTES.exists() else {}
    try:
        atualizar_bairros()
        atualizar_156(fontes)
        atualizar_inmet(fontes)
    finally:
        ARQUIVO_FONTES.write_text(json.dumps(fontes, indent=2, ensure_ascii=False), encoding="utf-8")
    faltando = [f"156-{a}.csv" for a in ANOS if not (PASTA_DADOS / f"156-{a}.csv").exists()]
    if len(faltando) == len(ANOS):
        sys.exit("Nenhum arquivo do 156 disponível.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # acentos e "≥" no console do Windows
    main()
