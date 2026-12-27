-- Banco do projeto "Vai alagar aqui?" (PostgreSQL).
-- Segue o Diagrama de Entidade Relacionamento da proposta: BAIRROS, REGISTROS_METEOROLOGICOS,
-- OCORRENCIAS_ALAGAMENTO e ALERTAS_GERADOS. CHANCE_POR_FAIXA detalha o "limiar crítico" do bairro
-- em cinco faixas de chuva, e METADADOS guarda informações gerais da última análise.
-- Pode ser executado várias vezes (só cria o que não existe).

CREATE TABLE IF NOT EXISTS bairros (
    id                serial PRIMARY KEY,
    chave             text NOT NULL UNIQUE,      -- nome normalizado, como vem do 156 (ex.: SITIO CERCADO)
    nome              text NOT NULL,             -- nome para exibição (ex.: Sítio Cercado)
    centro_lat        double precision NOT NULL,
    centro_lon        double precision NOT NULL,
    contorno          jsonb NOT NULL,            -- geometria GeoJSON da divisa oficial do IPPUC
    limiar_critico_mm numeric(6, 1),             -- menor chuva (dia + anterior) com risco alto; nulo se nunca chega
    total_ocorrencias integer NOT NULL DEFAULT 0,
    total_alagamentos integer NOT NULL DEFAULT 0  -- só o subtipo "Alagamentos"
);

CREATE TABLE IF NOT EXISTS chance_por_faixa (
    bairro_id     integer NOT NULL REFERENCES bairros (id) ON DELETE CASCADE,
    faixa         smallint NOT NULL,             -- 0 = sem chuva ... 4 = muito forte
    chuva_min_mm  numeric(6, 1) NOT NULL,
    chuva_max_mm  numeric(6, 1),                 -- nulo = sem limite superior
    probabilidade numeric(5, 4) NOT NULL,        -- chance de ao menos um registro no dia (0 a 1)
    PRIMARY KEY (bairro_id, faixa)
);

CREATE TABLE IF NOT EXISTS registros_meteorologicos (
    id              bigserial PRIMARY KEY,
    bairro_id       integer REFERENCES bairros (id) ON DELETE CASCADE,  -- nulo = estação INMET (cidade toda)
    data            date NOT NULL,
    precipitacao_mm numeric(6, 1),               -- chuva do dia
    fonte           text NOT NULL                -- 'INMET A807' (medida) ou 'Open-Meteo' (prevista)
);
CREATE UNIQUE INDEX IF NOT EXISTS registros_meteorologicos_unico
    ON registros_meteorologicos (coalesce(bairro_id, 0), data, fonte);

CREATE TABLE IF NOT EXISTS ocorrencias_alagamento (
    id             bigserial PRIMARY KEY,
    bairro_id      integer NOT NULL REFERENCES bairros (id) ON DELETE CASCADE,
    data_hora      date NOT NULL,                -- o 156 informa só a data da solicitação
    subtipo        text NOT NULL,
    rua            text NOT NULL DEFAULT '',     -- logradouro normalizado, sem o tipo (RUA, AV...)
    validado_chuva boolean NOT NULL              -- chuva do dia + anterior >= 10 mm
);
CREATE INDEX IF NOT EXISTS ocorrencias_rua ON ocorrencias_alagamento (rua, bairro_id);

CREATE TABLE IF NOT EXISTS alertas_gerados (
    id                bigserial PRIMARY KEY,
    bairro_id         integer NOT NULL REFERENCES bairros (id) ON DELETE CASCADE,
    data_referencia   date NOT NULL,             -- dia a que o alerta se refere
    gerado_em         date NOT NULL,             -- dia em que a previsão foi consultada
    chuva_prevista_mm numeric(6, 1) NOT NULL,    -- dia + dia anterior
    probabilidade     numeric(5, 4) NOT NULL,
    nivel             text NOT NULL,             -- baixo, moderado, alto, muito alto
    UNIQUE (bairro_id, data_referencia, gerado_em)
);

CREATE TABLE IF NOT EXISTS metadados (
    chave text PRIMARY KEY,
    valor jsonb NOT NULL
);
