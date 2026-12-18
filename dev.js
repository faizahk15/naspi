#!/usr/bin/env node
/*
 * dev.js — server uji untuk mengedit tampilan web NAS di komputer sendiri (tanpa Raspberry Pi).
 *
 *   node dev.js [folder_sumber] [--share=folder_file] [--port=8080] [--warn] [--net=lte|eth|none] [--demo-pass=demo-polmed]
 *   (bawaan: nas_web_src/, --share=test_share, --port=8080, --net=lte, --demo-pass=demo-polmed)
 *
 * - Menyajikan index.html, style.css, app.js langsung dari folder hasil split.js.
 *   Halaman otomatis dimuat ulang setiap kali file disimpan.
 * - Semua /api/... dijawab dengan DATA PALSU (nilai acak yang berubah pelan),
 *   kecuali file: Pengelola File memakai folder lokal --share (unggah, hapus,
 *   salin, dsb. benar-benar dilakukan di folder itu, jadi pakai folder uji).
 * - --warn   memaksa nilai melewati batas, untuk menguji tampilan peringatan.
 * - --net    sumber internet palsu: modem LTE, kabel Ethernet, atau tidak ada.
 * - --demo-pass  password admin: mematikan mode demo & setelan administrasi (bawaan: demo-polmed, sama dengan server.py).
 * - Setelan administrasi (hotspot, password, ambang) hanya disimpan di memori; cover art lagu butuh ffmpeg.
 * - Hapus = pindah ke <share>/.trash (sama seperti server.py); Musik membaca semua audio di share.
 * - Thumbnail: memakai ffmpeg bila terpasang di komputer ini; bila tidak, gambar
 *   asli disalin ke .thumbs (video tanpa thumbnail).
 *
 * File ini TIDAK ikut digabung oleh merge.js; data palsu hanya ada di sini.
 * Butuh Node.js 16 atau lebih baru, tanpa npm install.
 */
const http = require("http");
const fs = require("fs");
const fsp = fs.promises;
const path = require("path");
const os = require("os");
const { URL } = require("url");

// ------------------------------------------------------------ argumen
const args = process.argv.slice(2);
const opt = (k, d) => { const a = args.find(x => x.startsWith(`--${k}=`)); return a ? a.split("=").slice(1).join("=") : d; };
const SRC = path.resolve(args.find(x => !x.startsWith("--")) || "nas_web_src");
const SHARE = path.resolve(opt("share", "test_share"));
const PORT = +opt("port", 8080);
const WARN = args.includes("--warn");
const NET = opt("net", "lte");
const PASS = opt("demo-pass", opt("pass", "demo-polmed"));
const TRASH = ".trash", TRASH_DAYS = 60;
const { execFile } = require("child_process");
if (!fs.existsSync(path.join(SRC, "index.html"))) { console.error(`✖ ${SRC}/index.html tidak ada. Jalankan split.js dulu.`); process.exit(1); }
fs.mkdirSync(SHARE, { recursive: true });

// ------------------------------------------------------------ data palsu
const LIMIT_DEFAULT = { temp: 40, hum: [30, 70], cpu_temp: 75, batt: 20, cell: 300 };
let LIMITS = JSON.parse(JSON.stringify(LIMIT_DEFAULT));           // bisa diubah lewat setelan administrasi (palsu, hilang saat dev.js berhenti)
// administrasi palsu: password admin = --demo-pass; hotspot & password login hanya disimpan di memori
const admin = { started: Math.floor(Date.now() / 1000), hotspot: { con: "Hotspot", ssid: "NasPI", active: true, band: "2,4 GHz", iface: "wlan0", secured: true }, webPassChanged: false, adminPass: null };
const start = Date.now();
const rnd = (a, b) => a + Math.random() * (b - a);
const clampN = (v, a, b) => Math.min(b, Math.max(a, v));
// nilai yang "berjalan acak" pelan supaya terlihat seperti sensor asli
const walk = { temp: 29, hum: 55, ssd: 44, cpu: 22, cputemp: 52, ram: 35, batt: 82, ma: -420, speed: 0 };
function tick() {
  walk.temp = clampN(walk.temp + rnd(-.3, .3), 24, WARN ? 45 : 38);
  walk.hum = clampN(walk.hum + rnd(-1, 1), 35, WARN ? 85 : 68);
  walk.ssd = clampN(walk.ssd + rnd(-.6, .6), 35, WARN ? 66 : 58);
  walk.cpu = clampN(walk.cpu + rnd(-8, 8), 2, 100);
  walk.cputemp = clampN(walk.cputemp + rnd(-1, 1), 42, WARN ? 82 : 70);
  walk.ram = clampN(walk.ram + rnd(-2, 2), 20, 80);
  walk.ma = Math.random() < .02 ? -walk.ma : walk.ma;                 // sesekali berganti mengisi/dipakai
  walk.batt = clampN(walk.batt + (walk.ma > 0 ? .15 : -.08), WARN ? 4 : 10, 100);
  walk.speed = Math.random() < .2 ? rnd(2e5, 2.5e7) : walk.speed * .5;
  if (WARN) { walk.temp = Math.max(walk.temp, 41); walk.ssd = Math.max(walk.ssd, 61); walk.ma = -Math.abs(walk.ma); walk.batt = Math.min(walk.batt, 15); }
}
setInterval(tick, 1000);

