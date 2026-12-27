// Conexão com o PostgreSQL compartilhada pelas funções da API.
// A senha vem da variável de ambiente DATABASE_URL (configurada na Vercel), nunca do código do site.
// Arquivos que começam com "_" não viram rotas na Vercel.
import pg from "pg";

let pool;

export function banco() {
  if (!pool) {
    const url = process.env.DATABASE_URL;
    if (!url) throw new Error("DATABASE_URL não configurada");
    const local = /@(localhost|127\.0\.0\.1)[:/]/.test(url);
    pool = new pg.Pool({
      connectionString: url,
      ssl: local ? false : { rejectUnauthorized: false },
      max: 3,
      idleTimeoutMillis: 10000,
    });
  }
  return pool;
}

/** Responde JSON. Os dados mudam uma vez por dia: a CDN da Vercel guarda a resposta por 1 hora. */
export function responder(res, status, corpo, cacheSegundos = 3600) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  if (status === 200 && cacheSegundos) {
    res.setHeader("Cache-Control", `public, s-maxage=${cacheSegundos}, stale-while-revalidate=86400`);
  }
  res.end(JSON.stringify(corpo));
}

export function falhou(res, erro) {
  console.error(erro);
  responder(res, 500, { erro: "Não foi possível consultar o banco de dados agora." });
}

export const dataBR = (iso) => iso.split("-").reverse().join("/"); // 2026-11-30 -> 30/11/2026
