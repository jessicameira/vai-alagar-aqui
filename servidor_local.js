// Servidor para testar no próprio computador, sem a Vercel:
//   DATABASE_URL=postgresql://... node servidor_local.js   ->   http://localhost:3000
// Entrega a pasta site/ e responde /api/<nome> com as mesmas funções de api/<nome>.js usadas na Vercel.
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const RAIZ = fileURLToPath(new URL(".", import.meta.url));
const SITE = join(RAIZ, "site");
const PORTA = Number(process.env.PORT || 3000);
const TIPOS = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".json": "application/json", ".png": "image/png" };

createServer(async (req, res) => {
  const caminho = decodeURIComponent(new URL(req.url, "http://localhost").pathname);
  try {
    const rota = caminho.match(/^\/api\/([a-z]+)$/);
    if (rota) {
      const modulo = await import(pathToFileURL(join(RAIZ, "api", `${rota[1]}.js`)).href);
      return await modulo.default(req, res);
    }
    const arquivo = normalize(join(SITE, caminho.endsWith("/") ? caminho + "index.html" : caminho));
    if (!arquivo.startsWith(SITE)) throw Object.assign(new Error("fora do site"), { code: "ENOENT" });
    const corpo = await readFile(arquivo);
    res.writeHead(200, { "Content-Type": TIPOS[extname(arquivo)] || "application/octet-stream" });
    res.end(corpo);
  } catch (erro) {
    res.writeHead(erro.code === "ENOENT" || erro.code === "ERR_MODULE_NOT_FOUND" ? 404 : 500);
    res.end(erro.code === "ENOENT" || erro.code === "ERR_MODULE_NOT_FOUND" ? "não encontrado" : String(erro));
  }
}).listen(PORTA, () => console.log(`Site em http://localhost:${PORTA}`));