function diskInfo() {
  try { const s = fs.statfsSync(SHARE); return { total: s.blocks * s.bsize, free: s.bavail * s.bsize, used: (s.blocks - s.bfree) * s.bsize }; }
  catch { return { total: 512e9, used: 131e9, free: 381e9 }; }
}
function status() {
  const now = new Date(), r1 = n => Math.round(n * 10) / 10, pct = Math.round(walk.batt);
  const cells = [0, 1, 2, 3].map(i => Math.round(3300 + walk.batt * 8.5 + (WARN ? [80, 60, 90, -560] : [12, -8, 20, -30])[i]));
  const d = { temp: r1(walk.temp), hum: Math.round(walk.hum), ssd: Math.round(walk.ssd), cpu_temp: r1(walk.cputemp) };
  const warnings = [];
  if (d.temp >= LIMITS.temp) warnings.push(`Suhu tinggi: ${d.temp} °C (batas ${LIMITS.temp} °C)`);
  if (d.hum >= LIMITS.hum[1]) warnings.push(`Kelembapan tinggi: ${d.hum}% (batas ${LIMITS.hum[1]}%)`);
  if (d.hum <= LIMITS.hum[0]) warnings.push(`Kelembapan rendah: ${d.hum}% (batas ${LIMITS.hum[0]}%)`);
  if (walk.ma <= 0 && pct <= LIMITS.batt) warnings.push(`Baterai lemah: ${pct}% — segera isi daya`);
  const spread = Math.max(...cells) - Math.min(...cells);
  if (spread > LIMITS.cell) warnings.push(`Sel baterai tidak seimbang: selisih ${spread} mV (sel ${cells.indexOf(Math.min(...cells)) + 1} paling rendah, ${(Math.min(...cells) / 1000).toFixed(2)} V) — periksa/ganti sel itu`);
  if (testWarn > Date.now()) warnings.push("Peringatan uji coba dari tab Pengujian (bukan masalah sungguhan)");
  const p2 = n => String(n).padStart(2, "0");
  return {
    time: `${p2(now.getDate())}-${p2(now.getMonth() + 1)}-${now.getFullYear()} ${p2(now.getHours())}:${p2(now.getMinutes())}:${p2(now.getSeconds())}`,
    monitor_ok: true,
    battery: { pct, ma: Math.round(walk.ma + rnd(-15, 15)), mv: cells.reduce((a, b) => a + b, 0), cells },
    temp: d.temp, hum: d.hum, ip: "10.42.0.1", nas_activity: walk.speed > 5120, speed_bps: walk.speed,
    hotspot_clients: 3, cpu_percent: walk.cpu, cpu_temp: d.cpu_temp,
    ram: { total: 8e9, used: 8e9 * walk.ram / 100 },
    uptime: Math.round(3 * 3600 + (Date.now() - start) / 1000),
    disk: { ...diskInfo(), path: SHARE, device: "/dev/sda1", fstype: "ext4", mount: "/media/pi/SSD", trash: trashItems().reduce((a, m) => a + (m.size || 0), 0) },
    ifaces: { hotspot: "10.42.0.1", lte: NET === "lte" ? "192.168.225.32" : null, eth: NET === "eth" ? "192.168.1.20" : null, tailscale: "100.101.102.103" },
    ssd: { ok: true, device: "/dev/sda", model: "Samsung SSD 990 PRO 1TB (palsu)", temp: d.ssd, passed: true, hours: 312, wear: 1, written_tb: 2.15,
      read_tb: 3.4, serial: "S6Z1NX0T000000", firmware: "4B2QJXD7", capacity: 1e12, cycles: 87, unsafe: 4, spare: 100, media_errors: 0, type: "nvme" },
    limits: LIMITS, warnings, uplink: uplink(), demo: !!settings.demo, log: { last: logSeq, alert: logAlert },
  };
}
const RANGES = { "1m": 60, "10m": 600, "1h": 3600, "24h": 86400, "7d": 604800, "30d": 2592000 };
function history(range) {
  const span = RANGES[range] || 86400, now = Math.floor(Date.now() / 1000), since = now - span;
  const bucket = span <= 600 ? 2 : span <= 3600 ? 15 : Math.max(60, Math.floor(span / 288));
  const rows = [];
  for (let t = Math.ceil(since / bucket) * bucket; t <= now; t += bucket) {
    if (span > 86400 && t > now - 3 * 86400 && t < now - 3 * 86400 + 7200) continue;   // celah: alat sempat mati
    const day = Math.sin(((t % 86400) / 86400) * 2 * Math.PI - 1.6), n = () => rnd(-.4, .4);
    const temp = 29 + 3 * day + n(), r1 = v => Math.round(v * 10) / 10;
    rows.push([t, r1(temp), r1(60 - 8 * day + n() * 3), r1(temp + 13 + n()), r1(temp + 20 + n() * 2), r1(100 - ((t / 60) % 600) / 6.5)]);
  }
  return { since, now, bucket, rows };
}
function uplink() {
  if (NET === "eth") return { iface: "eth0", kind: "ethernet", gateway: "192.168.1.1", ip: "192.168.1.20" };
  if (NET === "lte") return { iface: "usb0", kind: "lte", gateway: "192.168.225.1", ip: "192.168.225.32" };
  return { iface: null, kind: null };
}
const network = () => ({
  uplink: uplink(),
  eth: NET === "eth" ? { iface: "eth0", present: true, carrier: true, speed: 1000, mac: "dc:a6:32:00:11:22", ip: "192.168.1.20", rx: 812e6, tx: 95e6 }
                     : { iface: "eth0", present: true, carrier: false, speed: null, mac: "dc:a6:32:00:11:22", ip: null, rx: 0, tx: 0 },
  lte: NET === "none" ? { iface: "usb0", ip: null, error: "Port AT /dev/ttyUSB2 tidak ditemukan (palsu)" } : { iface: "usb0", ip: "192.168.225.32", operator: "TELKOMSEL", tech: "4G LTE", band: "BAND3", mode: "LTE", online: "Online",
         dbm: -71 + Math.round(rnd(-4, 4)), bars: 4, rx: 48e6, tx: 9e6 },
  hotspot: { iface: "wlan0", ip: "10.42.0.1", clients: [
    { mac: "4a:11:22:33:44:55", ip: "10.42.0.23", name: "MacBook-Uji", signal: -48, connected: 1830, rx: 52e6, tx: 934e6 },
    { mac: "9c:aa:bb:cc:dd:ee", ip: "127.0.0.1", name: "HP-Uji", signal: -67, connected: 240, rx: 1.2e6, tx: 5.4e6 },
    { mac: "de:ad:be:ef:00:01", ip: "10.42.0.88", name: null, signal: -80, connected: 35, rx: 2e4, tx: 1e5 }] },
  you: "127.0.0.1",
});
const services = { samba: true, monitor: true, lte: true };
let testWarn = 0;                                    // peringatan simulasi (tab Pengujian), sampai waktu ini
const wifi = { names: {}, blocked: {} };             // Wi-Fi palsu: nama & blokir hanya di memori
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SELFTEST = {                                   // hasil uji palsu (server.py menjalankan uji sungguhan)
  monitor: () => [true, [["File status", "/run/nas-status.json"], ["Diperbarui", "1 detik lalu"], ["Suhu udara", walk.temp.toFixed(1) + " °C"], ["Kelembapan", walk.hum.toFixed(0) + "%"], ["Baterai", "82% · -120 mA"]]],
  smart: () => [true, [["Perangkat", "/dev/sda"], ["Model", "SSD-UJI 256GB"], ["Uji SMART", "LULUS"], ["Keausan", "1%"], ["Jam menyala", "412 jam"]]],
  disk: () => [true, [["Ukuran uji", "64 MB"], ["Kecepatan tulis", (180 + rnd(-20, 20)).toFixed(1) + " MB/s"], ["Kecepatan baca", (300 + rnd(-30, 30)).toFixed(1) + " MB/s"], ["Ruang bebas", "29.8 GB"]]],
  internet: () => [NET !== "none", [["Jalur internet aktif", NET === "eth" ? "Ethernet (eth0)" : NET === "none" ? "tidak ada" : "Modem LTE (usb0)"], ["Ping Ethernet (eth0)", NET === "eth" ? "100% balasan · rata-rata 18 ms" : "tidak tersambung"], ["Ping LTE (usb0)", NET === "none" ? "tidak tersambung" : "100% balasan · rata-rata 62 ms"], ["DNS", NET === "none" ? "gagal" : "berhasil · 34 ms"]]],
  tailscale: () => [true, [["Status", "Running"], ["Nama perangkat", "naspi.tail1234.ts.net"], ["Alamat", "100.98.109.112"], ["Perangkat lain online", "1 dari 3: laptop-faiz"]]],
  hotspot: () => [true, [["Profil", "Hotspot"], ["SSID", admin.hotspot.ssid], ["Status", "aktif"], ["IP hotspot", "10.42.0.1"], ["Perangkat tersambung", "3"]]],
  services: () => [true, ["nas-web", "nas-monitor", "smbd", "nmbd", "NetworkManager", "tailscaled"].map(u => [u, "active"])],
};
let settings = { theme: "fajar", wallpaper: null, wpFit: "cover", wpPos: "center", wpDim: 0.15, wpAnim: true, demo: false, demoKeep: [] };
// ------------------------------------------------------------ tempat sampah & folder abadi (sama seperti server.py)
const trashRoot = () => path.join(SHARE, TRASH);
function keepLocked(full) {
  if (!settings.demo) return false;
  const r = relOf(full);
  return settings.demoKeep.some(k => r === k || r.startsWith(k + "/") || k.startsWith(r + "/") || r === "");
}
function trashPut(full) {
  const isDir = fs.statSync(full).isDirectory(), size = isDir ? treeSize(full).size : fs.statSync(full).size;
  const id = `${Math.floor(Date.now() / 1000)}-${Math.random().toString(16).slice(2, 8).padEnd(6, "0")}`, box = path.join(trashRoot(), id);
  fs.mkdirSync(box, { recursive: true }); fs.renameSync(full, path.join(box, path.basename(full)));
  fs.writeFileSync(box + ".json", JSON.stringify({ path: relOf(full), name: path.basename(full), dir: isDir, size, deleted: Date.now() / 1000 }));
}
function trashItems() {
  if (!fs.existsSync(trashRoot())) return [];
  return fs.readdirSync(trashRoot()).filter(n => /^\d+-[0-9a-f]{6}\.json$/.test(n)).map(n => {
    try { const m = JSON.parse(fs.readFileSync(path.join(trashRoot(), n))); m.id = n.slice(0, -5); m.left = Math.max(0, TRASH_DAYS - (Date.now() / 1000 - m.deleted) / 86400); return m } catch { return null }
  }).filter(Boolean).sort((a, b) => b.deleted - a.deleted);
}
function trashDrop(id) { fs.rmSync(path.join(trashRoot(), id), { recursive: true, force: true }); fs.rmSync(path.join(trashRoot(), id + ".json"), { force: true }) }
const AUDIO = /\.(mp3|wav|flac|aac|ogg|oga|m4a|opus)$/i;

