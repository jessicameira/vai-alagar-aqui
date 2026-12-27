// GET /api/contornos -> GeoJSON com a divisa oficial dos bairros (IPPUC), para o mapa.
import { banco, responder, falhou } from "./_banco.js";

export default async function handler(req, res) {
  try {
    const { rows } = await banco().query("SELECT chave, contorno FROM bairros ORDER BY chave");
    responder(res, 200, {
      type: "FeatureCollection",
      features: rows.map((r) => ({ type: "Feature", properties: { bairro: r.chave }, geometry: r.contorno })),
    }, 86400);
  } catch (erro) {
    falhou(res, erro);
  }
}
