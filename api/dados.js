// GET /api/dados -> bairros com a chance de alagamento por faixa de chuva + informações da análise.
import { banco, responder, falhou, dataBR } from "./_banco.js";

export default async function handler(req, res) {
  try {
    const db = banco();
    const [meta, bairros] = await Promise.all([
      db.query("SELECT chave, valor FROM metadados"),
      db.query(`
        SELECT b.chave, b.nome, b.centro_lat, b.centro_lon, b.total_ocorrencias, b.total_alagamentos,
               b.limiar_critico_mm, array_agg(c.probabilidade::float ORDER BY c.faixa) AS prob
        FROM bairros b JOIN chance_por_faixa c ON c.bairro_id = b.id
        GROUP BY b.id`),
    ]);
    const m = Object.fromEntries(meta.rows.map((r) => [r.chave, r.valor]));
    responder(res, 200, {
      gerado_em: dataBR(m.gerado_em),
      periodo: m.periodo.map(dataBR),
      faixas_mm: m.faixas_mm,
      nomes_faixas: m.nomes_faixas,
      dias_por_faixa: m.dias_por_faixa,
      subtipos: m.subtipos,
      tipos_logradouro: m.tipos_logradouro,
      bairros: Object.fromEntries(bairros.rows.map((b) => [b.chave, {
        nome: b.nome,
        centro: [b.centro_lat, b.centro_lon],
        prob: b.prob,
        ocorrencias: b.total_ocorrencias,
        alagamentos: b.total_alagamentos,
        limiar_critico_mm: b.limiar_critico_mm === null ? null : Number(b.limiar_critico_mm),
      }])),
    });
  } catch (erro) {
    falhou(res, erro);
  }
}
