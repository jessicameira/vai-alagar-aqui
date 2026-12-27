# Vai alagar aqui? — risco de alagamento em Curitiba

Site onde a pessoa digita um endereço de Curitiba e vê a chance de alagamento hoje e nos
próximos 7 dias. Junta a previsão do tempo com o histórico de reclamações de alagamento e
bueiro entupido feitas à Central 156, cruzado com a chuva medida pelo INMET (estação A807).

## O site (`site/`)

```
venv\Scripts\activate
python baixar_dados.py                    # baixa 156, INMET e bairros para data/ (só o que mudou)
python preparar_bairros.py                # só uma vez: contorno oficial dos bairros (IPPUC)
python gerar_site.py                      # recalcula site/dados.js e site/bairros.js a partir de data/
cd site
python -m http.server 8000                # abra http://localhost:8000
```

Também dá para abrir `site/index.html` direto no navegador, ou publicar a pasta `site/`
em qualquer hospedagem estática (ex.: GitHub Pages). Precisa de internet para buscar o
endereço (Nominatim/OpenStreetMap), a previsão (Open-Meteo) e o mapa.
Link direto para uma busca: `index.html?q=Rua XV de Novembro`.
Modo simulação (testes e apresentação): `index.html?simular=40` troca a previsão por 40 mm de
chuva em todos os bairros e mostra um aviso na página.

A tela inicial mostra o mapa de Curitiba com cada bairro colorido pelo risco de hoje ou amanhã
(previsão no centro de cada bairro), os 5 bairros de maior risco e, só quando há risco alto
previsto, uma faixa de alerta. A divisa de bairros vem do IPPUC
(`data/DIVISA_DE_BAIRROS_SIRGAS.zip`, https://ippuc.org.br/geodownloads/geo.htm).

**Como a probabilidade é calculada** (`gerar_site.py`):

1. "Alagamento" = solicitações de Drenagem dos subtipos *Alagamentos*, *Limpeza de tubulação* e
   *Limpeza e desobstrução de caixa de captação*, os que mais crescem com chuva (8,3×, 2,6× e 2,2×).
2. Os dias de 2024–2026 são separados em 5 faixas pela chuva do dia + dia anterior
   (< 1, 1–10, 10–25, 25–50, ≥ 50 mm).
3. Para cada bairro e faixa: % de dias com ao menos uma dessas solicitações. Faixas com
   poucos dias são puxadas para o valor esperado do bairro (suavização com 20 dias fictícios),
   e a chance nunca diminui quando a chuva aumenta.
4. No site, o endereço vira bairro (Nominatim), a previsão da Open-Meteo define a faixa do dia
   e o **nível de risco** é o aumento em relação a um dia sem chuva no mesmo bairro
   (≤ 10 pontos = baixo, ≤ 20 = moderado, ≤ 35 = alto, acima = muito alto).

## Em produção (atualização automática)

Site: **https://jessicameira.github.io/vai-alagar-aqui/**

O site funciona sozinho, sem depender de nenhum computador pessoal. Todo dia às 09:00 (Brasília)
o GitHub Actions roda `.github/workflows/pages.yml`, que:

1. `baixar_dados.py`: baixa das fontes públicas só o que mudou
   - Central 156: espelho de dados abertos da Prefeitura de Curitiba na UFPR (https://dadosabertos.c3sl.ufpr.br/curitiba/156/), atualizado diariamente;
   - INMET: dados históricos anuais (https://portal.inmet.gov.br/dadoshistoricos), estação A807, atualizados mensalmente;
   - IPPUC: divisa oficial de bairros.
2. `preparar_bairros.py` e `gerar_site.py`: refazem o cálculo e geram `site/dados.js` e `site/bairros.js`.
3. Guarda os arquivos gerados no repositório e publica a pasta `site/` no GitHub Pages.

A previsão do tempo (Open-Meteo) e a busca de endereço (Nominatim) são consultadas pelo navegador de
quem acessa, a cada visita. Nenhuma das fontes exige chave de API.

Para forçar uma atualização: aba **Actions → Atualizar e publicar site → Run workflow**.
Se uma fonte estiver fora do ar, a execução falha e o site continua no ar com os dados anteriores.

Para rodar tudo no próprio computador: `python baixar_dados.py`, depois `preparar_bairros.py` e `gerar_site.py`.

## A análise exploratória

```
python analise_incidentes.py              # tabelas e gráficos em saida/
```

## Instalação

```
python -m venv venv
venv\Scripts\activate        (Windows)
source venv/bin/activate     (Mac/Linux)
pip install -r requirements.txt
python analise_incidentes.py
```

Os arquivos de entrada ficam em `data/` (`156-<ano>.csv` e `INMET_CURITIBA_<ano>.CSV`).

## Método

- Horários do INMET convertidos de UTC para o horário de Brasília antes de somar a chuva do dia.
- Dias com menos de 20 horas medidas ficam sem valor de chuva (não são tratados como secos).
- A chuva considerada é a do dia + a do dia anterior, porque as reclamações chegam com atraso.
- Dia **chuvoso**: ≥ 10 mm nessa janela; **seco**: < 1 mm; o restante é **moderado**.
- Para cada bairro, compara a média de solicitações por dia em dias chuvosos e secos.
  Bairros com menos de 30 solicitações no período ficam fora do ranking.

Os limiares ficam no topo de `analise_incidentes.py`.

## Saídas (`saida/`)

| Arquivo | Conteúdo |
|---|---|
| `comparacao_bairros.csv` | Média por dia seco x chuvoso, aumento absoluto e razão, por bairro |
| `incidentes_dias_chuvosos.csv` | Solicitações por bairro em cada dia chuvoso |
| `chuva_diaria.csv` | Chuva diária, horas medidas e tipo de cada dia |
| `grafico_1_media_por_tipo_dia.png` | Média de solicitações por dia seco, moderado e chuvoso |
| `grafico_2_bairros.png` | Top 15 bairros pelo aumento de solicitações em dias chuvosos |
| `grafico_3_serie_semanal.png` | Chuva e solicitações por semana ao longo do período |

## Arquivos do projeto

- `analise_incidentes.py`: leitura, cálculos e tabelas (rodar este arquivo gera tudo).
- `graficos.py`: funções que desenham os gráficos.
- `analise.ipynb`: notebook que chama as funções acima e mostra tabelas e gráficos.
- `baixar_dados.py`: baixa os dados brutos das fontes públicas para `data/`.
- `.github/workflows/pages.yml`: atualização diária e publicação automática.
- `preparar_bairros.py`: converte a divisa de bairros do IPPUC para `data/bairros_curitiba.geojson`.
- `gerar_site.py`: calcula as probabilidades e gera `site/dados.js` e `site/bairros.js`.
- `site/`: o site (`index.html`, `estilo.css`, `app.js`, `dados.js`, `bairros.js`).

## Limitações

- Uma única estação representa a chuva histórica da cidade inteira.
- A "chance de alagamento" é a chance de alguém registrar uma reclamação no 156; alagamentos
  sem reclamação não aparecem. Bairros grandes têm chance alta mesmo sem chuva — por isso o
  nível de risco usa o aumento causado pela chuva.
- A previsão do tempo pode errar; não substitui alertas da Defesa Civil.
- 2026 vai até 31/08 (INMET) e 06/09 (156).
