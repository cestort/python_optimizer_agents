// Captura la infografía fotograma a fotograma con Chrome sin ventana (protocolo DevTools, sin paquetes) y la pasa a ffmpeg.
//   node capturar.mjs <es|en> [--fps 30] [--solo-poster] [--t 12.5]
// Salida en ./salida: infografia_<lang>.mp4, infografia_<lang>.png (último fotograma) y, con --t, prueba_<lang>_<t>.png
// Los PNG y GIF de esta carpeta (los que enseñan los README) se copian a mano desde ./salida; el GIF sale del mp4 con
// ffmpeg. Chrome: la ruta de Windows por defecto, o la variable CHROME. Todo en local: 127.0.0.1 y ficheros.
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync, rmSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { tmpdir } from "node:os";

const AQUI = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const lang = args[0] === "en" ? "en" : "es";
const opt = (n, d) => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : d; };
const FPS = Number(opt("--fps", 30));
const soloT = opt("--t", null);
const soloPoster = args.includes("--solo-poster");
const CHROME = process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const PUERTO = 9070;
const SALIDA = join(AQUI, "salida");
mkdirSync(SALIDA, { recursive: true });
const perfil = join(tmpdir(), "infografia_chrome_" + process.pid);

const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PUERTO}`, "--remote-debugging-address=127.0.0.1",
  `--user-data-dir=${perfil}`, "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-background-networking",
  "--disable-component-update", "--disable-sync", "--metrics-recording-only", "--hide-scrollbars", "--force-device-scale-factor=1",
  "--window-size=1080,1350", "about:blank"], { stdio: "ignore" });

const espera = (ms) => new Promise((r) => setTimeout(r, ms));
async function objetivo() {
  for (let i = 0; i < 80; i++) {
    try {
      const l = await (await fetch(`http://127.0.0.1:${PUERTO}/json/list`)).json();
      const p = l.find((x) => x.type === "page");
      if (p) return p.webSocketDebuggerUrl;
    } catch { /* aún arrancando */ }
    await espera(150);
  }
  throw new Error("Chrome no respondió");
}

const ws = new WebSocket(await objetivo());
await new Promise((r, e) => { ws.onopen = r; ws.onerror = e; });
let id = 0; const pend = new Map(); const eventos = [];
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } else eventos.push(d); };
const cdp = (method, params = {}) => new Promise((r, e) => { const n = ++id; pend.set(n, (d) => d.error ? e(new Error(method + ": " + d.error.message)) : r(d.result)); ws.send(JSON.stringify({ id: n, method, params })); });
const evalua = async (expr) => { const r = await cdp("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails)); return r.result.value; };

await cdp("Emulation.setDeviceMetricsOverride", { width: 1080, height: 1350, deviceScaleFactor: 1, mobile: false });
await cdp("Page.enable");
const url = pathToFileURL(join(AQUI, "infografia.html")).href + `?lang=${lang}&captura=1&t=0`;
await cdp("Page.navigate", { url });
for (let i = 0; i < 100 && !(await evalua("document.readyState === 'complete' && typeof render === 'function'").catch(() => false)); i++) await espera(100);
await evalua("document.fonts.ready.then(() => true)");
const DUR = await evalua("DURACION");
const pinta = (t) => evalua(`render(${t}); new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r(true))))`);
const foto = async (fmt = "png") => Buffer.from((await cdp("Page.captureScreenshot", { format: fmt, captureBeyondViewport: false })).data, "base64");

try {
  if (soloT !== null) {
    await pinta(Number(soloT));
    writeFileSync(join(SALIDA, `prueba_${lang}_${soloT}.png`), await foto());
  } else {
    await pinta(DUR);
    writeFileSync(join(SALIDA, `infografia_${lang}.png`), await foto());
    if (!soloPoster) {
      const mp4 = join(SALIDA, `infografia_${lang}.mp4`);
      const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4], { stdio: ["pipe", "inherit", "inherit"] });
      const total = Math.round(DUR * FPS);
      for (let f = 0; f <= total; f++) {
        await pinta(f / FPS);
        const b = await foto();
        if (!ff.stdin.write(b)) await new Promise((r) => ff.stdin.once("drain", r));
        if (f % 90 === 0) process.stdout.write(`fotograma ${f}/${total}\n`);
      }
      ff.stdin.end();
      const cod = await new Promise((r) => ff.on("close", r));
      console.log(`ffmpeg salió con ${cod}: ${mp4}`);
    }
  }
} finally {
  ws.close();
  chrome.kill();
  await espera(500);
  try { rmSync(perfil, { recursive: true, force: true }); } catch { /* Chrome puede tardar en soltarlo */ }
}
