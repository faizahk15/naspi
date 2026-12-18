#!/usr/bin/env node
/*
 * merge.js — menggabungkan kembali hasil split.js menjadi satu file nas_web.py.
 *
 *   node merge.js [folder_sumber] [file_hasil] [--watch] [--no-minify]
 *   (bawaan: nas_web_src/  ->  nas_web.py)
 *
 *   --watch       gabungkan ulang otomatis setiap kali file di folder sumber disimpan.
 *   --no-minify   jangan perkecil CSS/JS (berguna untuk mencari kesalahan di Raspberry Pi).
 *
 * Minify (memperkecil ukuran CSS/JS sebelum digabung):
 *   - Paling bagus memakai esbuild:          npm install --save-dev esbuild
 *   - Atau terser + clean-css bila terpasang: npm install --save-dev terser clean-css
 *   - Tanpa keduanya: CSS dirapatkan dengan cara sederhana, JS dibiarkan apa adanya.
 *   Sumber di nas_web_src/ tidak diubah; hanya hasil gabungan yang diperkecil.
 *
 * File lama ditimpa; salinan cadangannya disimpan sebagai <file_hasil>.bak.
 */
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");

const args = process.argv.slice(2);
const WATCH = args.includes("--watch");
const MINIFY = !args.includes("--no-minify");
const pos = args.filter(x => !x.startsWith("--"));
const SRC = pos[0] || "nas_web_src";
const OUT = pos[1] || "nas_web.py";

const MARKER = "__NAS_PAGE__";
// Dicari dengan pola longgar, supaya tetap cocok setelah file diformat VS Code/Prettier
// (mis. <link rel="stylesheet" href="style.css" /> atau tag script yang terpecah ke beberapa baris).
const CSS_RE = /<link\b[^>]*\bhref\s*=\s*["']?style\.css["']?[^>]*>/gi;
const JS_RE = /<script\b[^>]*\bsrc\s*=\s*["']?app\.js["']?[^>]*>\s*<\/script\s*>/gi;

function read(name) {
  const p = path.join(SRC, name);
  if (!fs.existsSync(p)) throw new Error(`File ${p} tidak ditemukan. Jalankan split.js dulu.`);
  // VS Code di Windows bisa menyimpan dengan CRLF; samakan menjadi LF.
  return fs.readFileSync(p, "utf8").replace(/\r\n/g, "\n");
}

function once(text, re, label) {
  const n = (text.match(re) || []).length;
  if (n !== 1) throw new Error(`index.html harus berisi tepat satu ${label} (ditemukan ${n}).`);
}

// ------------------------------------------------------------ minify
function tryRequire(name) {
  for (const base of [process.cwd(), __dirname]) {
    try { return require(require.resolve(name, { paths: [base] })); } catch (_) {}
  }
  try { return require(name); } catch (_) { return null; }
}
let MIN = undefined;
function minifier() {
  if (MIN !== undefined) return MIN;
  const esbuild = tryRequire("esbuild");
  if (esbuild) {
    const opt = loader => ({ loader, minify: true, charset: "utf8", legalComments: "none" });
    return (MIN = { name: "esbuild",
      css: c => esbuild.transformSync(c, opt("css")).code,
      js: j => esbuild.transformSync(j, opt("js")).code });
  }
  const terser = tryRequire("terser"), CleanCSS = tryRequire("clean-css");
  if (terser || CleanCSS) {
    return (MIN = { name: [terser && "terser", CleanCSS && "clean-css"].filter(Boolean).join(" + "), async: !!terser,
      css: c => CleanCSS ? new CleanCSS({ level: 1 }).minify(c).styles : basicCss(c),
      js: j => terser ? terser.minify(j, { compress: true, mangle: true, format: { ascii_only: false } }).then(r => r.code) : j });
  }
  return (MIN = { name: "sederhana (CSS saja — pasang esbuild untuk hasil terbaik)", css: basicCss, js: j => j });
}
/** CSS: buang komentar & spasi berlebih. Aman untuk gaya penulisan style.css. */
function basicCss(c) {
  return c.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s+/g, " ").replace(/\s*([{};,])\s*/g, "$1").replace(/;}/g, "}").trim();
}
/** HTML: buang komentar dan indentasi di awal baris (isi teks tidak berubah). */
function basicHtml(h) {
  return h.replace(/<!--[\s\S]*?-->/g, "").replace(/\n[ \t]+/g, "\n").replace(/\n{2,}/g, "\n");
}
const kb = n => (n / 1024).toFixed(1) + " KB";

