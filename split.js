#!/usr/bin/env node
/*
 * split.js — memecah nas_web.py menjadi file-file terpisah agar mudah diedit di VS Code.
 *
 *   node split.js [nas_web.py] [folder_tujuan] [--force]
 *   (bawaan: nas_web.py  ->  nas_web_src/)
 *
 *   --force   timpa folder tujuan walaupun sudah berisi file.
 *
 * Hasil di folder tujuan:
 *   server.py   kode Python (halaman diganti penanda __NAS_PAGE__)
 *   index.html  kerangka HTML (memanggil style.css dan app.js)
 *   style.css   seluruh CSS
 *   app.js      seluruh JavaScript
 *
 * Gabungkan kembali dengan merge.js. Catatan: merge.js memperkecil (minify) CSS/JS,
 * jadi nas_web.py hasil gabungan tidak cocok untuk dipecah lagi — simpan dan edit
 * folder nas_web_src/ sebagai sumber utama. (merge.js --no-minify menghasilkan file
 * yang bisa dipecah ulang dengan rapi.)
 */
const fs = require("fs");
const path = require("path");

const argv = process.argv.slice(2);
const FORCE = argv.includes("--force");
const pos = argv.filter(x => !x.startsWith("--"));
const SRC = pos[0] || "nas_web.py";
const OUT = pos[1] || "nas_web_src";

const PAGE_OPEN = 'PAGE = r"""';
const PAGE_CLOSE = '"""';
const MARKER = "__NAS_PAGE__";
const CSS_LINK = '<link rel="stylesheet" href="style.css">';
const JS_TAG = '<script src="app.js"></script>';

function fail(msg) {
  console.error("✖ " + msg);
  process.exit(1);
}

if (!fs.existsSync(SRC)) fail(`File ${SRC} tidak ditemukan.`);
const py = fs.readFileSync(SRC, "utf8");

// --- pisahkan halaman dari kode Python ---
const a = py.indexOf(PAGE_OPEN);
if (a < 0) fail(`Tidak menemukan '${PAGE_OPEN}' di ${SRC}.`);
const pageStart = a + PAGE_OPEN.length;
const pageEnd = py.indexOf(PAGE_CLOSE, pageStart);
if (pageEnd < 0) fail("Akhir string PAGE (\"\"\") tidak ditemukan.");
const page = py.slice(pageStart, pageEnd);
const server = py.slice(0, pageStart) + MARKER + py.slice(pageEnd);

// --- pisahkan CSS dan JavaScript dari HTML ---
function cut(text, open, close, fromEnd = false) {
  const s = text.indexOf(open);
  const e = fromEnd ? text.lastIndexOf(close) : text.indexOf(close, s);
  if (s < 0 || e < 0 || e < s) fail(`Tidak menemukan pasangan ${open} … ${close} di halaman.`);
  return { before: text.slice(0, s), inner: text.slice(s + open.length, e), after: text.slice(e + close.length) };
}
const st = cut(page, "<style>", "</style>");
const sc = cut(st.after, "<script>", "</script>", true);

for (const [name, text] of [["CSS", st.inner], ["JavaScript", sc.inner]]) {
  if (text.includes(CSS_LINK) || text.includes(JS_TAG))
    fail(`${name} berisi teks penanda yang dipakai skrip ini; pemecahan dibatalkan.`);
}

const html = st.before + CSS_LINK + sc.before + JS_TAG + sc.after;

// --- jangan menimpa sumber yang sedang diedit ---
const avgLine = t => t.length / Math.max(1, t.split("\n").length);
const minified = avgLine(sc.inner) > 400;
if (fs.existsSync(path.join(OUT, "app.js")) && !FORCE)
  fail(`${OUT}/ sudah berisi file. Supaya hasil editan tidak tertimpa, split dibatalkan.\n  Tambahkan --force bila memang ingin menimpa${minified ? " (PERHATIAN: " + SRC + " hasil minify, sumbernya akan sulit dibaca)" : ""}.`);
if (minified) console.warn(`⚠ ${SRC} sepertinya hasil merge.js yang sudah di-minify; app.js/style.css hasil split akan sulit dibaca.\n  Lebih baik pakai folder nas_web_src/ yang asli, atau gabungkan dengan: node merge.js --no-minify`);

// --- tulis hasil ---
fs.mkdirSync(OUT, { recursive: true });
const files = { "server.py": server, "index.html": html, "style.css": st.inner, "app.js": sc.inner };
for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(OUT, name), text, "utf8");

const lines = t => t.split("\n").length;
console.log(`✔ ${SRC} dipecah ke ${OUT}/`);
for (const [name, text] of Object.entries(files)) console.log(`   ${name.padEnd(11)} ${String(lines(text)).padStart(5)} baris`);
console.log(`\nSetelah mengedit, gabungkan lagi:  node merge.js ${OUT} ${SRC}`);