// ------------------------------------------------------------ log (aplikasi Logging)
const LOGS = { file: [], system: [] };
let logSeq = 0, logAlert = 0;
const human = n => n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB";
function logEv(kind, level, act, msg, extra = {}) {
  const q = LOGS[kind], last = q[q.length - 1], e = { id: ++logSeq, t: Date.now() / 1000, level, act, msg, ...extra };
  if (kind === "system" && last && last.msg === msg && last.level === level && e.t - last.t < 600) { q.pop(); e.n = (last.n || 1) + 1; e.replaces = last.id }
  q.push(e); if (q.length > 3000) q.shift();
  if (kind === "system" && level !== "info") logAlert = e.id;
  return e;
}
const ipOf = req => (req.socket.remoteAddress || "").replace(/^::ffff:/, "");
let curReq = null;                                   // permintaan yang sedang diproses (untuk IP di log)
const fileLog = (act, msg, p, level = "info") => logEv("file", level, act, msg, { path: p, ...(curReq ? { ip: ipOf(curReq) } : {}) });
logEv("system", "info", "pesan", `Server uji dev.js dimulai (data palsu, internet: ${NET})`);
const FAKE_SYS = [["info", "monitor", "UPS: 4 sel terbaca normal", "nas-monitor"], ["info", "monitor", "OLED diperbarui", "nas-monitor"],
  ["warning", "monitor", "DHT11: pembacaan gagal, mencoba lagi", "nas-monitor"], ["info", "pesan", "Riwayat sensor dicatat"],
  ["error", "web", "Contoh error palsu: smartctl timeout"]];
setInterval(() => { const [lv, act, msg, src] = FAKE_SYS[Math.floor(Math.random() * (WARN ? FAKE_SYS.length : 4))]; logEv("system", lv, act, msg, src ? { src } : {}) }, 25000);

// ------------------------------------------------------------ file lokal (folder --share)
const MIME = { html: "text/html", htm: "text/html", css: "text/css", js: "text/javascript", json: "application/json", txt: "text/plain; charset=utf-8",
  md: "text/plain; charset=utf-8", csv: "text/csv", py: "text/plain; charset=utf-8", svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg",
  gif: "image/gif", webp: "image/webp", bmp: "image/bmp", avif: "image/avif", mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm", mov: "video/quicktime",
  ogv: "video/ogg", mp3: "audio/mpeg", wav: "audio/wav", flac: "audio/flac", ogg: "audio/ogg", m4a: "audio/mp4", aac: "audio/aac", opus: "audio/ogg", pdf: "application/pdf", zip: "application/zip" };