async function merge() {
  const server = read("server.py"), html = read("index.html");
  let css = read("style.css"), js = read("app.js");
  if (server.split(MARKER).length !== 2) throw new Error(`server.py harus berisi tepat satu ${MARKER}.`);
  once(html, CSS_RE, '<link ... href="style.css">');
  once(html, JS_RE, '<script src="app.js"></script>');

  // JavaScript diperiksa dulu: jika ada salah ketik, file lama tidak ditimpa.
  try { new Function(js); } catch (e) { throw new Error("Kesalahan sintaks di app.js: " + e.message + " — file tidak ditimpa."); }

  let page = html, minNote = "tanpa minify";
  const before = html.length + css.length + js.length;
  if (MINIFY) {
    const m = minifier();
    try {
      css = m.css(css);
      js = await m.js(js);
      new Function(js);                                   // hasil minify juga harus valid
    } catch (e) { throw new Error(`Minify (${m.name}) gagal: ${e.message}. Coba lagi dengan --no-minify.`); }
    page = basicHtml(html);
    minNote = "minify: " + m.name;
  }
  page = page.replace(CSS_RE, () => "<style>" + css + "</style>")
             .replace(JS_RE, () => "<script>" + js + "</script>");

  // Halaman disimpan sebagai string mentah Python r"""…""": tidak boleh ada """ dan tidak boleh diakhiri "\".
  if (page.includes('"""')) throw new Error('Halaman berisi tiga tanda kutip berturut-turut (""") yang akan memutus string Python. Ganti dengan \'\'\' atau pisahkan.' + (MINIFY ? " (bisa juga muncul dari hasil minify — coba --no-minify)" : ""));
  if (page.endsWith("\\")) throw new Error("Halaman tidak boleh diakhiri garis miring terbalik (\\).");

  const out = server.replace(MARKER, () => page);
  const sizeNote = `halaman ${kb(before)} → ${kb(page.length)}`;
  if (fs.existsSync(OUT) && fs.readFileSync(OUT, "utf8") === out) { console.log(`= ${OUT} sudah sama, tidak ada perubahan.`); return; }

  // Tulis ke file sementara, periksa sintaks Python (jika Python terpasang), baru ganti file asli.
  const tmp = OUT + ".tmp";
  fs.writeFileSync(tmp, out, "utf8");
  let pyNote = "Python ✔";
  try {
    execFileSync(process.platform === "win32" ? "python" : "python3",
      ["-c", "import ast,sys;ast.parse(open(sys.argv[1],encoding='utf-8').read())", tmp], { stdio: "pipe" });
  } catch (e) {
    if (e.code === "ENOENT") pyNote = "Python tidak terpasang, sintaks Python tidak diperiksa";
    else { fs.unlinkSync(tmp); throw new Error("Kesalahan sintaks Python: " + String(e.stderr || e.message).trim().split("\n").pop() + " — file tidak ditimpa."); }
  }
  if (fs.existsSync(OUT)) fs.copyFileSync(OUT, OUT + ".bak");
  fs.renameSync(tmp, OUT);

  const lines = out.split("\n").length;
  console.log(`✔ ${new Date().toLocaleTimeString()}  ${OUT} dibuat (${lines} baris, ${kb(out.length)})  ·  ${pyNote}  ·  JavaScript ✔`);
  console.log(`  ${minNote}  ·  ${sizeNote}`);
}

let running = false, again = false;
async function run() {
  if (running) { again = true; return; }
  running = true;
  try { await merge(); } catch (e) { console.error("✖ " + e.message); if (!WATCH) process.exitCode = 1; }
  running = false;
  if (again) { again = false; run(); }
}

run();
if (WATCH) {
  console.log(`Memantau ${SRC}/ … (Ctrl+C untuk berhenti)`);
  let t = null;
  fs.watch(SRC, (ev, file) => {
    if (!file || !/\.(py|html|css|js)$/.test(file)) return;
    clearTimeout(t); t = setTimeout(run, 200);     // tunggu penyimpanan selesai
  });
}
