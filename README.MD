# Vai alagar aqui? — risco de alagamento em Curitiba

Site onde a pessoa digita um endereço de Curitiba e vê a chance de alagamento hoje e nos
próximos 7 dias. Junta a previsão do tempo com o histórico de reclamações de alagamento e
bueiro entupido feitas à Central 156, cruzado com a chuva medida pelo INMET (estação A807).

## Arquitetura

```
GitHub Actions (todo dia 9h)        PostgreSQL (Neon)             API (Vercel, api/*.js)      Navegador (site/)
baixar_dados.py                     bairros                       GET /api/dados              busca de endereço (Nominatim)
preparar_bairros.py   ──grava──▶    chance_por_faixa    ◀──lê──   GET /api/contornos  ◀────   previsão (Open-Meteo)
atualizar_banco.py                  ocorrencias_alagamento        GET /api/rua                mapa e alertas
                                    registros_meteorologicos
                                    alertas_gerados, metadados
```

- **Banco** (`esquema.sql`): segue o Diagrama de Entidade Relacionamento da proposta. Guarda só os dados
  importantes para a análise: os bairros e a chance de alagamento por faixa de chuva, as ocorrências de
  alagamento do 156 (com rua e se foi em dia de chuva), a chuva diária medida pelo INMET, a chuva prevista
  por bairro e os alertas gerados a cada dia.
- **API** (`api/`): funções da Vercel em Node.js que consultam o banco. A conexão fica na variável de
  ambiente `DATABASE_URL` da Vercel; o navegador nunca vê a senha.
- **Site** (`site/`): HTML, CSS e JavaScript. Lê os dados da API e consulta a previsão do tempo e o
  endereço direto nos serviços públicos (sem chave de API).

## Rodar no próprio computador

Precisa de Python 3.12+, Node.js 20+ e um PostgreSQL (local ou o mesmo da nuvem).

```
python -m venv venv
venv\Scripts\activate                     (Windows)   |   source venv/bin/activate   (Mac/Linux)
pip install -r requirements.txt
npm install

set DATABASE_URL=postgresql://usuario:senha@localhost:5432/alagamento     (Windows)
python baixar_dados.py                    # baixa 156, INMET e bairros para data/ (só o que mudou)
python preparar_bairros.py                # contorno oficial dos bairros (IPPUC)
python atualizar_banco.py                 # análise -> PostgreSQL (cria as tabelas se não existirem)
node servidor_local.js                    # site + API em http://localhost:3000
```

Link direto para uma busca: `/?q=Rua XV de Novembro`.
Modo simulação (testes e apresentação): `/?simular=40` troca a previsão por 40 mm de chuva em todos os
bairros e mostra um aviso na página.

**Como a probabilidade é calculada** (`atualizar_banco.py`):

1. "Alagamento" = solicitações de Drenagem dos subtipos *Alagamentos*, *Limpeza de tubulação* e
   *Limpeza e desobstrução de caixa de captação*, os que mais crescem com chuva (7,9×, 2,5× e 2,2×).
2. Os dias desde 2024 são separados em 5 faixas pela chuva do dia + dia anterior
   (< 1, 1–10, 10–25, 25–50, ≥ 50 mm).
3. Para cada bairro e faixa: % de dias com ao menos uma dessas solicitações. Faixas com
   poucos dias são puxadas para o valor esperado do bairro (suavização com 20 dias fictícios),
   e a chance nunca diminui quando a chuva aumenta.
4. O **nível de risco** é o aumento em relação a um dia sem chuva no mesmo bairro
   (≤ 10 pontos = baixo, ≤ 20 = moderado, ≤ 35 = alto, acima = muito alto). O **limiar crítico**
   do bairro é a menor faixa de chuva com risco alto.

## Em produção

Site: **https://vai-alagar-aqui.vercel.app/**

- **Banco:** PostgreSQL no Neon (plano gratuito).
- **Site e API:** Vercel (plano gratuito), publicados a cada push na branch `main`.
  Variável de ambiente na Vercel: `DATABASE_URL`.
- **Carga diária:** `.github/workflows/atualizar-banco.yml`, todo dia às 09:00 (Brasília).
  Segredo no GitHub: `DATABASE_URL` (Settings → Secrets and variables → Actions).
  1. `baixar_dados.py`: baixa das fontes públicas só o que mudou
     - Central 156: espelho de dados abertos da Prefeitura de Curitiba na UFPR (https://dadosabertos.c3sl.ufpr.br/curitiba/156/), atualizado diariamente;
     - INMET: dados históricos anuais (https://portal.inmet.gov.br/dadoshistoricos), estação A807, atualizados mensalmente;
     - IPPUC: divisa oficial de bairros (https://ippuc.org.br/geodownloads/geo.htm).
  2. `preparar_bairros.py` e `atualizar_banco.py`: refazem a análise e gravam no banco, numa única
     transação (se algo falhar, o banco fica com os dados do dia anterior).

Para forçar uma atualização: aba **Actions → Atualizar banco de dados → Run workflow**.

## A análise exploratória

```
python analise_incidentes.py              # tabelas e gráficos em saida/
```

Os arquivos de entrada ficam em `data/` (`156-<ano>.csv` e `INMET_CURITIBA_<ano>.CSV`), baixados por
`baixar_dados.py`.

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
- `preparar_bairros.py`: converte a divisa de bairros do IPPUC para `data/bairros_curitiba.geojson`.
- `atualizar_banco.py`: calcula as probabilidades e os alertas e grava no PostgreSQL.
- `esquema.sql`: tabelas do banco (segue o DER da proposta).
- `api/`: API da Vercel que lê o banco (`dados.js`, `contornos.js`, `rua.js`).
- `site/`: o site (`index.html`, `estilo.css`, `app.js`).
- `servidor_local.js`: site + API no próprio computador.
- `.github/workflows/atualizar-banco.yml`: carga diária do banco.
- `vercel.json`, `package.json`: configuração da publicação na Vercel.

## Limitações

- Uma única estação representa a chuva histórica da cidade inteira.
- A "chance de alagamento" é a chance de alguém registrar uma reclamação no 156; alagamentos
  sem reclamação não aparecem. Bairros grandes têm chance alta mesmo sem chuva — por isso o
  nível de risco usa o aumento causado pela chuva.
- A previsão do tempo pode errar; não substitui alertas da Defesa Civil.
- O INMET publica os dados uma vez por mês; os dias mais recentes ficam sem chuva medida até a publicação.