const mimeOf = p => MIME[path.extname(p).slice(1).toLowerCase()] || "application/octet-stream";
class HttpErr extends Error { constructor(code, msg) { super(msg); this.code = code } }
function resolve(rel) {
  const parts = String(rel || "").replace(/\\/g, "/").split("/").filter(p => p && p !== ".");
  if (parts.includes("..")) throw new HttpErr(400, "path tidak valid");
  if (parts[0] === TRASH) throw new HttpErr(403, "Tempat sampah hanya bisa dibuka lewat aplikasi Tempat Sampah");
  if (settings.demo && parts.some(p => p.startsWith("."))) throw new HttpErr(404, "item tersembunyi tidak tersedia selama mode demo");
  const full = path.resolve(SHARE, ...parts);
  if (full !== SHARE && !full.startsWith(SHARE + path.sep)) throw new HttpErr(403, "di luar folder share");
  return full;
}
const relOf = full => path.relative(SHARE, full).split(path.sep).join("/");
const validName = n => typeof n === "string" && n.length > 0 && n.length <= 255 && n !== "." && n !== ".." && !/[\/\\\0]/.test(n);
function uniquePath(folder, name) {
  const ext = path.extname(name), base = name.slice(0, name.length - ext.length);
  let p = path.join(folder, name), n = 1;
  while (fs.existsSync(p)) p = path.join(folder, `${base} (${n++})${ext}`);
  return p;
}
function treeSize(full) {
  let size = 0, files = 0, dirs = 0;
  for (const e of fs.readdirSync(full, { withFileTypes: true })) {
    const p = path.join(full, e.name);
    if (e.isDirectory()) { const t = treeSize(p); size += t.size; files += t.files; dirs += 1 + t.dirs }
    else { try { size += fs.lstatSync(p).size; files++ } catch {} }
  }
  return { size, files, dirs };
}
function entry(full, name) {
  const st = fs.statSync(full), dir = st.isDirectory();
  return { name, dir, size: dir ? null : st.size, mtime: Math.floor(st.mtimeMs / 1000) };
}
function sendFile(req, res, full, inline) {
  const st = fs.statSync(full), type = mimeOf(full), name = path.basename(full);
  const head = { "Content-Type": type, "Accept-Ranges": "bytes",
    "Content-Disposition": `${inline ? "inline" : "attachment"}; filename*=UTF-8''${encodeURIComponent(name)}` };
  if (inline && /html|xml|svg|javascript/.test(type)) head["Content-Security-Policy"] = "sandbox";
  const m = /bytes=(\d*)-(\d*)/.exec(req.headers.range || "");
  if (m) {                                            // Range: perlu untuk menggeser posisi video/lagu
    let a = m[1] ? +m[1] : st.size - +m[2], b = m[1] && m[2] ? +m[2] : st.size - 1;
    b = Math.min(b, st.size - 1);
    res.writeHead(206, { ...head, "Content-Range": `bytes ${a}-${b}/${st.size}`, "Content-Length": b - a + 1 });
    return fs.createReadStream(full, { start: a, end: b }).pipe(res);
  }
  res.writeHead(200, { ...head, "Content-Length": st.size });
  fs.createReadStream(full).pipe(res);
}
// ------------------------------------------------------------ thumbnail (meniru server: <share>/.thumbs/<path>.jpg)
const THUMB_DIR = ".thumbs";
const IMG_EXT = /\.(jpe?g|png|gif|webp|bmp|tiff?)$/i, VID_EXT = /\.(mp4|m4v|mov|mkv|webm|avi|wmv|flv|3gp|ogv|ts)$/i;
let FFMPEG = null;
execFile("ffmpeg", ["-version"], e => { FFMPEG = !e });
const thumbCaps = () => ({ img: true, video: !!FFMPEG, audio: !!FFMPEG });
const artFail = new Set();                           // file audio tanpa cover art (path|mtime), supaya ffmpeg tidak dijalankan berulang
/** Cover art lagu lewat ffmpeg (server.py membaca MP3/FLAC/M4A sendiri; di sini cukup ffmpeg). size = sisi maks., 0 = ukuran asli. */
function audioArt(full, size) {
  const key = full + "|" + fs.statSync(full).mtimeMs;
  if (!FFMPEG || artFail.has(key)) return Promise.resolve(null);
  const vf = size ? ["-vf", `scale=${size}:${size}:force_original_aspect_ratio=decrease`] : [];
  return new Promise(r => execFile("ffmpeg", ["-v", "error", "-nostdin", "-i", full, "-an", "-map", "0:v:0", "-frames:v", "1", ...vf, "-c:v", "mjpeg", "-q:v", "3", "-f", "image2pipe", "-"],
    { encoding: "buffer", maxBuffer: 32 * 1024 * 1024, timeout: 30000 }, (e, out) => { if (e || !out || !out.length) { artFail.add(key); r(null) } else r(out) }));
}
function thumbTwin(full, isDir) {
  const rel = path.relative(SHARE, full);
  if (!rel || rel.startsWith("..") || rel.split(path.sep)[0] === THUMB_DIR) return null;
  return path.join(SHARE, THUMB_DIR, rel) + (isDir ? "" : ".jpg");
}
const thumbFresh = (twin, src) => { try { return fs.statSync(twin).mtimeMs >= fs.statSync(src).mtimeMs } catch { return false } };
async function makeThumb(full) {
  const twin = thumbTwin(full, false); if (!twin) return false;
  if (thumbFresh(twin, full)) return true;
  const isImg = IMG_EXT.test(full), isVid = VID_EXT.test(full);
  if (AUDIO.test(full)) {
    const art = await audioArt(full, 256); if (!art) return false;
    fs.mkdirSync(path.dirname(twin), { recursive: true }); fs.writeFileSync(twin, art); return true;
  }
  if (!isImg && !(isVid && FFMPEG)) return false;
  fs.mkdirSync(path.dirname(twin), { recursive: true });
  if (FFMPEG) {
    const tmp = twin + ".tmp.jpg";
    const ok = await new Promise(r => execFile("ffmpeg", ["-v", "error", "-nostdin", "-y", "-i", full, "-frames:v", "1", "-vf", "scale=256:256:force_original_aspect_ratio=decrease", "-q:v", "5", tmp], { timeout: 60000 }, e => r(!e)));
    if (ok && fs.existsSync(tmp)) { fs.renameSync(tmp, twin); fileLog("thumb", `Thumbnail dibuat: ${path.basename(full)}`, relOf(full)); return true }
    try { fs.unlinkSync(tmp) } catch {}
    if (!isImg) return false;
  }
  fs.copyFileSync(full, twin);                       // tanpa ffmpeg: salin gambar aslinya saja
  fileLog("thumb", `Thumbnail dibuat: ${path.basename(full)} (salinan, ffmpeg tidak ada)`, relOf(full));
  return true;
}
function thumbsMove(src, dst) {
  const isDir = fs.existsSync(dst) && fs.statSync(dst).isDirectory(), a = thumbTwin(src, isDir), b = thumbTwin(dst, isDir);
  try { if (!a || !fs.existsSync(a)) return; if (!b) return fs.rmSync(a, { recursive: true, force: true });
    fs.rmSync(b, { recursive: true, force: true }); fs.mkdirSync(path.dirname(b), { recursive: true }); fs.renameSync(a, b) } catch {}
}
function thumbsCopy(src, dst) {
  const isDir = fs.statSync(dst).isDirectory(), a = thumbTwin(src, isDir), b = thumbTwin(dst, isDir);
  try { if (a && b && fs.existsSync(a)) { fs.mkdirSync(path.dirname(b), { recursive: true }); fs.cpSync(a, b, { recursive: true, preserveTimestamps: true }) } } catch {}
}
function thumbsRemove(full, isDir) { const t = thumbTwin(full, isDir); if (t) fs.rmSync(t, { recursive: true, force: true }) }
const fileVersion = f => { const st = fs.statSync(f); return `${Math.round(st.mtimeMs * 1e6)}-${st.size}` };

// ZIP sederhana tanpa kompresi (cukup untuk pengujian)
const CRC = new Int32Array(256).map((_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c });
const crc32 = buf => { let c = -1; for (const b of buf) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ -1) >>> 0 };
function makeZip(items) {
  const parts = [], central = []; let offset = 0;
  for (const { name, data } of items) {
    const nm = Buffer.from(name, "utf8"), crc = crc32(data), lh = Buffer.alloc(30);
    lh.writeUInt32LE(0x04034b50, 0); lh.writeUInt16LE(20, 4); lh.writeUInt16LE(0x0800, 6); lh.writeUInt32LE(crc, 14);
    lh.writeUInt32LE(data.length, 18); lh.writeUInt32LE(data.length, 22); lh.writeUInt16LE(nm.length, 26);
    const ch = Buffer.alloc(46);
    ch.writeUInt32LE(0x02014b50, 0); ch.writeUInt16LE(20, 4); ch.writeUInt16LE(20, 6); ch.writeUInt16LE(0x0800, 8); ch.writeUInt32LE(crc, 16);
    ch.writeUInt32LE(data.length, 20); ch.writeUInt32LE(data.length, 24); ch.writeUInt16LE(nm.length, 28); ch.writeUInt32LE(offset, 42);
    parts.push(lh, nm, data); central.push(ch, nm); offset += 30 + nm.length + data.length;
  }
  const cd = Buffer.concat(central), end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(items.length, 8); end.writeUInt16LE(items.length, 10);
  end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(offset, 16);
  return Buffer.concat([...parts, cd, end]);
}

// ------------------------------------------------------------ muat ulang otomatis
const clients = new Set();
let reloadT = null;
fs.watch(SRC, (ev, f) => {
  if (!f || !/\.(html|css|js)$/.test(f)) return;
  clearTimeout(reloadT);
  reloadT = setTimeout(() => { for (const c of clients) c.write("data: reload\n\n"); console.log(`↻ ${f} berubah — halaman dimuat ulang`) }, 150);
});
const RELOAD_SNIPPET = `<script>/* disisipkan dev.js, tidak ada di file asli */new EventSource("/__dev/events").onmessage=()=>location.reload();</script>`;

// ------------------------------------------------------------ router
const json = (res, obj, code = 200) => { res.writeHead(code, { "Content-Type": "application/json" }); res.end(JSON.stringify(obj)) };
const body = req => new Promise((ok, no) => { let d = ""; req.on("data", c => d += c); req.on("end", () => { try { ok(d ? JSON.parse(d) : {}) } catch (e) { no(new HttpErr(400, "JSON tidak valid")) } }) });
const delay = ms => new Promise(r => setTimeout(r, ms));

