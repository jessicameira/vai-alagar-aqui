// GET /api/rua?rua=XV DE NOVEMBRO&bairro=CENTRO -> histórico de ocorrências da rua no bairro.
// "rua" já vem normalizada pelo site (maiúsculas, sem acento e sem o tipo: RUA, AV...).
import { banco, responder, falhou } from "./_banco.js";

export default async function handler(req, res) {
  const params = new URL(req.url, "http://localhost").searchParams;
  const rua = (params.get("rua") || "").trim().slice(0, 120);
  const bairro = (params.get("bairro") || "").trim().slice(0, 60);
  if (!rua || !bairro) return responder(res, 400, { erro: "Informe rua e bairro." });
  try {
    const { rows } = await banco().query(`
      SELECT count(*)::int AS total,
             count(*) FILTER (WHERE o.validado_chuva)::int AS chuvoso,
             count(*) FILTER (WHERE o.subtipo = 'Alagamentos')::int AS alagamentos,
             to_char(max(o.data_hora), 'DD/MM/YYYY') AS ultima
      FROM ocorrencias_alagamento o JOIN bairros b ON b.id = o.bairro_id
      WHERE o.rua = $1 AND b.chave = $2`, [rua, bairro]);
    responder(res, 200, rows[0].total ? rows[0] : { total: 0 });
  } catch (erro) {
    falhou(res, erro);
  }
}