async function handle(req, res) {
  const u = new URL(req.url, "http://x"), q = u.searchParams, P = u.pathname, M = req.method;
  curReq = req;

  if (P === "/" || P === "/index.html") {
    const html = (await fsp.readFile(path.join(SRC, "index.html"), "utf8")).replace(/<\/body>/i, RELOAD_SNIPPET + "</body>");
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" }); return res.end(html);
  }
  if (P === "/style.css" || P === "/app.js") {
    res.writeHead(200, { "Content-Type": mimeOf(P) + "; charset=utf-8", "Cache-Control": "no-store" });
    return res.end(await fsp.readFile(path.join(SRC, P.slice(1))));
  }
  if (P === "/__dev/events") {
    res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-store", Connection: "keep-alive" });
    res.write(": ok\n\n"); clients.add(res); req.on("close", () => clients.delete(res)); return;
  }
  if (["/fav-icon.svg", "/fav-icon.png", "/fav-icon-32.png", "/favicon.ico"].includes(P)) {   // ikon diambil dari server.py
    const src = fs.readFileSync(path.join(SRC, "server.py"), "utf8");
    if (P === "/fav-icon.svg") { res.writeHead(200, { "Content-Type": "image/svg+xml" }); return res.end(src.match(/FAVICON_SVG = """([\s\S]*?)"""/)[1]) }
    const m = src.match(new RegExp((P === "/fav-icon.png" ? "FAVICON_180" : "FAVICON_32") + ' = base64\\.b64decode\\(\\s*"([^"]+)"'));
    res.writeHead(200, { "Content-Type": "image/png" }); return res.end(Buffer.from(m[1], "base64"));
  }
  if (P === "/font/main.ttf") {
    const f = ["Lexend-VariableFont_wght.ttf"].map(n => path.join(SRC, n)).find(fs.existsSync);
    if (f) return sendFile(req, res, f, true); throw new HttpErr(404, "font tidak ada");
  }

  // --- status, riwayat, jaringan, kontrol, pengaturan (palsu) ---
  if (P === "/api/status") return json(res, status());
  if (P === "/api/logs") {
    const kind = q.get("kind") === "system" ? "system" : "file", after = +q.get("after") || 0;
    let rows = LOGS[kind].filter(e => e.id > after); if (!after) rows = rows.slice(-800);
    return json(res, { entries: rows, last: logSeq });
  }
  if (P === "/api/logs/clear" && M === "POST") {
    if (settings.demo) throw new HttpErr(403, "Dinonaktifkan dalam mode demo");
    const kind = (await body(req)).kind === "system" ? "system" : "file"; LOGS[kind] = [];
    logEv("system", "info", "pesan", `Log ${kind === "system" ? "sistem" : "file"} dikosongkan`); return json(res, { ok: true });
  }
  if (P === "/api/history") return json(res, history(q.get("range")));
  if (P === "/api/history.csv") {
    const h = history(q.get("range"));
    const lines = ["waktu,suhu_udara_c,kelembapan_pct,suhu_ssd_c,suhu_cpu_c,baterai_pct,arus_baterai_ma",
      ...h.rows.map(r => [new Date(r[0] * 1000).toISOString().replace("T", " ").slice(0, 19), ...r.slice(1), -400].join(","))];
    res.writeHead(200, { "Content-Type": "text/csv", "Content-Disposition": `attachment; filename="riwayat-nas-${q.get("range") || "24h"}.csv"` });
    return res.end(lines.join("\n") + "\n");
  }
  if (P === "/api/network") { await delay(300); return json(res, network()) }
  if (P === "/api/services") return json(res, { services: [
    { id: "samba", label: "Samba (berbagi file)", ok: services.samba, state: services.samba ? "berjalan" : "smbd: active, nmbd: inactive" },
    { id: "monitor", label: "Monitor OLED & sensor", ok: services.monitor, state: "berjalan" },
    { id: "lte", label: "Koneksi internet LTE", ok: NET !== "none", state: NET !== "none" ? "terhubung (192.168.225.32)" : "terputus (usb0)" }] });
  if ((P === "/api/service" || P === "/api/power") && M === "POST" && settings.demo) throw new HttpErr(403, "Dinonaktifkan dalam mode demo");
  if (P === "/api/nettest") { await delay(600); const up = uplink(); return json(res, up.iface ? { ok: true, dns_ms: 38, tcp_ms: up.kind === "lte" ? 64 : 12, host: "1.1.1.1", uplink: up } : { ok: false, dns_ms: null, tcp_ms: null, dns_error: "palsu", tcp_error: "Network is unreachable", uplink: up }) }
  if (P === "/api/service" && M === "POST") { const b = await body(req); await delay(900); services[b.id] = true; logEv("system", "info", "service", `Layanan ${b.id} dimulai ulang (palsu)`); console.log(`[palsu] restart layanan: ${b.id}`); return json(res, { ok: true }) }
  if (P === "/api/power" && M === "POST") { const b = await body(req); logEv("system", "warning", "power", `Perintah daya ${b.action} (palsu, tidak dijalankan)`); console.log(`[palsu] perintah daya: ${b.action} (tidak dijalankan)`); return json(res, { ok: true }) }
  if (P === "/api/settings") {
    if (M === "POST") {
      const b = await body(req);
      if (typeof b.theme === "string") settings.theme = b.theme;
      if ("wallpaper" in b) {
        if (b.wallpaper && !(/\.(jpe?g|png|gif|webp|bmp|avif)$/i.test(b.wallpaper) && fs.existsSync(resolve(b.wallpaper)))) throw new HttpErr(400, "Wallpaper harus berupa file gambar di NAS");
        settings.wallpaper = b.wallpaper || null;
      }
      if (["cover", "contain", "center"].includes(b.wpFit)) settings.wpFit = b.wpFit;
      if (["center", "top", "bottom", "left", "right"].includes(b.wpPos)) settings.wpPos = b.wpPos;
      if (typeof b.wpDim === "number") settings.wpDim = clampN(b.wpDim, 0, .8);
      if (typeof b.wpAnim === "boolean") settings.wpAnim = b.wpAnim;
      if ("demoKeep" in b) {
        if (settings.demo) throw new HttpErr(403, "Folder abadi hanya bisa diubah saat mode demo mati");
        const list = [...new Set((b.demoKeep || []).map(x => relOf(resolve(x))).filter(x => x && fs.existsSync(resolve(x)) && fs.statSync(resolve(x)).isDirectory()))];
        settings.demoKeep = list; logEv("system", "info", "settings", `Folder abadi: ${list.length ? list.map(x => "/" + x).join(", ") : "(kosong)"}`);
      }
      if ("demo" in b) {
        if (!b.demo && settings.demo && b.password !== (admin.adminPass || PASS)) throw new HttpErr(403, "Password admin salah (dev.js: --demo-pass=" + PASS + ")");
        if (settings.demo !== !!b.demo) logEv("system", "info", "settings", `Mode demo ${b.demo ? "diaktifkan" : "dimatikan"}`);
        settings.demo = !!b.demo;
      }
    }
    return json(res, { ...settings, demoForced: false });
  }

  if (P === "/api/wifi") {
    if (settings.demo) throw new HttpErr(403, "Tidak tersedia selama mode demo");
    const base = network().hotspot.clients;
    if (M !== "POST") {
      const cl = base.map(c => ({ ...c, alias: wifi.names[c.mac] || null, blocked: !!wifi.blocked[c.mac] }));
      return json(res, { iface: "wlan0", ip: "10.42.0.1", hotspot: admin.hotspot, clients: cl, backend: "nft", you: "127.0.0.1",
        blocked: Object.entries(wifi.blocked).map(([mac, v]) => ({ mac, alias: wifi.names[mac] || null, since: v.since, name: v.name, online: base.some(c => c.mac === mac) })) });
    }
    const b = await body(req), mac = String(b.mac || "").toLowerCase(), c = base.find(x => x.mac === mac) || {};
    if (!/^[0-9a-f]{2}(:[0-9a-f]{2}){5}$/.test(mac)) throw new HttpErr(400, "alamat MAC tidak valid");
    if ((b.action === "block" || b.action === "kick") && c.ip === "127.0.0.1") throw new HttpErr(409, "Ini perangkat yang sedang Anda pakai. Pakai perangkat lain untuk memutus/memblokirnya.");
    if (b.action === "rename") { if (String(b.name || "").trim()) wifi.names[mac] = String(b.name).trim().slice(0, 40); else delete wifi.names[mac] }
    else if (b.action === "block") wifi.blocked[mac] = { since: Math.floor(Date.now() / 1000), name: c.name || null };
    else if (b.action === "unblock") delete wifi.blocked[mac];
    else if (b.action !== "kick") throw new HttpErr(400, "aksi tidak dikenal");
    if (b.action !== "rename") logEv("system", "info", "wifi", `Perangkat Wi-Fi ${{ kick: "diputus", block: "diblokir", unblock: "dibuka blokirnya" }[b.action]}: ${b.label || mac} (palsu)`);
    return json(res, { ok: true });
  }
  if (P === "/api/selftest") {
    if (settings.demo) throw new HttpErr(403, "Tidak tersedia selama mode demo");
    const b = await body(req);
    if (b.test === "warning") { testWarn = Date.now() + 60000; logEv("system", "info", "test", "Pengujian: peringatan simulasi 60 detik"); return json(res, { ok: true, items: [["Hasil", "Peringatan simulasi aktif 60 detik"]], ms: 0 }) }
    if (b.test === "warning_off") { testWarn = 0; return json(res, { ok: true, items: [["Hasil", "Peringatan simulasi dihentikan"]], ms: 0 }) }
    const fn = SELFTEST[b.test]; if (!fn) throw new HttpErr(400, "uji tidak dikenal");
    const t0 = Date.now(); await sleep(b.test === "disk" ? 900 : b.test === "internet" ? 1200 : 250);
    const [ok, items] = fn(), ms = Date.now() - t0;
    logEv("system", ok ? "info" : "warning", "test", `Pengujian ${b.test}: ${ok ? "lulus" : "gagal"} (${ms} ms, palsu)`);
    return json(res, { ok, items, ms });
  }
  if (P === "/api/admin") {
    if (settings.demo) throw new HttpErr(403, "Setelan administrasi tidak tersedia selama mode demo");
    if (M !== "POST") return json(res, { hotspot: admin.hotspot, limits: LIMITS, limitDefault: LIMIT_DEFAULT, webStarted: admin.started, webUser: "admin", webPassChanged: admin.webPassChanged, adminPassChanged: !!admin.adminPass });
    const b = await body(req);
    if (b.password !== (admin.adminPass || PASS)) { logEv("system", "warning", "admin", "Password admin salah (palsu)"); throw new HttpErr(403, "Password admin salah (dev.js: --demo-pass=" + PASS + ")") }
    if (b.action === "check") return json(res, { ok: true });
    if (b.action === "restartweb") {                   // dev.js tidak bisa memulai ulang dirinya: cukup pura-pura mulai lagi 3 detik kemudian
      const old = admin.started; setTimeout(() => { admin.started = Math.floor(Date.now() / 1000) }, 3000);
      logEv("system", "info", "admin", "Antarmuka web dimulai ulang (palsu)"); return json(res, { ok: true, started: old });
    }
    if (b.action === "hotspot") {
      const ssid = String(b.ssid || "").trim(), psk = String(b.psk || "");
      if (!ssid || Buffer.byteLength(ssid) > 32) throw new HttpErr(400, "SSID harus 1–32 byte");
      if (psk && (psk.length < 8 || psk.length > 63)) throw new HttpErr(400, "Password hotspot harus 8–63 karakter ASCII (huruf, angka, simbol)");
      if (ssid === admin.hotspot.ssid && !psk) return json(res, { ok: true, changed: false });
      admin.hotspot.ssid = ssid; logEv("system", "info", "admin", `Hotspot diperbarui: SSID "${ssid}"${psk ? ", password diganti" : ""} (palsu)`);
      return json(res, { ok: true, changed: true, ssid });
    }
    if (b.action === "webpass" || b.action === "adminpass") {
      if (String(b.new || "").length < 6) throw new HttpErr(400, "Password baru minimal 6 karakter");
      if (b.action === "adminpass") admin.adminPass = b.new; else admin.webPassChanged = true;   // dev.js tidak memakai login, jadi password login hanya dicatat
      logEv("system", "info", "admin", (b.action === "webpass" ? "Password login web" : "Password admin") + " diganti (palsu)"); return json(res, { ok: true });
    }
    if (b.action === "limits") {
      if (b.limits === "default") LIMITS = JSON.parse(JSON.stringify(LIMIT_DEFAULT));
      else { const l = b.limits || {}; if (!(l.hum && l.hum[0] < l.hum[1])) throw new HttpErr(400, "Batas bawah kelembapan harus lebih kecil dari batas atas");
        LIMITS = { temp: +l.temp, hum: [+l.hum[0], +l.hum[1]], cpu_temp: +l.cpu_temp, batt: +l.batt, cell: +l.cell } }
      logEv("system", "info", "admin", "Ambang peringatan diubah (palsu)"); return json(res, { ok: true, limits: LIMITS });
    }
    throw new HttpErr(400, "aksi tidak dikenal");
  }

  // --- file (folder lokal) ---
  if (P === "/api/files") {
    const dir = resolve(q.get("path"));
    if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) throw new HttpErr(404, "folder tidak ditemukan");
    const hidden = q.get("hidden") === "1" && !settings.demo;
    const entries = fs.readdirSync(dir).filter(n => !n.startsWith(".upload-") && !(dir === SHARE && n === TRASH) && (hidden || !n.startsWith("."))).map(n => { try { return entry(path.join(dir, n), n) } catch { return null } }).filter(Boolean);
    entries.sort((a, b) => (b.dir - a.dir) || a.name.localeCompare(b.name));
    return json(res, { entries, thumbs: thumbCaps() });
  }
  if (P === "/api/thumb") {
    const f = resolve(q.get("path"));
    if (!fs.existsSync(f) || !fs.statSync(f).isFile() || !(await makeThumb(f))) throw new HttpErr(404, "thumbnail tidak tersedia");
    res.writeHead(200, { "Content-Type": "image/jpeg", "Cache-Control": "max-age=2592000" });
    return fs.createReadStream(thumbTwin(f, false)).pipe(res);
  }
  if (P === "/api/cover") {
    const f = resolve(q.get("path"));
    if (!fs.existsSync(f) || !AUDIO.test(f)) throw new HttpErr(404, "bukan file audio");
    const art = await audioArt(f, 0); if (!art) throw new HttpErr(404, "file ini tidak memiliki cover art" + (FFMPEG ? "" : " (dev.js butuh ffmpeg)"));
    res.writeHead(200, { "Content-Type": "image/jpeg", "Cache-Control": "max-age=2592000" }); return res.end(art);
  }
  if (P === "/download") {
    const f = resolve(q.get("path")); if (!fs.existsSync(f) || !fs.statSync(f).isFile()) throw new HttpErr(404, "file tidak ditemukan");
    if (q.get("inline") !== "1" && /^bytes=0-|^$/.test(req.headers.range || "")) fileLog("download", `Diunduh: ${path.basename(f)} (${human(fs.statSync(f).size)})`, relOf(f));
    return sendFile(req, res, f, q.get("inline") === "1");
  }
  if (P === "/api/upload" && M === "PUT") {
    let dir = resolve(q.get("path")); const name = q.get("name");
    if (!validName(name)) throw new HttpErr(400, "nama file tidak valid");
    if (q.get("sub")) {                                // unggah folder: buat subfolder sesuai struktur aslinya
      const parts = q.get("sub").split("/").filter(Boolean); if (!parts.every(validName)) throw new HttpErr(400, "nama folder tidak valid");
      dir = resolve([relOf(dir), ...parts].filter(Boolean).join("/")); fs.mkdirSync(dir, { recursive: true });
    }
    const dest = uniquePath(dir, name), tmp = path.join(dir, `.upload-${Date.now()}.part`);
    await new Promise((ok, no) => { const w = fs.createWriteStream(tmp); req.pipe(w); w.on("finish", ok); w.on("error", no); req.on("aborted", () => no(new Error("upload terputus"))) })
      .catch(e => { try { fs.unlinkSync(tmp) } catch {} fileLog("upload", `Gagal mengunggah ${name}: ${e.message}`, relOf(dir), "error"); throw new HttpErr(500, "Gagal mengunggah: " + e.message) });
    fs.renameSync(tmp, dest); fileLog("upload", `Diunggah: ${path.basename(dest)} (${human(fs.statSync(dest).size)})`, relOf(dest));
    makeThumb(dest).catch(() => {}); return json(res, { saved_as: path.basename(dest) });
  }
  if (P === "/api/mkdir" && M === "POST") {
    const b = await body(req), dir = resolve(b.path); let name = (b.name || "").trim();
    if (!validName(name)) throw new HttpErr(400, "Nama folder tidak valid");
    if (b.parents) {                                   // unggah folder: folder kosong bertingkat
      const parts = String(b.sub || "").split("/").filter(Boolean); if (!parts.every(validName)) throw new HttpErr(400, "nama folder tidak valid");
      fs.mkdirSync(resolve([relOf(dir), ...parts, name].filter(Boolean).join("/")), { recursive: true }); return json(res, { ok: true, name });
    }
    if (fs.existsSync(path.join(dir, name))) {
      if (!b.unique) throw new HttpErr(409, "Nama sudah dipakai");
      let n = 2; while (fs.existsSync(path.join(dir, `${name} (${n})`))) n++; name = `${name} (${n})`;
    }
    fs.mkdirSync(path.join(dir, name)); fileLog("mkdir", `Folder dibuat: ${name}`, relOf(path.join(dir, name))); return json(res, { ok: true, name });
  }
  if (P === "/api/rename" && M === "POST") {
    const b = await body(req), full = resolve(b.path), name = (b.name || "").trim();
    if (full === SHARE || !fs.existsSync(full)) throw new HttpErr(400, "Item tidak bisa diganti nama");
    if (keepLocked(full)) throw new HttpErr(403, "Folder abadi tidak bisa diubah selama mode demo");
    if (!validName(name)) throw new HttpErr(400, "Nama tidak valid");
    const target = path.join(path.dirname(full), name);
    if (target !== full && fs.existsSync(target)) throw new HttpErr(409, "Nama sudah dipakai");
    fs.renameSync(full, target); thumbsMove(full, target); fileLog("rename", `Diganti nama: ${path.basename(full)} → ${name}`, relOf(target)); return json(res, { ok: true });
  }
  if (P === "/api/delete" && M === "POST") {
    const b = await body(req), errors = [], permanent = !!b.permanent && !settings.demo; let trashed = 0;
    for (const p of b.paths || [b.path]) {
      const full = resolve(p);
      if (full === SHARE) { errors.push("Folder utama tidak boleh dihapus"); continue }
      if (!fs.existsSync(full)) { errors.push(`${path.basename(full)}: tidak ditemukan`); continue }
      if (keepLocked(full)) { errors.push(`${path.basename(full)}: folder abadi, tidak bisa dihapus selama mode demo`); continue }
      const isDir = fs.statSync(full).isDirectory();
      thumbsRemove(full, isDir);
      if (permanent) { fs.rmSync(full, { recursive: true, force: true }); fileLog("delete", `Dihapus permanen: ${isDir ? "folder " : ""}${path.basename(full)}`, relOf(full)) }
      else { trashPut(full); trashed++; fileLog("delete", `Dipindah ke tempat sampah: ${isDir ? "folder " : ""}${path.basename(full)}`, relOf(full)) }
    }
    return json(res, { ok: !errors.length, errors, trashed });
  }
  if (P === "/api/paste" && M === "POST") {
    const b = await body(req), dest = resolve(b.dest), errors = []; let done = 0;
    if (!["copy", "cut"].includes(b.mode)) throw new HttpErr(400, "mode tidak valid");
    for (const p of b.paths || []) {
      const src = resolve(p), name = path.basename(src);
      if (src === SHARE || !fs.existsSync(src)) { errors.push(`${name || "Share"}: tidak bisa diproses`); continue }
      if (b.mode === "cut" && keepLocked(src)) { errors.push(`${name}: folder abadi, tidak bisa dipindah selama mode demo`); continue }
      if (fs.statSync(src).isDirectory() && (dest === src || dest.startsWith(src + path.sep))) { errors.push(`${name}: folder tidak bisa ditempel ke dalam dirinya sendiri`); continue }
      try {
        if (b.mode === "cut") { if (path.dirname(src) !== dest) { const d = uniquePath(dest, name); fs.renameSync(src, d); thumbsMove(src, d); fileLog("move", `Dipindah: /${relOf(src)} → /${relOf(d)}`, relOf(d)) } }
        else { const d = uniquePath(dest, name); fs.cpSync(src, d, { recursive: true, preserveTimestamps: true }); thumbsCopy(src, d); fileLog("copy", `Disalin: /${relOf(src)} → /${relOf(d)}`, relOf(d)) }
        done++;
      } catch (e) { errors.push(`${name}: ${e.message}`) }
    }
    return json(res, { done, errors });
  }
  if (P === "/api/props") {
    const fulls = (q.getAll("path").length ? q.getAll("path") : [""]).map(resolve);
    for (const f of fulls) if (!fs.existsSync(f)) throw new HttpErr(404, "tidak ditemukan");
    if (fulls.length > 1) {
      let size = 0, files = 0, dirs = 0;
      for (const f of fulls) { if (fs.statSync(f).isDirectory()) { const t = treeSize(f); size += t.size; files += t.files; dirs += t.dirs + 1 } else { size += fs.statSync(f).size; files++ } }
      return json(res, { multi: true, count: fulls.length, size, files, dirs, location: "/" + relOf(path.dirname(fulls[0])) });
    }
    const f = fulls[0], st = fs.statSync(f), dir = st.isDirectory(), info = {
      multi: false, name: f === SHARE ? "Share" : path.basename(f), dir, location: "/" + (f === SHARE ? "" : relOf(path.dirname(f))),
      mtime: Math.floor(st.mtimeMs / 1000), atime: Math.floor(st.atimeMs / 1000), ctime: Math.floor(st.ctimeMs / 1000),
      mode: (dir ? "d" : "-") + "rwxr-xr-x (palsu)", owner: os.userInfo().username, group: "uji" };
    if (dir) Object.assign(info, treeSize(f)); else info.size = st.size;
    return json(res, info);
  }
  if (P === "/api/search") {
    const base = resolve(q.get("path")), term = (q.get("q") || "").trim().toLowerCase(), out = [], hidden = q.get("hidden") === "1" && !settings.demo;
    const walkDir = d => { for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      if (out.length >= 300) return; const full = path.join(d, e.name);
      if ((!hidden && e.name.startsWith(".")) || (d === SHARE && e.name === TRASH)) continue;
      if (e.name.toLowerCase().includes(term) && !e.name.startsWith(".upload-")) out.push({ ...entry(full, e.name), p: relOf(full) });
      if (e.isDirectory()) walkDir(full) } };
    if (term) walkDir(base);
    return json(res, { entries: out, limited: out.length >= 300 });
  }
  if (P === "/api/text" && M === "GET") {
    const f = resolve(q.get("path")); if (!fs.existsSync(f) || !fs.statSync(f).isFile()) throw new HttpErr(404, "file tidak ditemukan");
    const buf = await fsp.readFile(f), max = 2 * 1024 * 1024, part = buf.subarray(0, max);
    let text = part.toString("utf8"); const lossy = text.includes("\ufffd") && !buf.subarray(0, max).includes(Buffer.from("\ufffd"));
    const bom = text.startsWith("\ufeff"); if (bom) text = text.slice(1);
    return json(res, { text, bom, truncated: buf.length > max, lossy, binary: part.subarray(0, 8192).includes(0), size: buf.length, version: fileVersion(f) });
  }
  if (P === "/api/text" && M === "PUT") {
    const f = resolve(q.get("path")), name = path.basename(f);
    if (f === SHARE || !validName(name) || !fs.existsSync(path.dirname(f))) throw new HttpErr(400, "Nama atau lokasi file tidak valid");
    const exists = fs.existsSync(f);
    if (exists && !fs.statSync(f).isFile()) throw new HttpErr(409, "Sudah ada folder dengan nama itu");
    if (q.get("new") === "1" && exists) return json(res, { error: "Nama sudah dipakai", exists: true }, 409);
    const base = req.headers["x-nas-version"];
    if (exists && base && q.get("force") !== "1" && fileVersion(f) !== base) return json(res, { error: "File ini sudah diubah di tempat lain sejak dibuka.", conflict: true }, 409);
    const chunks = []; for await (const c of req) chunks.push(c);
    await fsp.writeFile(f, Buffer.concat(chunks)); fileLog("save", `${exists ? "Disimpan" : "File teks dibuat"}: ${name}`, relOf(f));
    return json(res, { ok: true, version: fileVersion(f), size: fs.statSync(f).size });
  }
  if (P.startsWith("/api/trash") && settings.demo) throw new HttpErr(403, "Tempat sampah tidak tersedia dalam mode demo");
  if (P === "/api/trash") { const items = trashItems(); return json(res, { items, days: TRASH_DAYS, size: items.reduce((a, m) => a + (m.size || 0), 0) }) }
  if (P === "/api/trash/restore" && M === "POST") {
    const ids = (await body(req)).ids || [], items = Object.fromEntries(trashItems().map(m => [m.id, m])), errors = []; let done = 0;
    for (const id of ids) {
      const m = items[id]; if (!m) { errors.push(`${id}: tidak ditemukan`); continue }
      const folder = resolve(path.dirname(m.path) === "." ? "" : path.dirname(m.path)); fs.mkdirSync(folder, { recursive: true });
      const dst = uniquePath(folder, m.name); fs.renameSync(path.join(trashRoot(), id, m.name), dst); trashDrop(id); done++;
      fileLog("restore", `Dipulihkan dari tempat sampah: ${m.name}`, relOf(dst));
    }
    return json(res, { done, errors });
  }
  if (P === "/api/trash/delete" && M === "POST") {
    const b = await body(req), items = trashItems(), ids = b.all ? items.map(m => m.id) : (b.ids || []); let done = 0;
    for (const id of ids) if (items.some(m => m.id === id)) { trashDrop(id); done++ }
    fileLog("trash", b.all ? `Tempat sampah dikosongkan (${done} item)` : `${done} item dihapus permanen dari tempat sampah`);
    return json(res, { done, errors: [] });
  }
  if (P === "/api/media") {
    const tracks = [];
    const walkDir = d => { for (const e of fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (e.name.startsWith(".")) continue; const full = path.join(d, e.name);
      if (e.isDirectory()) walkDir(full); else if (AUDIO.test(e.name)) { const st = fs.statSync(full); tracks.push({ name: e.name, p: relOf(full), size: st.size, mtime: Math.floor(st.mtimeMs / 1000) }) } } };
    walkDir(SHARE); await delay(200);
    return json(res, { tracks, limited: false });
  }
  if (P === "/download-zip") {
    const fulls = q.getAll("path").map(resolve), base = path.dirname(fulls[0]), items = [];
    const add = f => { if (fs.statSync(f).isDirectory()) { items.push({ name: path.relative(base, f).split(path.sep).join("/") + "/", data: Buffer.alloc(0) }); for (const n of fs.readdirSync(f)) add(path.join(f, n)) }
      else items.push({ name: path.relative(base, f).split(path.sep).join("/"), data: fs.readFileSync(f) }) };
    fulls.forEach(add);
    const name = (fulls.length === 1 ? path.basename(fulls[0]) : "unduhan-nas") + ".zip";
    fileLog("download", `Diunduh sebagai ZIP: ${fulls.map(f => path.basename(f)).join(", ")}`, relOf(base));
    res.writeHead(200, { "Content-Type": "application/zip", "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(name)}` });
    return res.end(makeZip(items));
  }
  throw new HttpErr(404, "tidak ditemukan: " + P);
}

http.createServer((req, res) => {
  handle(req, res).catch(e => { if (!(e instanceof HttpErr)) logEv("system", "error", "web", `${req.method} ${req.url.split("?")[0]}: ${e.message}`); if (!res.headersSent) json(res, { error: e.message }, e.code && e.code >= 400 && e.code < 600 ? e.code : 500); else res.end() });
}).listen(PORT, "0.0.0.0", () => {
  const ips = Object.values(os.networkInterfaces()).flat().filter(a => a && a.family === "IPv4" && !a.internal).map(a => a.address);
  console.log(`✔ Server uji NAS berjalan (DATA PALSU${WARN ? ", mode peringatan" : ""})`);
  console.log(`   Komputer ini : http://localhost:${PORT}`);
  for (const ip of ips) console.log(`   HP (Wi-Fi sama): http://${ip}:${PORT}`);
  console.log(`   Folder file  : ${SHARE}`);
  console.log(`   Internet     : ${NET} (ubah dengan --net=lte|eth|none) · password demo: ${PASS}`);
  console.log(`   Sumber       : ${SRC}  (simpan file → halaman dimuat ulang otomatis)`);
});