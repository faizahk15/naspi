/* =====================================================================
   NasPI — antarmuka web (app.js)

   PANDUAN SINGKAT UNTUK DEVELOPER
   ---------------------------------------------------------------------
   1. Bagian "KONFIGURASI" di bawah ini berisi data yang paling sering diubah:
        ICONS        ikon (Bootstrap Icons + emoji cadangan)
        FILE_TYPES   jenis file: ikon, label, dibuka dengan aplikasi apa, thumbnail
        DESKTOP      ikon di desktop: urutan, sisi layar, arah susunan
        APP_MENU     isi & urutan menu "Aplikasi" (tombol kotak-kotak di taskbar)
        START_MENU   isi menu Start (logo matahari di kiri bawah)
   2. Membuat aplikasi baru cukup dengan App.define({...}). Contoh paling kecil:

        App.define({
          id: "catatan", title: "Catatan", icon: "doc", color: "var(--mint)",
          win: { x: 120, y: 60, w: 480, h: 360 },          // posisi & ukuran awal
          build(win) {                                      // isi jendela (dibuat sekali)
            return el("div", { className: "app-pad", textContent: "Halo!" });
          },
          onShow(win) { },                                  // dipanggil setiap jendela tampil
        });

      lalu tambahkan "catatan" ke DESKTOP.items dan/atau APP_MENU.
      Pilihan lain App.define:
        single:false   boleh banyak jendela (seperti Pengelola File / Pratinjau / Editor)
        el:"app-x"     pakai elemen <div id="app-x"> yang sudah ada di index.html
        template:"tpl" gandakan <template id="tpl"> untuk setiap jendela baru
        create(win,args)  dipanggil saat jendela multi dibuat; hasilnya disimpan di win.inst
        find(win,args)    jendela mana yang dipakai ulang (mis. file yang sama sudah terbuka)
        onKey(e,win)      tombol keyboard saat jendela ini aktif
        beforeClose(win)  kembalikan false (atau Promise false) untuk membatalkan penutupan
        onClose(win), onHide(win), session(win) (simpan keadaan saat halaman dimuat ulang)
   3. Fungsi bantu umum: el(), I() (ikon), api()/post(), uiAlert/uiConfirm/uiPrompt,
      showMenu() + mi() (menu konteks), chooser() (pilih file/folder di NAS).
   ===================================================================== */

/* =====================================================================
   1. KONFIGURASI
   ===================================================================== */

// Ikon: [nama Bootstrap Icons, cadangan emoji]. Bootstrap Icons diambil dari CDN;
// kalau tidak ada internet, emoji yang tampil.
const ICONS = {
 desktop:["display","🖥"], status:["speedometer2","📊"], files:["folder2-open","🗂️"], history:["graph-up","📈"], network:["reception-4","📶"],
 control:["sliders","🎛️"], preview:["eye","👁️"], theme:["palette","🎨"], apps:["grid-3x3-gap-fill","▦"],
 editor:["file-earmark-text","📝"], logs:["journal-text","📜"], music:["music-note-beamed","🎵"], trashapp:["trash3","🗑"],
 restore:["arrow-counterclockwise","↶"], keep:["shield-lock","🛡"], album:["collection-play","💿"], playall:["play-circle","▶"],
 up:["arrow-up","⬆"], newfolder:["folder-plus","＋"], newfile:["file-earmark-plus","＋"], upload:["upload","⤒"], download:["download","⤓"], uploaddir:["folder-symlink-fill","📂"],
 cut:["scissors","✂"], copy:["copy","⧉"], paste:["clipboard","📋"], rename:["pencil","✎"], trash:["trash","🗑"], info:["info-circle","ⓘ"],
 v_icons:["grid-3x3-gap","▦"], v_list:["list-ul","☰"], v_details:["table","▤"], sortup:["sort-up","↑"], sortdown:["sort-down","↓"],
 hidden:["eye-slash","◌"], shown:["eye","◉"], newwin:["window-plus","⧉"], window:["window","▢"],
 prev:["chevron-left","◀"], next:["chevron-right","▶"], newtab:["box-arrow-up-right","↗"], reboot:["arrow-clockwise","↻"], power:["power","⏻"],
 close:["x-lg","✕"], m_info:["info-circle-fill","ℹ️"], m_warn:["exclamation-triangle-fill","⚠️"], m_ask:["question-circle-fill","❓"], m_edit:["pencil-square","✎"],
 batt:["battery-full","🔋"], charge:["battery-charging","⚡"], temp:["thermometer-half","🌡"], warn:["exclamation-triangle-fill","⚠"],
 ok:["check-circle-fill","✔"], bad:["x-circle-fill","✖"], wait:["hourglass-split","⏳"], stop:["stop-circle","⏹"],
 folder:["folder-fill","📁"], image:["file-earmark-image","🖼️"], video:["file-earmark-play","🎬"], audio:["file-earmark-music","🎵"],
 pdf:["file-earmark-pdf","📕"], doc:["file-earmark-richtext","📄"], text:["file-earmark-text","📝"], sheet:["file-earmark-spreadsheet","📊"],
 slides:["file-earmark-slides","📽️"], archive:["file-earmark-zip","🗜️"], code:["file-earmark-code","📜"], disk:["disc","💿"], file:["file-earmark","📄"],
 play:["play-fill","▶"], pause:["pause-fill","⏸"], back10:["skip-backward-fill","⏪"], fwd10:["skip-forward-fill","⏩"], mute:["volume-mute-fill","🔇"],
 vol1:["volume-down-fill","🔉"], vol2:["volume-up-fill","🔊"], loop:["repeat","🔁"], fullscreen:["fullscreen","⛶"], zoomin:["zoom-in","＋"], zoomout:["zoom-out","−"],
 wallpaper:["card-image","🖼️"], shuffle:["shuffle","🔀"], repeat1:["repeat-1","🔂"], prevtrack:["skip-start-fill","⏮"], nexttrack:["skip-end-fill","⏭"],
 openfolder:["folder2-open","📂"], locate:["folder-symlink","📍"], selectall:["check2-all","☑"], reload:["arrow-repeat","⟳"],
 save:["floppy","💾"], saveas:["floppy2","💾"], search:["search","🔍"], replace:["arrow-left-right","⇄"], wrap:["text-wrap","↩"],
 ethernet:["ethernet","🔌"], lte:["broadcast-pin","📡"], wifi:["wifi","📶"], globe:["globe2","🌐"], demo:["easel","🎓"], lock:["lock-fill","🔒"],
 key:["key-fill","🔑"], shield:["shield-lock-fill","🛡"], sliders:["sliders","🎚"], hotspot:["router","📶"],
 test:["clipboard2-check","✔"], block:["slash-circle","⛔"], kick:["box-arrow-right","⏏"], phone:["phone","📱"],
 pencil:["pencil","✎"], unlock:["unlock-fill","🔓"], cloud:["globe2","🌐"], gear:["gear-fill","⚙"],
};

// Jenis file. Urutan menentukan prioritas pencocokan ekstensi.
//   open  : aplikasi yang dipakai saat file dibuka (dobel klik)  — "preview", "music" atau "editor"
//   view  : ekstensi yang bisa diputar/ditampilkan browser (selain itu: hanya unduh)
//   thumb : jenis thumbnail yang dibuat server ("img" butuh Pillow, "video" butuh ffmpeg, "audio" = cover art bawaan lagu)
const FILE_TYPES = [
 {id:"image",   label:"Gambar",      icon:"image",   open:"preview", thumb:"img",
  ext:"jpg jpeg png gif bmp webp avif svg heic heif tif tiff", view:"jpg jpeg png gif bmp webp avif svg"},
 {id:"video",   label:"Video",       icon:"video",   open:"preview", thumb:"video",
  ext:"mp4 m4v mkv avi mov webm wmv flv 3gp ogv ts", view:"mp4 m4v webm mov ogv"},
 {id:"audio",   label:"Audio",       icon:"audio",   open:"music",   thumb:"audio", ext:"mp3 wav flac aac ogg oga m4a opus", view:"mp3 wav flac aac ogg oga m4a opus"},
 {id:"pdf",     label:"PDF",         icon:"pdf",     open:"preview", ext:"pdf", view:"pdf"},
 {id:"text",    label:"Teks",        icon:"text",    open:"editor",  ext:"txt md markdown log ini conf cfg toml env srt vtt nfo csv tsv properties gitignore"},
 {id:"code",    label:"Kode",        icon:"code",    open:"editor",
  ext:"py js mjs cjs ts json html htm css scss c cpp h hpp java sh bash ino xml yml yaml service sql php rb go rs lua bat ps1 kt swift"},
 {id:"doc",     label:"Dokumen",     icon:"doc",     open:"preview", ext:"doc docx odt rtf"},
 {id:"sheet",   label:"Spreadsheet", icon:"sheet",   open:"preview", ext:"xls xlsx ods"},
 {id:"slides",  label:"Presentasi",  icon:"slides",  open:"preview", ext:"ppt pptx odp"},
 {id:"archive", label:"Arsip",       icon:"archive", open:"preview", ext:"zip rar 7z tar gz tgz xz bz2"},
 {id:"disk",    label:"Image disk",  icon:"disk",    open:"preview", ext:"iso img"},
];

// Ikon desktop.
//   items : {app, label?, icon?, color?, args?}  — args diteruskan ke aplikasi,
//           mis. {app:"files", label:"Media", icon:"folder", args:{path:"Media"}} membuka folder Media.
//           "|" = sel kosong pemisah (memulai kolom/baris baru).
//   side  : "right" | "left"        flow : "column" (ke bawah dulu) | "row" (ke samping dulu)
// Ikon disusun dengan CSS grid, jadi ikon yang tidak muat otomatis pindah ke kolom berikutnya.
// Aplikasi yang punya hidden() (mis. Tempat Sampah saat mode demo) otomatis disembunyikan.
const DESKTOP = {
 side: "right",
 flow: "column",
 items: [
  {app:"status"}, {app:"files"}, {app:"music"}, {app:"preview"}, {app:"editor"},
  {app:"history"}, {app:"network"}, {app:"logs"}, {app:"trash"}, {app:"control"}, {app:"theme"},
 ],
};

// Menu "Aplikasi" (taskbar). Aplikasi yang tidak tercantum tetap bisa dibuka lewat kode.
const APP_MENU = ["status", "files", "music", "preview", "editor", "history", "network", "logs", "trash", "control", "theme"];

// Menu Start. Tiap bagian: {title?, items: () => [mi(...), ...], desktop?: hanya di layar lebar,
// nodemo?: disembunyikan dalam mode demo}. mi(ikon, label, aksi, {key, enabled, danger}).
const START_MENU = [
 {title: "Jendela terbuka", empty: "Belum ada jendela",
  items: () => WM.list().filter(w => w.open).map(w => mi(w.icon, w.title, () => w.show(), {key: w === WM.active && w.visible ? "aktif" : ""}))},
 {items: () => [
   ...(WM.mobile ? [] : [mi("v_icons", "Atur ulang posisi jendela", () => WM.reset())]),
   ...(WM.active && WM.active.open ? [mi("close", "Tutup jendela ini", () => WM.active.close())] : []),
   ...(WM.list("preview").length ? [mi("trash", "Tutup semua pratinjau", () => WM.list("preview").forEach(w => w.close()))] : []),
   mi("reload", "Muat ulang halaman", () => location.reload())]},
 {title: "Daya NAS", nodemo: true, items: () => [
   mi("reboot", "Mulai ulang NAS…", () => power("reboot")),
   mi("power", "Matikan NAS…", () => power("shutdown"), {danger: true})]},
];

/* =====================================================================
   2. FUNGSI BANTU UMUM
   ===================================================================== */
const $ = id => document.getElementById(id);
const H = {"X-NAS-Request": "1"};                 // header wajib untuk POST/PUT (pencegah CSRF)
const coarse = matchMedia("(pointer: coarse)").matches;
const TB = 52;                                    // tinggi taskbar (px)
const SVG = {
 min:'<svg viewBox="0 0 12 12" width="12" height="12"><path d="M1 6.5h10" stroke="currentColor" stroke-width="1.6"/></svg>',
 max:'<svg viewBox="0 0 12 12" width="12" height="12" fill="none"><rect x="1.5" y="1.5" width="9" height="9" stroke="currentColor" stroke-width="1.6"/></svg>',
 close:'<svg viewBox="0 0 12 12" width="12" height="12"><path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" stroke-width="1.6"/></svg>',
 split:'<svg viewBox="0 0 12 12" width="12" height="12" fill="none"><rect x="1" y="2" width="10" height="8" stroke="currentColor" stroke-width="1.4"/><path d="M6 2v8" stroke="currentColor" stroke-width="1.4"/></svg>'};

/** el("div", {className:"x", onclick}, anak1, anak2, …) — anak null/undefined dilewati */
function el(tag, props = {}, ...kids) {
 const e = document.createElement(tag); Object.assign(e, props);
 for (const k of kids.flat()) if (k != null && k !== false) e.append(k);
 return e;
}
/** Simpan/baca localStorage (JSON). store(k) = baca, store(k, v) = simpan */
function store(k, v) { try { if (v === undefined) return JSON.parse(localStorage.getItem(k)); localStorage.setItem(k, JSON.stringify(v)) } catch (_) { return null } }
function bytes(n) { if (n == null) return "–"; const u = ["B","KB","MB","GB","TB"]; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++ } return n.toFixed(i ? 1 : 0) + " " + u[i] }
function dur(s) { const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + " hari " : "") + h + " jam " + m + " mnt" }
function date(t) { return new Date(t * 1000).toLocaleString("id-ID", {dateStyle: "medium", timeStyle: "short"}) }
function join(a, b) { return a ? a + "/" + b : b }
function parentOf(p) { const i = p.lastIndexOf("/"); return i < 0 ? "" : p.slice(0, i) }
function baseName(p) { return p ? p.slice(p.lastIndexOf("/") + 1) : "Share" }
function ext(n) { const i = n.lastIndexOf("."); return i > 0 ? n.slice(i + 1).toLowerCase() : "" }
const enc = encodeURIComponent;
const sleep = ms => new Promise(r => setTimeout(r, ms));
/** Animasi kecil lewat Web Animations API. Dilewati bila pengguna memilih "kurangi gerakan". */
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const EASE = "cubic-bezier(.2,.8,.2,1)";
function anim(node, frames, opt = {}) {
 if (REDUCED || !node || !node.animate) return Promise.resolve();
 return node.animate(frames, {duration: 180, easing: EASE, ...opt}).finished.catch(() => {});
}

/* ---------- jenis file ---------- */
for (const t of FILE_TYPES) { t.extSet = new Set(t.ext.split(/\s+/)); t.viewSet = new Set((t.view || "").split(/\s+/).filter(Boolean)) }
let THUMBS = {img: false, video: false, audio: false};          // kemampuan thumbnail server (dari /api/files)
/** Objek jenis file dari FILE_TYPES (atau jenis umum "file") */
function typeOf(f) {
 if (f.dir) return {id: "folder", label: "Folder", icon: "folder"};
 const e = ext(f.name);
 return FILE_TYPES.find(t => t.extSet.has(e)) || {id: "file", icon: "file", label: e ? "Berkas " + e.toUpperCase() : "Berkas", open: e ? "preview" : "editor"};
}
/** [ikon, label] — dipakai di daftar file & properti */
function kind(f) { const t = typeOf(f), e = ext(f.name); return [t.icon, t.id === "folder" || t.id === "file" ? t.label : t.label + " (" + e.toUpperCase() + ")"] }
/** Cara pratinjau: "img" | "video" | "audio" | "pdf" | null */
function pvType(f) { const t = typeOf(f); if (!t.viewSet || !t.viewSet.has(ext(f.name))) return null; return t.id === "image" ? "img" : t.id }
function canThumb(f) { const t = typeOf(f); return !!t.thumb && THUMBS[t.thumb] }
function thumbUrl(f) { return "/api/thumb?path=" + enc(f.p) + "&v=" + f.mtime }
function coverUrl(t) { return "/api/cover?path=" + enc(t.p) + "&v=" + (t.mtime || 0) }
/** Gambar kecil yang hanya tampil bila berhasil dimuat (cover art lagu); gagal = elemen dibuang, ikon di bawahnya tetap terlihat. */
function artImg(src, cls) { const im = el("img", {className: cls, loading: "lazy", decoding: "async", alt: "", draggable: false, src});
 im.onload = () => im.classList.add("ok"); im.onerror = () => im.remove(); return im }
function fileUrl(p, inline) { return "/download?" + (inline ? "inline=1&" : "") + "path=" + enc(p) }
function trigger(href) { const a = el("a", {href}); document.body.append(a); a.click(); a.remove() }
/** Buka file dengan aplikasi yang sesuai jenisnya. list = daftar saudara untuk tombol ◀ ▶ */
function openFile(f, list) {
 if (f.dir) return App.launch("files", {path: f.p});
 const how = typeOf(f).open;
 if (how === "editor") return App.launch("editor", {file: f});
 if (how === "music") return App.launch("music", {file: f, list});
 return App.launch("preview", {file: f, list});
}

/* ---------- jaringan ---------- */
async function api(url, opt) {
 const r = await fetch(url, opt); const j = await r.json().catch(() => ({}));
 if (!r.ok) { const e = new Error(j.error || ("HTTP " + r.status)); e.status = r.status; e.data = j; throw e }
 return j;
}
function post(url, body) { return api(url, {method: "POST", headers: {...H, "Content-Type": "application/json"}, body: JSON.stringify(body)}) }

/* =====================================================================
   3. IKON
   ===================================================================== */
/** I("folder") → <span class="ico"> berisi ikon Bootstrap + emoji cadangan */
function I(k, cls = "") {
 const [b, e] = ICONS[k] || ICONS.file;
 const s = document.createElement("span"); s.className = "ico " + cls;
 const i = document.createElement("i"); i.className = "bi bi-" + b;
 const m = document.createElement("span"); m.className = "em"; m.textContent = e;
 s.append(i, m); return s;
}
/** Ganti semua <i data-ic="nama"> di dalam root dengan ikon */
function fillIcons(root = document) {
 root.querySelectorAll("[data-ic]").forEach(x => {
  if (x.tagName === "I") x.replaceWith(I(x.dataset.ic)); else { x.replaceChildren(I(x.dataset.ic)); x.removeAttribute("data-ic") } });
}
function loadBootstrapIcons() {
 const urls = ["https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css",
               "https://cdnjs.cloudflare.com/ajax/libs/bootstrap-icons/1.11.3/font/bootstrap-icons.min.css"];
 const tryUrl = k => {
  if (k >= urls.length) return;                                   // semua gagal: tetap emoji
  const l = document.createElement("link"); l.rel = "stylesheet"; l.href = urls[k];
  l.onerror = () => { l.remove(); tryUrl(k + 1) };
  l.onload = () => document.fonts.load('16px "bootstrap-icons"').then(f => { if (f.length) document.body.classList.add("bi-ok"); else { l.remove(); tryUrl(k + 1) } }).catch(() => { l.remove(); tryUrl(k + 1) });
  document.head.append(l);
 };
 tryUrl(0);
}
/** label menu dengan ikon */
function ML(k, text) { const s = document.createElement("span"); s.className = "ml"; s.append(I(k), text); return s }

/* =====================================================================
   4. DIALOG & MENU KONTEKS
   ===================================================================== */
let modalOpen = 0;
/** Dialog bergaya jendela. body boleh berupa fungsi (close) => node untuk menutup dari dalam. */
function modal({title, icon = "m_info", color = "var(--peach)", body, buttons = [], init, wide = false}) {
 return new Promise(res => {
  modalOpen++; hideMenu();
  const ov = el("div", {className: "overlay"});
  const key = e => {
   if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(null) }
   else if (e.key === "Enter" && primary && e.target.tagName !== "BUTTON") { e.preventDefault(); e.stopPropagation(); primary.click() } };
  let closed = false;
  const done = v => { if (closed) return; closed = true; ov.remove(); modalOpen--; document.removeEventListener("keydown", key, true); res(v) };
  const x = el("div", {className: "wbtn close", innerHTML: SVG.close, title: "Tutup"}); x.onclick = () => done(null);
  const foot = el("div", {className: "mfoot"}); let primary = null;
  for (const b of buttons) {
   const btn = el("button", {className: "btn" + (b.primary ? "" : " soft") + (b.danger ? " danger" : ""), textContent: b.label});
   btn.onclick = async () => { const v = typeof b.value === "function" ? await b.value() : b.value; if (v !== undefined) done(v) };
   foot.append(btn); if (b.primary) primary = btn }
  const content = typeof body === "function" ? body(done) : body;
  const w = el("div", {className: "window modal active" + (wide ? " wide" : "")},
   el("div", {className: "window-header"}, I(icon, "wicon"), el("p", {className: "wtitle", textContent: title}), el("div", {className: "window-buttons"}, x)),
   el("div", {className: "window-body"}, el("div", {className: "mbody"}, content), buttons.length ? foot : null));
  w.style.setProperty("--wa", color);
  ov.append(w); document.body.append(ov);
  ov.onpointerdown = e => { if (e.target === ov) done(null) };
  document.addEventListener("keydown", key, true);
  (init || (() => primary && primary.focus()))();
 });
}
const uiAlert = (msg, title = "Info") => modal({title, icon: "m_info", color: "var(--dusk)", body: el("p", {className: "pre", textContent: msg}), buttons: [{label: "OK", value: true, primary: true}]});
const uiConfirm = (msg, {title = "Konfirmasi", ok = "Ya", danger = false} = {}) => modal({title, icon: danger ? "m_warn" : "m_ask", color: danger ? "var(--rose)" : "var(--peach)",
 body: el("p", {className: "pre", textContent: msg}), buttons: [{label: "Batal", value: false}, {label: ok, value: true, primary: true, danger}]});
/** Minta teks. Bila nilai awal punya ekstensi, hanya nama depannya yang terpilih. */
function uiPrompt(msg, def = "", title = "Masukkan nama", {type = "text", icon = "m_edit"} = {}) {
 const inp = el("input", {type, value: def, className: "inp"});
 return modal({title, icon, color: "var(--mauve)", body: el("div", {}, el("p", {className: "pre", textContent: msg}), inp),
  buttons: [{label: "Batal", value: null}, {label: "OK", value: () => (type === "password" ? inp.value : inp.value.trim()) || null, primary: true}],
  init: () => { inp.focus(); const d = def.lastIndexOf("."); if (type === "text") inp.setSelectionRange(0, d > 0 ? d : def.length) }});
}
/** Formulir beberapa isian dalam dialog.
 *  fields: [{key, label, type, value, placeholder, hint, min, max, step, half}]
 *  submit(values) dijalankan saat OK; bila melempar Error, pesannya tampil di dialog dan dialog tetap terbuka.
 *  extra: [{label, run(inputs)}] tombol tambahan (mis. isi nilai bawaan). Hasil: nilai submit, atau null bila batal. */
function uiForm({title, icon = "m_edit", color = "var(--mauve)", intro = "", fields, submit, ok = "Simpan", extra = []}) {
 const inp = {}, err = el("p", {className: "ferr", hidden: true});
 const grid = el("div", {className: "fgrid"}, ...fields.map(f => {
  if (f.sep) return el("div", {className: "fsep", textContent: f.sep});
  const i = inp[f.key] = el("input", {className: "inp", type: f.type || "text", value: f.value ?? "", placeholder: f.placeholder || "", autocomplete: f.type === "password" ? "new-password" : "off"});
  for (const k of ["min", "max", "step", "maxLength"]) if (f[k] != null) i[k] = f[k];
  return el("label", {className: "fl" + (f.half ? " half" : "")}, el("span", {textContent: f.label}), i, f.hint ? el("small", {textContent: f.hint}) : null) }));
 const xb = extra.map(x => { const b = el("button", {className: "btn soft", type: "button", textContent: x.label}); b.onclick = () => x.run(inp); return b });
 return modal({title, icon, color, wide: true,
  body: el("div", {className: "uiform"}, intro ? el("p", {className: "pre", textContent: intro}) : null, grid, xb.length ? el("div", {className: "fextra"}, ...xb) : null, err),
  buttons: [{label: "Batal", value: null}, {label: ok, primary: true, value: async () => {
   const v = {}; for (const k in inp) v[k] = inp[k].type === "password" ? inp[k].value : inp[k].value.trim();
   err.hidden = true;
   try { return (await submit(v)) ?? true } catch (e) { err.textContent = e.message; err.hidden = false; return undefined } }}],
  init: () => { const f = Object.values(inp)[0]; if (f) f.focus() }});
}
/* ---------- Setelan mouse (per perangkat): seret untuk menggulir, klik sekali untuk membuka ---------- */
const Pointer = {
 dragScroll: !!store("nas_dragscroll"),
 oneClick: !!store("nas_oneclick"),
 set(k, v) { this[k] = v; store(k === "dragScroll" ? "nas_dragscroll" : "nas_oneclick", v); document.body.classList.toggle("dragscroll", this.dragScroll);
  if (k === "dragScroll") FileManager.each(f => f.render()) },
};
/** Seret dengan mouse di area yang bisa digulir = menggulir (seperti layar sentuh), dengan efek meluncur saat dilepas.
 *  Tidak aktif pada tombol, isian, item yang bisa diseret, judul jendela, slider, dan pratinjau gambar. */
(() => {
 const SKIP = "input, textarea, select, button, a, label, [contenteditable], [draggable=true], .window-header, .wbtn, .zoomwrap, .lasso, canvas, video, audio, .ctl-tabs";
 const scrollable = n => {
  for (; n && n !== document.body; n = n.parentElement) {
   const cs = getComputedStyle(n), oy = /(auto|scroll)/.test(cs.overflowY) && n.scrollHeight > n.clientHeight + 1,
         ox = /(auto|scroll)/.test(cs.overflowX) && n.scrollWidth > n.clientWidth + 1;
   if (oy || ox) return n;
  }
  return null;
 };
 let S = null, glide = 0, L = null;
 const eatClick = () => { const eat = ev => { ev.stopPropagation(); ev.preventDefault() };
  window.addEventListener("click", eat, {capture: true, once: true}); setTimeout(() => window.removeEventListener("click", eat, true), 60) };
 document.addEventListener("pointerdown", e => {
  cancelAnimationFrame(glide);
  if (!Pointer.dragScroll || e.pointerType !== "mouse" || e.button !== 0) return;
  /* tekan lama tanpa bergeser = klik kanan (layar sentuh yang terbaca sebagai mouse tidak punya klik kanan) */
  if (!(e.ctrlKey || e.shiftKey || e.metaKey) && !e.target.closest("input, textarea, select, [contenteditable], .window-header, .zoomwrap, canvas, video")) {
   const t = e.target, x = e.clientX, y = e.clientY;
   L = {x, y, id: e.pointerId, fired: false, timer: setTimeout(() => {
    L.fired = true; if (S) S = null; if (navigator.vibrate) navigator.vibrate(12);
    t.dispatchEvent(new MouseEvent("contextmenu", {bubbles: true, cancelable: true, clientX: x, clientY: y, button: 2}));
   }, 550)};
  }
  if (e.defaultPrevented || e.target.closest(SKIP)) return;
  const box = scrollable(e.target); if (!box) return;
  S = {box, x0: e.clientX, y0: e.clientY, l0: box.scrollLeft, t0: box.scrollTop, on: false, id: e.pointerId, vx: 0, vy: 0, lx: e.clientX, ly: e.clientY, lt: performance.now()};
 });
 document.addEventListener("pointermove", e => {
  if (L && e.pointerId === L.id && !L.fired && Math.hypot(e.clientX - L.x, e.clientY - L.y) > 6) { clearTimeout(L.timer); L = null }
  if (!S || e.pointerId !== S.id) return;
  const dx = e.clientX - S.x0, dy = e.clientY - S.y0;
  if (!S.on) {
   if (Math.hypot(dx, dy) < 6) return;           // gerakan kecil = tetap klik biasa
   S.on = true; document.body.classList.add("dragscrolling"); getSelection().removeAllRanges();
   try { S.box.setPointerCapture(S.id) } catch (_) {}
  }
  e.preventDefault();
  S.box.scrollLeft = S.l0 - dx; S.box.scrollTop = S.t0 - dy;
  const now = performance.now(), dt = Math.max(1, now - S.lt);
  S.vx = .8 * S.vx + .2 * (e.clientX - S.lx) / dt; S.vy = .8 * S.vy + .2 * (e.clientY - S.ly) / dt;
  S.lx = e.clientX; S.ly = e.clientY; S.lt = now;
 });
 const end = e => {
  if (L && e.pointerId === L.id) { clearTimeout(L.timer); if (L.fired) eatClick(); L = null }
  if (!S || (e && e.pointerId !== S.id)) return;
  const s = S; S = null;
  if (!s.on) return;
  document.body.classList.remove("dragscrolling");
  eatClick();                                      // klik yang menyusul setelah menyeret tidak boleh membuka/memilih apa pun
  if (REDUCED || performance.now() - s.lt > 80) return;   // berhenti dulu sebelum dilepas = tanpa meluncur
  let vx = s.vx * 16, vy = s.vy * 16;
  const step = () => {
   s.box.scrollLeft -= vx; s.box.scrollTop -= vy; vx *= .94; vy *= .94;
   if (Math.abs(vx) + Math.abs(vy) > .4) glide = requestAnimationFrame(step);
  };
  glide = requestAnimationFrame(step);
 };
 document.addEventListener("pointerup", end); document.addEventListener("pointercancel", end);
 document.addEventListener("wheel", () => cancelAnimationFrame(glide), {passive: true});
 document.body.classList.toggle("dragscroll", Pointer.dragScroll);
})();

function report(res) { if (res && res.errors && res.errors.length) uiAlert("• " + res.errors.join("\n• "), "Sebagian gagal") }

/** Item menu: mi(ikon, label, aksi, {key, enabled, danger}) */
function mi(icon, label, run, opt = {}) { return {icon, label, run, ...opt} }
/** Tampilkan menu konteks. items: mi(...) | "-" (garis) | "#Judul".
 *  Di HP (layar sentuh) menu tampil sebagai lembar aksi dari bawah layar; title = judul lembar. */
function showMenu(x, y, items, {anchorBottom = false, title = ""} = {}) {
 const m = $("menu"); m.replaceChildren();
 const sheet = WM.mobile || coarse;
 m.classList.toggle("sheet", sheet);
 if (sheet && title) m.append(el("div", {className: "shead", textContent: title}));
 for (const it of items) {
  if (!it) continue;
  if (it === "-") { if (m.lastChild && m.lastChild.tagName !== "HR") m.append(el("hr")); continue }
  if (typeof it === "string" && it[0] === "#") { m.append(el("div", {className: "mh", textContent: it.slice(1)})); continue }
  const {icon, label, run, key = "", enabled = true, danger = false} = it;
  const b = el("button", {disabled: !enabled, className: danger ? "danger" : ""}, icon ? ML(icon, label) : el("span", {textContent: label}), el("kbd", {textContent: coarse ? "" : key}));
  b.onclick = e => { e.stopPropagation(); hideMenu(); run() }; m.append(b);
 }
 if (m.lastChild && m.lastChild.tagName === "HR") m.lastChild.remove();
 m.style.display = "block";
 if (sheet) { m.style.left = m.style.top = ""; return }
 const r = m.getBoundingClientRect();
 const left = Math.max(4, Math.min(x, innerWidth - r.width - 4)), top = anchorBottom ? innerHeight - TB - r.height - 6 : Math.max(4, Math.min(y, innerHeight - TB - r.height - 4));
 m.style.left = left + "px"; m.style.top = top + "px";
 m.style.transformOrigin = `${x - left}px ${anchorBottom ? r.height : y - top}px`;
}
function hideMenu() { $("menu").style.display = "none" }

/** Pilih file/folder di NAS.
 *  mode "image"  : klik gambar → path gambar
 *  mode "media"  : klik gambar/video/PDF → {file, list}
 *  mode "folder" : jelajahi lalu tekan "Pilih folder ini" → path folder */
function chooser({title = "Pilih", mode = "image", start = ""} = {}) {
 const crumbs = el("div", {className: "crumbs"}), box = el("div", {className: "chooser"});
 let path = start;
 return modal({title, icon: mode === "folder" ? "folder" : "image", color: "var(--mint)", wide: true,
  body: close => {
   const go = async p => {
    path = p; const parts = p ? p.split("/") : [];
    crumbs.replaceChildren(el("a", {textContent: "Share", onclick: () => go("")}), ...parts.flatMap((x, i) => [" / ", el("a", {textContent: x, onclick: () => go(parts.slice(0, i + 1).join("/"))})]));
    box.replaceChildren(el("div", {className: "empty", textContent: "Memuat…"}));
    try {
     const {entries} = await api("/api/files?path=" + enc(p));
     const ok = f => mode === "image" ? pvType(f) === "img" : mode === "media" ? ["img", "video", "pdf"].includes(pvType(f)) : false;
     const rows = entries.map(f => ({...f, p: join(p, f.name)})).filter(f => f.dir || ok(f))
      .sort((a, b) => (b.dir - a.dir) || a.name.localeCompare(b.name, "id", {numeric: true}));
     box.replaceChildren(...(rows.length ? rows.map(f => {
      const [ik] = kind(f);
      const r = el("div", {className: "item"}, el("span", {className: "ic"}, I(ik, "k-" + ik)), el("span", {className: "nm", textContent: f.name}));
      r.onclick = () => f.dir ? go(f.p) : close(mode === "media" ? {file: f, list: rows.filter(x => !x.dir)} : f.p); return r })
      : [el("div", {className: "empty", textContent: mode === "folder" ? "Tidak ada subfolder." : "Tidak ada file yang bisa dibuka di folder ini."})]));
    } catch (e) { box.replaceChildren(el("div", {className: "empty", textContent: "Gagal: " + e.message})) }
   };
   go(start).catch(() => go(""));
   return el("div", {}, crumbs, box);
  },
  buttons: mode === "folder" ? [{label: "Batal", value: null}, {label: "Pilih folder ini", value: () => path, primary: true}] : [{label: "Batal", value: null}]});
}

/* =====================================================================
   5. APLIKASI & JENDELA
   ===================================================================== */
/** Registry aplikasi. Lihat panduan di bagian atas file. */
const App = {
 defs: {},
 define(d) {
  const def = {single: true, color: "var(--amber)", icon: "window", noscroll: false, win: {}, ...d};
  def.short = def.short || def.title;
  def.win = {x: 120, y: 50, w: 640, h: 520, ...def.win};
  this.defs[def.id] = def;
  return def;
 },
 get(id) { return this.defs[id] },
 /** Buka aplikasi. Aplikasi tunggal: tampilkan jendelanya.
  *  Aplikasi multi-jendela: pakai jendela yang cocok (def.find), atau jendela terakhir
  *  bila def.reuse(args) mengizinkan, atau buat jendela baru. args.newWindow memaksa jendela baru. */
 launch(id, args = {}) {
  const def = this.defs[id]; if (!def) return null;
  hideMenu(); hideAppMenu();
  if (def.hidden && def.hidden()) { uiAlert(def.hiddenMsg || "Aplikasi ini sedang tidak tersedia.", def.title); return null }
  if (def.single) { const w = WM.get(id); w.show(); if (def.onLaunch) def.onLaunch(w, args); return w }
  if (!args.newWindow) {
   const mine = WM.list(id).sort((a, b) => b.lastFocus - a.lastFocus);
   const w = (def.find && mine.find(x => def.find(x, args))) || (def.reuse && def.reuse(args) ? mine[0] : null);
   if (w) { w.show(); if (def.onLaunch) def.onLaunch(w, args); return w }
  }
  return WM.create(def, args);
 },
};

/** Satu jendela. Posisi/ukuran ada di x, y, w, h; keadaan di open, min, max. */
class Win {
 constructor(def, id, st, content) {
  Object.assign(this, {x: 80, y: 40, w: 640, h: 500, open: false, min: false, max: false, snap: null}, st);
  this.def = def; this.id = id; this.inst = null; this.lastFocus = 0;
  this.title = def.title; this.short = def.short; this.icon = def.icon;
  const btns = el("div", {className: "window-buttons"});
  for (const [k, fn, t] of [["split", () => WM.toggleSplit(), "Bagi layar / satu layar"], ["min", () => this.minimize(), "Minimalkan"], ["max", () => this.toggleMax(), "Maksimalkan"], ["close", () => this.close(), "Tutup"]]) {
   const b = el("div", {className: "wbtn " + k, innerHTML: SVG[k], title: t}); b.onclick = e => { e.stopPropagation(); fn() }; btns.append(b) }
  this.iconEl = I(this.icon, "wicon");
  this.titleEl = el("p", {className: "wtitle", textContent: this.title});
  const head = el("div", {className: "window-header"}, this.iconEl, this.titleEl, btns);
  this.body = el("div", {className: "window-body" + (def.noscroll ? " noscroll" : "")}, content);
  this.el = el("div", {className: "window hidden"}, head, this.body);
  this.el.style.setProperty("--wa", def.color);
  this.el.dataset.id = id; this.el.dataset.app = def.id; this.el.dataset.kind = def.single ? "app" : "multi";
  document.body.append(this.el);
  const w = this.el;
  w.addEventListener("pointerdown", () => this.focus());
  head.addEventListener("pointerdown", e => WM.startDrag(e, this));
  head.addEventListener("dblclick", e => { if (!e.target.closest(".wbtn")) this.toggleMax() });
  w.addEventListener("pointerdown", e => { const ed = WM.edgeAt(e, this); if (ed) WM.startResize(e, this, ed) }, true);
  w.addEventListener("pointermove", e => { if (e.buttons || e.pointerType !== "mouse") return; const ed = WM.edgeAt(e, this); if (ed) w.dataset.edge = ed; else delete w.dataset.edge });
  w.addEventListener("pointerleave", () => delete w.dataset.edge);
 }
 get visible() { return WM.mobile ? this.open && WM.panes.includes(this.id) : this.open && !this.min }
 get z() { return +this.el.style.zIndex || 0 }
 setTitle(t, short) { this.title = t; this.short = short || t; this.titleEl.textContent = t; Taskbar.render() }
 setIcon(k) { if (k === this.icon) return; this.icon = k; const n = I(k, "wicon"); this.iconEl.replaceWith(n); this.iconEl = n; Taskbar.render() }
 /** Tampilkan & fokuskan. {focus:false} = tampil di belakang jendela aktif. */
 show({focus = true} = {}) {
  hideMenu(); hideAppMenu();
  const was = this.visible, wasMin = this.open && this.min, prev = WM.active;
  this.open = true; this.min = false;
  if (WM.mobile) { if (focus) WM.setTab(this.id); else Taskbar.render(); return this }
  const from = wasMin ? WM.taskRect(this) : null;
  this.apply(); this.focus();
  if (!was) {                                     // animasi muncul: dari taskbar (restore) atau membesar pelan
   if (from) { const r = this.el.getBoundingClientRect(); anim(this.el, [{transform: WM.toRect(r, from), opacity: 0}, {transform: "none", opacity: 1}], {duration: 240}) }
   else anim(this.el, [{transform: "translateY(10px) scale(.97)", opacity: 0}, {transform: "none", opacity: 1}], {duration: 200});
  }
  if (!focus && prev && prev !== this && prev.visible) prev.focus();
  WM.save(); if (!was && this.def.onShow) this.def.onShow(this);
  return this;
 }
 focus() {
  if (WM.mobile && WM.panes.includes(this.id) && WM.tab !== this.id) {        // HP/lipat: panel yang disentuh jadi panel aktif
   WM.tab = this.id; if (this.def.single) history.replaceState(null, "", "#" + this.id);
  }
  if (WM.active === this && this.z === WM.zTop) return;
  WM.active = this; this.lastFocus = ++WM.clock; this.el.style.zIndex = ++WM.zTop;
  for (const w of WM.list()) w.el.classList.toggle("active", w === this);
  Taskbar.render();
 }
 async minimize() {
  if (WM.mobile) { if (!this.open) return; this.min = true; WM.unpane(this); return }
  if (this.min || !this.open) return;
  const to = WM.taskRect(this);
  this.min = true; if (this.def.onHide) this.def.onHide(this);
  if (WM.active === this) WM.focusTop(); Taskbar.render(); WM.save();
  if (to && !WM.mobile) {                          // mengecil ke tombolnya di taskbar
   this.el.style.pointerEvents = "none";
   await anim(this.el, [{transform: "none", opacity: 1}, {transform: WM.toRect(this.el.getBoundingClientRect(), to), opacity: 0}], {duration: 230, easing: "cubic-bezier(.4,0,.9,.6)"});
   this.el.style.pointerEvents = "";
  }
  this.apply();
 }
 toggleMax() {
  if (WM.mobile) return;
  this.max = !this.max;
  if (!REDUCED) { this.el.classList.add("geo"); clearTimeout(this._geo); this._geo = setTimeout(() => this.el.classList.remove("geo"), 260) }
  this.apply(); this.focus(); WM.save();
 }
 /** Tutup. Aplikasi tunggal hanya disembunyikan; jendela multi dihapus. */
 async close() {
  if (this.def.beforeClose && !(await this.def.beforeClose(this))) return;
  if (this.def.onClose) this.def.onClose(this);
  if (this.visible && !WM.mobile) {
   this.el.style.pointerEvents = "none";
   await anim(this.el, [{transform: "none", opacity: 1}, {transform: "scale(.96)", opacity: 0}], {duration: 150, easing: "ease-in"});
   this.el.style.pointerEvents = "";
  }
  this.open = false;
  if (this.def.single) this.apply(); else { this.el.remove(); WM.wins.delete(this.id) }
  if (WM.active === this) { WM.active = null; WM.focusTop() }
  if (WM.mobile) WM.unpane(this, false);
  Taskbar.render(); WM.save();
 }
 /** Terapkan posisi/ukuran ke elemen */
 apply() {
  const w = this.el;
  if (WM.mobile) {                                // HP: penuh layar; lipat/tablet: maksimal dua panel berdampingan
   const i = WM.panes.indexOf(this.id), two = WM.panes.length > 1;
   w.classList.toggle("hidden", !(this.open && i >= 0)); w.classList.add("full");
   w.classList.toggle("pane-l", two && i === 0); w.classList.toggle("pane-r", two && i === 1); return
  }
  w.classList.remove("pane-l", "pane-r");
  w.classList.toggle("hidden", !this.open || this.min); w.classList.toggle("full", this.max); w.classList.toggle("snapped", !this.max && !!this.snap);
  if (this.max) Object.assign(w.style, {left: "0px", top: "0px", width: innerWidth + "px", height: (innerHeight - TB) + "px"});
  else if (this.snap) { const r = WM.snapRect(this.snap); Object.assign(w.style, {left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px"}) }
  else { WM.clamp(this); Object.assign(w.style, {left: this.x + "px", top: this.y + "px", width: this.w + "px", height: this.h + "px"}) }
 }
}

/** Pengelola jendela */
const WM = {
 wins: new Map(), active: null, zTop: 10, clock: 0, seq: 0, mobile: false, tab: null,
 panes: [],                                       // HP: jendela yang tampil (maks. 1, atau 2 di layar lipat/tablet)
 split: store("nas_split") !== false,             // layar lebar sentuh: boleh dua jendela berdampingan
 _desk: null,                                     // jendela yang disembunyikan tombol "tampilkan desktop"
 get(id) { return this.wins.get(id) },
 /** Semua jendela, atau jendela milik satu aplikasi */
 list(appId) { const a = [...this.wins.values()]; return appId ? a.filter(w => w.def.id === appId) : a },
 create(def, args = {}, geo = null) {
  let st;
  if (def.single) st = {...def.win, ...(store("nas_wins2") || {})[def.id]};
  else {
   const n = this.seq % 8, last = store("nas_size_" + def.id) || {};
   st = {x: def.win.x + 30 * n, y: def.win.y + 26 * n, w: last.w || def.win.w, h: last.h || def.win.h, ...(geo || {}), open: false};
  }
  const id = def.single ? def.id : def.id + "-" + (++this.seq);
  let content = null;
  if (def.el) content = $(def.el);
  else if (def.template) { content = $(def.template).content.firstElementChild.cloneNode(true); fillIcons(content) }
  const w = new Win(def, id, st, content);
  this.wins.set(id, w);
  if (def.build) { const n = def.build(w); if (n) w.body.append(n) }
  if (def.create) w.inst = def.create(w, args);
  if (!def.single) { w.show(args.focus === false ? {focus: false} : undefined); if (geo && geo.min) { w.min = true; w.apply(); Taskbar.render() } }
  return w;
 },
 visible(id) { const w = this.get(id); return !!w && w.visible },
 top() { let best = null; for (const w of this.wins.values()) if ((this.mobile ? w.open : w.visible) && (!best || w.z > best.z)) best = w; return best },
 focusTop() { const t = this.top(); if (t) t.focus(); else { this.active = null; Taskbar.render() } },
 applyAll() { for (const w of this.wins.values()) w.apply(); Taskbar.render() },
 clamp(s) {
  s.w = Math.min(Math.max(320, s.w), innerWidth); s.h = Math.min(Math.max(220, s.h), innerHeight - TB);
  s.x = Math.min(Math.max(s.x, -s.w + 120), innerWidth - 120); s.y = Math.min(Math.max(s.y, 0), innerHeight - TB - 40);
 },
 /** Layar sentuh lebar (HP lipat dibuka, tablet): dua panel bila "bagi layar" aktif */
 get fold() { return this.mobile && innerWidth >= 600 },
 maxPanes() { return this.fold && this.split ? 2 : 1 },
 /** HP: tampilkan jendela sebagai panel. Bila panel penuh, jendela baru menggantikan panel yang TIDAK aktif. */
 setTab(id) {
  const w = this.get(id); if (!w) return;
  const was = this.panes.includes(id) && w.open;
  w.open = true; w.min = false; this._desk = null;
  if (!was) {
   const max = this.maxPanes();
   if (this.panes.length < max) this.panes.push(id);
   else {
    const i = max === 1 ? 0 : Math.max(0, this.panes.findIndex(p => p !== this.tab)), old = this.get(this.panes[i]);
    this.panes[i] = id; if (old) { old.min = true; if (old.def.onHide) old.def.onHide(old) }
   }
  }
  this.tab = id;
  if (w.def.single) history.replaceState(null, "", "#" + id);
  this.applyAll(); w.focus(); if (!was && w.def.onShow) w.def.onShow(w);
  if (!was) anim(w.el, [{opacity: 0, transform: "translateY(14px)"}, {opacity: 1, transform: "none"}], {duration: 200});
  this.save();
 },
 /** HP: keluarkan jendela dari panel (diminimalkan/ditutup). Tanpa panel tersisa = desktop terlihat. */
 unpane(w, hide = true) {
  const i = this.panes.indexOf(w.id);
  if (i >= 0) { this.panes.splice(i, 1); if (hide && w.def.onHide) w.def.onHide(w) }
  if (this.tab === w.id) this.tab = this.panes[0] || null;
  if (this.tab) this.get(this.tab).focus();
  else { this.active = null; history.replaceState(null, "", location.pathname + location.search) }
  this.applyAll(); this.save();
 },
 /** Lipat/tablet: ganti antara satu jendela dan dua jendela berdampingan */
 toggleSplit() {
  this.split = !this.split; store("nas_split", this.split);
  if (!this.split) {
   for (const id of this.panes.filter(id => id !== this.tab)) { const o = this.get(id); o.min = true; if (o.def.onHide) o.def.onHide(o) }
   this.panes = this.tab ? [this.tab] : [];
  } else if (this.panes.length === 1 && this.fold) {      // isi panel kedua dengan jendela terakhir yang dipakai
   const o = this.list().filter(x => x.open && x.id !== this.tab).sort((a, b) => b.lastFocus - a.lastFocus)[0];
   if (o) { this.panes.push(o.id); o.min = false; if (o.def.onShow) o.def.onShow(o) }
  }
  document.body.classList.toggle("split", this.split);
  this.applyAll(); this.save();
 },
 /** Tombol kecil di pojok kanan bawah: sembunyikan semua jendela, tekan lagi untuk memunculkannya kembali */
 toggleDesktop() {
  hideMenu(); hideAppMenu();
  if (this.mobile) {
   if (this.panes.length) {
    this._desk = {panes: [...this.panes], tab: this.tab};
    for (const id of this.panes) { const w = this.get(id); w.min = true; if (w.def.onHide) w.def.onHide(w) }
    this.panes = []; this.tab = null; this.active = null;
    history.replaceState(null, "", location.pathname + location.search);
   } else if (this._desk) {
    const d = this._desk; this._desk = null;
    this.panes = d.panes.filter(id => this.get(id) && this.get(id).open).slice(0, this.maxPanes());
    for (const id of this.panes) { const w = this.get(id); w.min = false; if (w.def.onShow) w.def.onShow(w) }
    this.tab = this.panes.includes(d.tab) ? d.tab : this.panes[0] || null;
    if (this.tab) this.get(this.tab).focus();
   }
   this.applyAll(); this.save(); return;
  }
  const vis = this.list().filter(w => w.visible).sort((a, b) => a.z - b.z);
  if (vis.length) { this._desk = vis.map(w => w.id); vis.forEach(w => w.minimize()) }
  else if (this._desk) { const ids = this._desk; this._desk = null; ids.map(id => this.get(id)).filter(w => w && w.open).forEach(w => w.show()) }
 },
 /** posisi tombol jendela di taskbar (untuk animasi minimize/restore) */
 taskRect(w) { const t = $("tasks").querySelector(`[data-wid="${CSS.escape(w.id)}"]`); return t ? t.getBoundingClientRect() : null },
 /** transform yang memindahkan kotak r ke kotak t */
 toRect(r, t) { const sx = Math.max(.05, t.width / r.width), sy = Math.max(.03, t.height / r.height);
  return `translate(${t.left + t.width / 2 - (r.left + r.width / 2)}px,${t.top + t.height / 2 - (r.top + r.height / 2)}px) scale(${sx},${sy})` },
 minimizeAll() { for (const w of this.wins.values()) if (w.open) { w.min = true; if (w.def.onHide) w.def.onHide(w) } this.active = null; this.applyAll(); this.save() },
 reset() {
  for (const w of this.wins.values()) { Object.assign(w, {x: w.def.win.x, y: w.def.win.y, w: w.def.win.w, h: w.def.win.h, min: false, max: false, snap: null}) }
  let n = 0; for (const w of this.wins.values()) if (!w.def.single) { w.x += 30 * (n % 8); w.y += 26 * (n++ % 8) }
  this.applyAll(); this.save();
 },
 /** Simpan posisi jendela tunggal + jendela multi yang punya def.session (dipulihkan saat dimuat ulang) */
 save() {
  clearTimeout(this._st);
  this._st = setTimeout(() => {
   const o = {}, sess = [];
   for (const w of this.wins.values()) {
    const {x, y, w: ww, h, open, min, max, snap} = w;
    if (w.def.single) o[w.id] = {x, y, w: ww, h, open, min, max, snap};
    else {
     store("nas_size_" + w.def.id, {w: ww, h});
     if (w.def.session && w.open) sess.push({app: w.def.id, args: w.def.session(w), geo: {x, y, w: ww, h, min, max, snap}});
    }
   }
   store("nas_wins2", o); store("nas_session", sess);
  }, 150);
 },
 restore() {
  const sess = store("nas_session");
  for (const s of Array.isArray(sess) ? sess : []) { const d = App.get(s.app); if (d && d.session) this.create(d, {...s.args, focus: false}, s.geo) }
  return Array.isArray(sess);
 },

 /* ----- geser & ubah ukuran ----- */
 /** Kotak tujuan snap: "l"/"r" = separuh kiri/kanan, "max" = seluruh layar */
 snapRect(z) {
  const H = innerHeight - TB, half = Math.round(innerWidth / 2);
  return z === "l" ? {x: 0, y: 0, w: half, h: H} : z === "r" ? {x: half, y: 0, w: innerWidth - half, h: H} : {x: 0, y: 0, w: innerWidth, h: H};
 },
 /** Zona snap di bawah kursor saat menyeret: tepi atas = penuh, tepi kiri/kanan = separuh */
 snapZone(ev) {
  const m = ev.pointerType === "mouse" ? 6 : 16;
  return ev.clientY <= m ? "max" : ev.clientX <= m ? "l" : ev.clientX >= innerWidth - 1 - m ? "r" : null;
 },
 /** Bayangan kotak tujuan snap, tampil di belakang jendela yang diseret */
 snapPreview(z, w) {
  let p = this._snapEl;
  if (!p) { p = this._snapEl = el("div", {className: "snap-preview"}); document.body.prepend(p) }
  if (!z) { p.classList.remove("on"); return }
  const r = this.snapRect(z);
  if (!p.classList.contains("on")) {                // muncul dari posisi kursor/jendela, lalu meluas ke kotak tujuan
   const b = w.el.getBoundingClientRect(); Object.assign(p.style, {left: b.left + "px", top: b.top + "px", width: b.width + "px", height: b.height + "px"});
   p.getBoundingClientRect();
  }
  p.style.zIndex = w.z; p.style.setProperty("--wa", w.def.color);
  Object.assign(p.style, {left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px"}); p.classList.add("on");
 },
 startDrag(e, w) {
  if (this.mobile || e.button > 0 || e.target.closest(".wbtn")) return;
  e.preventDefault(); const h = e.currentTarget; let ox = e.clientX - w.x, oy = e.clientY - w.y;
  /* jendela yang sedang di-snap/maksimal baru "dilepas" ke ukuran semula setelah kursor bergerak beberapa piksel,
     supaya klik atau klik ganda pada judul tidak mengubah ukurannya */
  let docked = !!(w.max || w.snap), zone = null;
  const sx0 = e.clientX, sy0 = e.clientY;
  h.setPointerCapture(e.pointerId); h.style.cursor = "grabbing"; document.body.classList.add("dragging");
  /* Animasi "terangkat": satu loop rAF selama diseret sampai jendela mendarat lagi.
     Posisi mengikuti kursor dengan sedikit pelunakan; miring mengikuti KECEPATAN geser
     (kecepatan meluruh sendiri bila kursor berhenti, jadi jendela tidak tertahan miring);
     angkat/turun (skala & bayangan) juga dilunakkan. Semua memakai easing eksponensial per frame. */
  const el = w.el, k = (tau, dt) => 1 - Math.exp(-dt / tau);     // faktor easing tak bergantung FPS
  let dragging = true, raf = 0, last = performance.now(), lastMove = last, px = e.clientX;
  let vx = 0, tilt = 0, lift = 0, cx = w.x, cy = w.y;
  if (docked) { const b = el.getBoundingClientRect(); cx = b.left; cy = b.top }
  const frame = now => {
   const dt = Math.min(64, now - last); last = now;
   if (now - lastMove > 24) vx *= Math.exp(-dt / 70);          // kursor diam: kecepatan meluruh → miring kembali tegak
   const tgtTilt = dragging ? Math.max(-3, Math.min(3, vx * 2.2)) : 0;
   tilt += (tgtTilt - tilt) * k(90, dt);
   lift += ((dragging ? 1 : 0) - lift) * k(dragging ? 70 : 110, dt);
   cx += (w.x - cx) * k(REDUCED ? 1 : 28, dt); cy += (w.y - cy) * k(REDUCED ? 1 : 28, dt);
   el.style.left = cx + "px"; el.style.top = cy + "px";
   el.style.setProperty("--tilt", tilt.toFixed(3) + "deg"); el.style.setProperty("--lift", lift.toFixed(3));
   const settled = !dragging && lift < .01 && Math.abs(tilt) < .02 && Math.abs(w.x - cx) < .5 && Math.abs(w.y - cy) < .5;
   if (settled) { el.classList.remove("lifted"); el.style.removeProperty("--tilt"); el.style.removeProperty("--lift"); w.apply(); raf = 0; return }
   raf = requestAnimationFrame(frame);
  };
  const mv = ev => {
   if (docked) {
    if (Math.hypot(ev.clientX - sx0, ev.clientY - sy0) < 8) return;
    const b = el.getBoundingClientRect(), fx = (ev.clientX - b.left) / b.width;
    w.max = false; w.snap = null; docked = false; WM.clamp(w);
    ox = Math.round(fx * w.w); oy = Math.min(16, ev.clientY - b.top);   // kursor tetap di titik judul yang sama (proporsional)
    el.classList.remove("full", "snapped"); el.style.width = w.w + "px"; el.style.height = w.h + "px";
    cx = ev.clientX - ox; cy = b.top;
   }
   const now = performance.now(), dt = Math.max(1, now - lastMove);
   if (!raf) { el.classList.add("lifted"); raf = requestAnimationFrame(frame) }
   const z = WM.snapZone(ev); if (z !== zone) { zone = z; WM.snapPreview(z, w) }
   vx += ((ev.clientX - px) / dt - vx) * Math.min(1, dt / 40);    // kecepatan (px/ms), dihaluskan
   px = ev.clientX; lastMove = now;
   w.x = ev.clientX - ox; w.y = ev.clientY - oy; WM.clamp(w);
  };
  const up = ev => { h.removeEventListener("pointermove", mv); h.removeEventListener("pointerup", up); h.removeEventListener("pointercancel", up); h.style.cursor = ""; document.body.classList.remove("dragging");
   dragging = false; WM.snapPreview(null, w);
   if (zone && ev.type === "pointerup") {          // dilepas di tepi layar: snap dengan animasi ke kotak tujuan
    if (raf) cancelAnimationFrame(raf); raf = 0;
    el.style.left = cx + "px"; el.style.top = cy + "px";
    if (zone === "max") w.max = true; else w.snap = zone;
    el.classList.remove("lifted"); el.style.removeProperty("--tilt"); el.style.removeProperty("--lift");
    if (!REDUCED) { el.classList.add("geo"); clearTimeout(w._geo); w._geo = setTimeout(() => el.classList.remove("geo"), 260) }
    w.apply();
   } else if (!raf) w.apply();
   this.save() };
  h.addEventListener("pointermove", mv); h.addEventListener("pointerup", up); h.addEventListener("pointercancel", up);
 },
 edgeAt(e, w) {
  if (this.mobile || w.max || e.target.closest(".wbtn")) return "";
  if (w.snap && e.target.closest(".window-header")) return "";
  const r = w.el.getBoundingClientRect(), band = 3 + (e.pointerType === "mouse" ? 5 : 12);
  const t = e.clientY - r.top, b = r.bottom - e.clientY, l = e.clientX - r.left, rt = r.right - e.clientX;
  let v = t < band ? "n" : b < band ? "s" : "", hz = l < band ? "w" : rt < band ? "e" : "";
  if (v && !hz) hz = l < band * 2 ? "w" : rt < band * 2 ? "e" : ""; if (hz && !v) v = t < band * 2 ? "n" : b < band * 2 ? "s" : "";
  return v + hz;
 },
 startResize(e, w, ed) {
  e.preventDefault(); e.stopPropagation(); w.focus();
  if (w.snap) { const b = w.el.getBoundingClientRect(); Object.assign(w, {x: b.left, y: b.top, w: b.width, h: b.height, snap: null}) }   // ubah ukuran = keluar dari snap
  const el_ = w.el, st = {x: w.x, y: w.y, w: w.w, h: w.h, cx: e.clientX, cy: e.clientY};
  el_.setPointerCapture(e.pointerId); document.body.classList.add("dragging");
  const mv = ev => {
   const dx = ev.clientX - st.cx, dy = ev.clientY - st.cy;
   if (ed.includes("e")) w.w = Math.max(320, st.w + dx);
   if (ed.includes("s")) w.h = Math.max(220, Math.min(st.h + dy, innerHeight - TB - st.y));
   if (ed.includes("w")) { w.w = Math.max(320, st.w - dx); w.x = st.x + st.w - w.w }
   if (ed.includes("n")) { const ny = Math.max(0, st.y + dy); w.h = Math.max(220, st.h - (ny - st.y)); w.y = st.y + st.h - w.h }
   w.apply() };
  const up = () => { el_.removeEventListener("pointermove", mv); el_.removeEventListener("pointerup", up); el_.removeEventListener("pointercancel", up); document.body.classList.remove("dragging"); this.save() };
  el_.addEventListener("pointermove", mv); el_.addEventListener("pointerup", up); el_.addEventListener("pointercancel", up);
 },
};

/* =====================================================================
   6. TASKBAR, DESKTOP, MENU START & MENU APLIKASI
   ===================================================================== */
const Taskbar = {
 badges: {},                                   // {appId: teks lencana}, mis. jumlah peringatan
 setBadge(app, v) { if (this.badges[app] === v) return; this.badges[app] = v; this.render() },
 item(w, {cur = false} = {}) {
  const b = this.badges[w.def.id];
  const t = el("div", {className: "task" + (cur ? " cur" : ""), title: w.title}, I(w.icon), el("span", {className: "tlabel", textContent: WM.mobile ? w.short : w.title}),
   b ? el("span", {className: "badge"}, typeof b === "number" ? [I("warn"), " " + b] : b) : null);
  t.style.setProperty("--wa", w.def.color); t.dataset.wid = w.id;
  if (cur) {                                       // HP: panel yang tampil. Ketuk panel aktif = menu aplikasi; panel lain = fokuskan
   t.classList.toggle("on", WM.tab === w.id);
   t.onclick = e => { e.stopPropagation(); if (WM.tab === w.id) toggleAppMenu(); else { hideAppMenu(); w.focus() } };
   return t;
  }
  t.classList.toggle("on", WM.active === w && !w.min); t.classList.toggle("min", w.min);
  t.onclick = () => { if (w.min) w.show(); else if (WM.active === w) w.minimize(); else w.focus() };
  t.oncontextmenu = e => { e.preventDefault(); showMenu(e.clientX, 0, [
   w.min ? mi("window", "Tampilkan", () => w.show()) : mi("v_list", "Minimalkan", () => w.minimize()),
   !w.def.single ? mi("newwin", "Jendela baru", () => App.launch(w.def.id, {newWindow: true})) : null,
   "-", mi("close", "Tutup", () => w.close())], {anchorBottom: true}) };
  return t;
 },
 render() {
  if (WM.mobile) $("tasks").replaceChildren(...WM.panes.map(id => WM.get(id)).filter(Boolean).map(w => this.item(w, {cur: true})));
  else $("tasks").replaceChildren(...WM.list().filter(w => w.open).map(w => this.item(w)));
 },
};

function buildDesktop() {
 const d = $("desktop");
 d.className = "side-" + DESKTOP.side + " flow-" + DESKTOP.flow;
 d.replaceChildren(...DESKTOP.items.map(it => {
  if (it === "|") return el("div", {className: "dbreak"});
  const def = App.get(it.app); if (!def) { console.warn("DESKTOP: aplikasi tidak dikenal:", it.app); return null }
  if (def.hidden && def.hidden()) return null;
  const s = el("div", {className: "shortcut", title: it.label || def.title}, el("div", {className: "sic"}, I(it.icon || def.icon)), el("span", {textContent: it.label || def.short}));
  s.style.setProperty("--wa", it.color || def.color);
  s.onclick = e => App.launch(it.app, {...(it.args || {}), newWindow: e.shiftKey});
  s.oncontextmenu = e => { e.preventDefault(); showMenu(e.clientX, e.clientY, [
   mi(it.icon || def.icon, "Buka", () => App.launch(it.app, {...(it.args || {})})),
   !def.single ? mi("newwin", "Buka di jendela baru", () => App.launch(it.app, {...(it.args || {}), newWindow: true})) : null]) };
  return s;
 }).filter(Boolean));
}

function hideAppMenu() { $("appmenu").hidden = true; $("appbtn").classList.remove("on") }
function toggleAppMenu() { $("appmenu").hidden ? showAppMenu() : hideAppMenu() }
/** Menu Aplikasi: ubin aplikasi (APP_MENU) + daftar jendela multi yang sedang terbuka */
function showAppMenu() {
 hideMenu();
 const m = $("appmenu");
 const tiles = APP_MENU.map(id => App.get(id)).filter(a => a && !(a.hidden && a.hidden())).map(a => {
  const on = WM.list(a.id).some(w => w === WM.active && w.visible);
  const t = el("button", {className: "atile" + (on ? " on" : "")}, el("div", {className: "sic"}, I(a.icon)), el("span", {textContent: a.short}));
  t.style.setProperty("--wa", a.color); t.onclick = () => App.launch(a.id);
  t.oncontextmenu = e => { e.preventDefault(); if (!a.single) App.launch(a.id, {newWindow: true}) };
  return t });
 const multi = WM.list().filter(w => !w.def.single && w.open);
 const rows = multi.map(w => {
  const x = el("button", {className: "more", title: "Tutup"}, I("close"));
  x.onclick = async e => { e.stopPropagation(); await w.close(); WM.list().some(v => !v.def.single && v.open) ? showAppMenu() : hideAppMenu() };
  const r = el("div", {className: "arow" + (WM.active === w && w.visible ? " on" : "")}, I(w.icon), el("span", {className: "tt", textContent: w.title}),
   w.inst && w.inst.playing && w.inst.playing() ? el("span", {className: "eq"}, el("i"), el("i"), el("i")) : null, x);
  r.style.setProperty("--wa", w.def.color); r.onclick = () => w.show(); return r });
 m.replaceChildren(el("h4", {textContent: "Aplikasi"}), el("div", {className: "agrid"}, ...tiles),
  ...(rows.length ? [el("h4", {textContent: "Jendela terbuka"}), el("div", {className: "alist"}, ...rows)] : []));
 m.hidden = false; $("appbtn").classList.add("on");
}
$("appbtn").onclick = e => { e.stopPropagation(); toggleAppMenu() };
$("deskbtn").onclick = e => { e.stopPropagation(); WM.toggleDesktop() };
document.addEventListener("pointerdown", e => { if (!$("appmenu").hidden && !$("appmenu").contains(e.target) && !$("appbtn").contains(e.target) && !e.target.closest(".task.cur")) hideAppMenu() });

/** Menu Start, dibangun dari START_MENU */
$("launcher").onclick = e => {
 e.stopPropagation(); hideAppMenu();
 const items = [];
 for (const sec of START_MENU) {
  if (sec.nodemo && DEMO) continue;
  const list = sec.items().filter(Boolean);
  if (!list.length && !sec.empty) continue;
  if (items.length) items.push("-");
  if (sec.title) items.push("#" + sec.title);
  items.push(...(list.length ? list : [mi("info", sec.empty, () => {}, {enabled: false})]));
 }
 if (DEMO) items.push("-", mi("demo", "Mode demo aktif", () => App.launch("control"), {key: "DEMO"}));
 showMenu($("launcher").getBoundingClientRect().left + 4, 0, items, {anchorBottom: true});
};

function layout() {
 const m = !matchMedia("(pointer: fine)").matches || innerWidth < 900;
 if (m !== WM.mobile) {
  const a = WM.active && WM.active.visible ? WM.active : WM.top();     // dihitung sebelum mode berganti
  WM.mobile = m; document.body.classList.toggle("mobile", m); hideAppMenu(); WM._desk = null;
  if (m) { WM.panes = a ? [a.id] : []; WM.tab = a ? a.id : null }
  else for (const id of WM.panes) WM.get(id).min = false;
 }
 document.body.classList.toggle("fold", WM.fold); document.body.classList.toggle("split", WM.split);
 const max = WM.maxPanes();                        // HP dilipat / diputar: panel berlebih disembunyikan
 if (WM.panes.length > max) {
  const keep = WM.panes.includes(WM.tab) ? WM.tab : WM.panes[WM.panes.length - 1];
  for (const id of WM.panes) if (id !== keep) { const o = WM.get(id); o.min = true; if (o.def.onHide) o.def.onHide(o) }
  WM.panes = [keep]; WM.tab = keep;
 }
 WM.applyAll();
}

/* =====================================================================
   7. APLIKASI: STATUS
   ===================================================================== */
let DEMO = false;                                 // mode demo (dari server)
App.define({id: "status", title: "Status Sistem", short: "Status", icon: "status", color: "var(--amber)",
 el: "app-status", win: {x: 30, y: 24, w: 560, h: 700, open: true}});

/** Masonry: kartu ditumpuk dalam kolom-kolom terpisah. Membuka rincian satu kartu hanya memanjangkan
 *  kolomnya sendiri, jadi tidak ada ruang kosong di samping kartu lain. Susunan dihitung ulang hanya
 *  saat jumlah kolom berubah (jendela diubah ukurannya), supaya kartu tidak melompat saat diklik. */
function masonry(box, minW = 230, gap = 10) {
 const cards = [...box.children]; let n = 0;
 const lay = () => {
  const w = box.clientWidth; if (!w) return;                 // jendela tersembunyi: tunggu sampai tampil
  const c = Math.max(1, Math.min(cards.length, Math.floor((w + gap) / (minW + gap)))); if (c === n) return; n = c;
  const cols = Array.from({length: c}, () => el("div", {className: "mcol"}));
  box.replaceChildren(...cols);
  for (const k of cards) cols.reduce((a, b) => b.offsetHeight < a.offsetHeight ? b : a).append(k);   // ke kolom terpendek
 };
 new ResizeObserver(lay).observe(box); lay();
}
masonry(document.querySelector("#app-status .sgrid"));

function clock() { $("tray_clock").textContent = new Date().toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit"}) }
/* dial bergaya speedometer: busur 270°, jarum, zona batas */
const NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e }
function polar(a, r) { const t = a * Math.PI / 180; return [70 + r * Math.cos(t), 70 + r * Math.sin(t)] }
function arcPath(r, a0, a1) { const [x0, y0] = polar(a0, r), [x1, y1] = polar(a1, r); return `M${x0.toFixed(2)} ${y0.toFixed(2)}A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}` }
/** Dial. o.marks = nilai batas yang ditulis langsung di dial (garis + angka di tepi busur). */
function makeDial(o) {
 const fr = v => Math.min(1, Math.max(0, (v - o.min) / (o.max - o.min))), ang = f => 135 + f * 270;
 const svg = svgEl("svg", {viewBox: "0 0 140 124", role: "img"});
 svg.append(svgEl("path", {class: "trk", d: arcPath(52, 135, 405)}));
 for (const [lo, hi] of o.zones || []) svg.append(svgEl("path", {class: "zone", d: arcPath(62, ang(fr(lo)), ang(fr(hi)))}));
 for (let k = 0; k <= 10; k++) { const a = 135 + k * 27, [x0, y0] = polar(a, 40), [x1, y1] = polar(a, k % 5 ? 44 : 46); svg.append(svgEl("line", {class: "tick", x1: x0, y1: y0, x2: x1, y2: y1})) }
 for (const m of o.marks || []) {                 // batas peringatan: garis melintang busur + angkanya
  const a = ang(fr(m)), [x0, y0] = polar(a, 44), [x1, y1] = polar(a, 65), [tx, ty] = polar(a, 69);
  svg.append(svgEl("line", {class: "mark", x1: x0, y1: y0, x2: x1, y2: y1}));
  const t = svgEl("text", {class: "mk", x: tx.toFixed(1), y: (ty + 3).toFixed(1), "text-anchor": Math.abs(tx - 70) < 8 ? "middle" : tx < 70 ? "end" : "start"});
  t.textContent = m; svg.append(t);
 }
 const val = svgEl("path", {class: "val", d: arcPath(52, 135, 405), pathLength: 100, "stroke-dasharray": "0 100"}); svg.append(val);
 const needle = svgEl("line", {class: "needle", x1: 70, y1: 70, x2: 106, y2: 70}); needle.style.transform = "rotate(135deg)"; svg.append(needle);
 svg.append(svgEl("circle", {class: "hub", cx: 70, cy: 70, r: 7}), svgEl("circle", {class: "hub2", cx: 70, cy: 70, r: 3}));
 const lmin = svgEl("text", {class: "lim", x: 33, y: 120, "text-anchor": "middle"}); lmin.textContent = o.min;
 const lmax = svgEl("text", {class: "lim", x: 107, y: 120, "text-anchor": "middle"}); lmax.textContent = o.max;
 const num = svgEl("text", {class: "num", x: 70, y: 104}); svg.append(lmin, lmax, num);
 const st = el("div", {className: "ds"});
 const box = el("div", {className: "dial"}, svg, el("div", {className: "dl", textContent: o.label}), st);
 return {el: box, set(v, {state = "ok", text = "", sub = ""} = {}) {
  box.dataset.state = v == null ? "" : state;
  if (v == null) { val.setAttribute("stroke-dasharray", "0 100"); needle.style.transform = "rotate(135deg)"; num.textContent = "N/A"; st.textContent = sub || "tidak ada data"; return }
  const f = fr(v), col = {ok: "var(--mint)", warn: "var(--amber)", bad: "var(--rose)"}[state];
  val.setAttribute("stroke-dasharray", (f * 100).toFixed(1) + " 100"); val.style.stroke = col; needle.style.transform = `rotate(${ang(f)}deg)`;
  num.replaceChildren((+v).toFixed(o.dec ?? 0), Object.assign(svgEl("tspan", {class: "unit", dx: 2}), {textContent: o.unit}));
  st.replaceChildren(el("b", {className: "st-" + state, textContent: text}), sub ? " · " + sub : "") }};
}
let D = null;
function judge(v, hi, lo) {
 if (v == null) return ["ok", ""]; if (hi != null && v >= hi) return ["bad", "Tinggi"]; if (lo != null && v <= lo) return ["bad", "Rendah"];
 if (hi != null && v >= hi - (hi - (lo ?? 0)) * .1) return ["warn", "Mendekati batas"]; return ["ok", "Normal"] }
function buildDials(L) {
 D = {temp: makeDial({label: "Suhu udara", unit: "°C", min: 0, max: 50, dec: 1, zones: [[L.temp, 50]], marks: [L.temp]}),
      hum: makeDial({label: "Kelembapan", unit: "%", min: 0, max: 100, zones: [[0, L.hum[0]], [L.hum[1], 100]], marks: L.hum}),
      cputemp: makeDial({label: "Suhu CPU", unit: "°C", min: 30, max: 90, dec: 0, zones: [[L.cpu_temp, 90]], marks: [L.cpu_temp]}),
      cpu: makeDial({label: "Beban CPU", unit: "%", min: 0, max: 100, zones: [[90, 100]], marks: [90]}),
      ram: makeDial({label: "RAM terpakai", unit: "%", min: 0, max: 100, zones: [[90, 100]], marks: [90]})};
 D._L = JSON.stringify(L);                         // dial dibuat ulang bila ambang diubah dari setelan administrasi
 $("dials").replaceChildren(...Object.values(D).filter(d => d.el).map(d => d.el));
}
function batColor(p, chg) { return chg ? "var(--mint)" : p <= 20 ? "var(--rose)" : p <= 50 ? "var(--amber)" : "var(--mint)" }
const UPLINK = {ethernet: ["ethernet", "Ethernet"], lte: ["lte", "Modem LTE"], wifi: ["wifi", "Wi-Fi"], other: ["globe", "Lainnya"]};
const CELL_SPREAD_WARN = 300;                      // mV; selisih sel terbesar–terkecil di atas ini = tidak seimbang
/* <details> di kartu Status: ingat buka/tutupnya per perangkat */
document.querySelectorAll("#app-status details.more").forEach(d => {
 const k = "nas_det_" + d.dataset.k; d.open = !!store(k);
 d.addEventListener("toggle", () => store(k, d.open));
});
async function status() {
 try {
  const s = await api("/api/status"), L = s.limits; if (!D || D._L !== JSON.stringify(L)) buildDials(L);
  const CELL = L.cell ?? CELL_SPREAD_WARN;
  setDemo(!!s.demo); Logs.serverAlert(s.log);
  /* --- baterai --- */
  const b = s.battery || {}, chg = b.ma > 0, cells = b.cells || [];
  $("b_pct").textContent = b.pct != null ? b.pct + "%" : "–";
  $("batlvl").setAttribute("width", b.pct != null ? (104 * Math.min(100, b.pct) / 100).toFixed(1) : 0); $("batlvl").style.fill = batColor(b.pct ?? 0, chg);
  $("batsvg").classList.toggle("chg", !!chg);
  const spread = cells.length ? Math.max(...cells) - Math.min(...cells) : 0;
  $("b_sub").replaceChildren(...(b.ma == null ? ["data tidak tersedia"] : [chg ? "Sedang mengisi" : b.ma < -5 ? "Memakai baterai" : "Siaga",
   spread > CELL ? el("span", {className: "st-warn"}, " · ", I("warn"), " sel tidak seimbang") : ""]));
  $("b_sub").className = "sub" + (chg ? " ok" : "");
  $("b_cells").replaceChildren(...cells.map((mv, i) => { const f = Math.min(1, Math.max(0, (mv - 3000) / 1200));
   const low = spread > CELL && mv === Math.min(...cells);
   return el("div", {className: "cell" + (low ? " weak" : ""), style: "--c:" + (mv < 3300 ? "var(--rose)" : mv < 3600 ? "var(--amber)" : "var(--mint)")},
    el("div", {className: "cb", title: "Sel " + (i + 1)}, el("i", {style: `height:${(f * 100).toFixed(0)}%`})), (mv / 1000).toFixed(2) + " V") }));
  $("b_kv").replaceChildren(kv([
   ["Tegangan total", b.mv != null ? (b.mv / 1000).toFixed(2) + " V" : null],
   ["Arus", b.ma != null ? (b.ma > 0 ? "+" : "") + (b.ma / 1000).toFixed(2) + " A (" + (chg ? "mengisi" : "keluar") + ")" : null],
   ["Daya", b.ma != null && b.mv != null ? (Math.abs(b.ma * b.mv) / 1e6).toFixed(1) + " W" : null],
   ["Selisih antarsel", cells.length ? el("span", {className: spread > CELL ? "st-warn" : ""}, spread + " mV" + (spread > CELL ? " — periksa sel terlemah" : " (normal < " + CELL + ")")) : null],
   ["Batas peringatan", "≤ " + L.batt + "% saat tidak mengisi"],
   ["Data monitor", s.monitor_ok ? "aktif" : el("span", {className: "st-bad", textContent: "tidak diperbarui"})]]));
  /* --- dial --- */
  const ramPct = 100 * s.ram.used / s.ram.total, d = s.ssd || {};
  const J = (v, hi, lo, sub) => (([st, t]) => ({state: st, text: t, sub}))(judge(v, hi, lo));
  D.temp.set(s.temp, J(s.temp, L.temp, null));
  D.hum.set(s.hum, J(s.hum, L.hum[1], L.hum[0]));
  D.cputemp.set(s.cpu_temp, J(s.cpu_temp, L.cpu_temp, null));
  D.cpu.set(s.cpu_percent, J(s.cpu_percent, 90));
  D.ram.set(ramPct, J(ramPct, 90, null, bytes(s.ram.used) + " / " + bytes(s.ram.total)));
  /* --- jaringan --- */
  const up = s.uplink || {}, [uic, ulabel] = UPLINK[up.kind] || [], ifs = s.ifaces || {};
  $("n_up").replaceChildren(...(up.iface ? [I(uic), " " + ulabel] : [I("warn"), " Tanpa internet"]));
  $("n_up").className = "big " + (up.iface ? "" : "st-warn");
  $("n_sub").textContent = [ifs.hotspot ? "Hotspot " + ifs.hotspot : s.ip, s.hotspot_clients != null ? s.hotspot_clients + " perangkat" : null].filter(Boolean).join(" · ");
  $("n_kv").replaceChildren(kv([["Internet lewat", up.iface ? `${ulabel} (${up.iface})` : "—"], ["Gateway", up.gateway], ["IP hotspot", ifs.hotspot],
   ["IP Ethernet", ifs.eth], ["IP modem LTE", ifs.lte], ["IP Tailscale", ifs.tailscale], ["Klien hotspot", s.hotspot_clients != null ? String(s.hotspot_clients) : null],
   ["Lalu lintas", s.speed_bps != null ? bytes(s.speed_bps) + "/s" : null]]));
  /* --- SSD --- */
  if (d.ok) {
   $("ssd_t").textContent = d.passed === false ? "Bermasalah" : d.passed ? "Sehat" : "Tidak diketahui"; $("ssd_t").className = "big " + (d.passed === false ? "st-bad" : "st-ok");
   $("ssd_sub").textContent = d.wear != null ? "aus " + d.wear + "%" : "";
   $("ssd_kv").replaceChildren(kv([["Model", d.model], ["Nomor seri", d.serial], ["Firmware", d.firmware], ["Kapasitas", d.capacity ? bytes(d.capacity) : null],
    ["Keausan", d.wear != null ? d.wear + "%" : null], ["Cadangan blok", d.spare != null ? d.spare + "%" : null],
    ["Jam nyala", d.hours != null ? d.hours.toLocaleString("id-ID") + " jam" : null], ["Siklus daya", d.cycles != null ? String(d.cycles) : null],
    ["Mati tidak aman", d.unsafe != null ? String(d.unsafe) : null], ["Error media", d.media_errors != null ? String(d.media_errors) : null],
    ["Data ditulis / dibaca", d.written_tb != null ? d.written_tb + " TB / " + (d.read_tb ?? "–") + " TB" : null], ["Perangkat", d.device + (d.type && d.type !== "auto" ? " (-d " + d.type + ")" : "")]]));
  } else { $("ssd_t").textContent = "N/A"; $("ssd_t").className = "big"; $("ssd_sub").textContent = d.error || ""; $("ssd_kv").replaceChildren(kv([["Perangkat", d.device]])) }
  /* --- penyimpanan --- */
  const k = s.disk;
  if (k) { const p = 100 * k.used / k.total; $("d_free").textContent = bytes(k.free) + " bebas"; $("d_sub").textContent = "dari " + bytes(k.total);
   $("d_arc").setAttribute("stroke-dasharray", p.toFixed(1) + " 100"); $("d_pct").textContent = p.toFixed(0) + "%";
   $("d_kv").replaceChildren(kv([["Terpakai", bytes(k.used) + " (" + p.toFixed(1) + "%)"], ["Total", bytes(k.total)], ["Tempat sampah", !DEMO && k.trash != null ? bytes(k.trash) : null],
    ["Sistem file", k.fstype], ["Perangkat", k.device], ["Titik mount", k.mount], ["Folder share", k.path]])) }
  else { $("d_free").textContent = "Tidak ter-mount"; $("d_sub").textContent = ""; $("d_pct").textContent = "–"; $("d_kv").replaceChildren() }
  $("s_foot").textContent = "Menyala " + dur(s.uptime) + " · diperbarui " + s.time.split(" ")[1];
  $("warnlist").replaceChildren(...s.warnings.map(w => el("li", {textContent: w})));
  $("warn").style.display = s.warnings.length ? "block" : "none";
  $("tray_info").replaceChildren(...(DEMO ? [el("span", {className: "demotag", textContent: "DEMO"})] : []),
   ...(b.pct != null ? [I(chg ? "charge" : "batt"), b.pct + "%"] : []), ...(s.temp != null ? [I("temp"), s.temp.toFixed(0) + "°C"] : []));
  Taskbar.setBadge("status", s.warnings.length || null);
 } catch (e) { $("tray_info").textContent = "koneksi terputus" }
}

/* =====================================================================
   8. APLIKASI: RIWAYAT (grafik SVG)
   ===================================================================== */
App.define({id: "history", title: "Riwayat Sensor", short: "Riwayat", icon: "history", color: "var(--dusk)",
 el: "app-history", win: {x: 90, y: 40, w: 760, h: 660}, onShow: () => loadHistory()});
const SER_DARK = {air: "#C4851C", ssd: "#C9527C", cpu: "#5F84D6"};     // lolos uji keterbacaan & buta warna di latar gelap
const SER_LIGHT = {air: "#A8670F", ssd: "#B23A68", cpu: "#3D66C2"};    // versi tema terang (lolos uji yang sama di latar terang)
const SER = new Proxy({}, {get: (_, k) => (theme().light ? SER_LIGHT : SER_DARK)[k]});
let hRange = store("nas_hrange") || "24h", hData = null;
function fmtTime(t, span) { const d = new Date(t * 1000); if (span <= 600) return d.toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit", second: "2-digit"}); return span <= 86400 ? d.toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit"}) : d.toLocaleDateString("id-ID", {day: "numeric", month: "short"}) }
function fmtFull(t) { return new Date(t * 1000).toLocaleString("id-ID", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", ...(hData && hData.bucket < 60 ? {second: "2-digit"} : {})}) }
function niceStep(range) { const raw = range / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p; return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p }
function lineChart(host, {series, t0, t1, unit, bucket, fixed}) {
 const W = host.clientWidth, Hh = host.clientHeight, ml = 40, mr = 12, mt = 8, mb = 22, iw = W - ml - mr, ih = Hh - mt - mb;
 const ts = hData.rows.map(r => r[0]);
 const vals = series.flatMap(s => s.values).filter(v => v != null);
 if (!vals.length || W < 50) { host.replaceChildren(el("div", {className: "nodata", textContent: "Belum ada data untuk rentang ini.\nRiwayat dicatat setiap 1 menit."})); return }
 let lo = fixed ? fixed[0] : Math.min(...vals), hi = fixed ? fixed[1] : Math.max(...vals);
 if (!fixed) { const pad = Math.max((hi - lo) * .15, 1); lo -= pad; hi += pad }
 const step = niceStep(hi - lo); lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
 const X = t => ml + (t - t0) / (t1 - t0) * iw, Y = v => mt + (1 - (v - lo) / (hi - lo)) * ih;
 const svg = svgEl("svg", {viewBox: `0 0 ${W} ${Hh}`});
 for (let v = lo; v <= hi + 1e-9; v += step) { const y = Y(v);
  svg.append(svgEl("line", {x1: ml, x2: W - mr, y1: y, y2: y, style: "stroke:rgba(var(--tint),.08)"}));
  const tx = svgEl("text", {x: ml - 6, y: y + 3.5, "text-anchor": "end"}); tx.textContent = (+v.toFixed(1)) + unit; svg.append(tx) }
 for (let k = 0; k <= 5; k++) { const t = t0 + (t1 - t0) * k / 5, tx = svgEl("text", {x: X(t), y: Hh - 6, "text-anchor": k === 0 ? "start" : k === 5 ? "end" : "middle"}); tx.textContent = fmtTime(t, t1 - t0); svg.append(tx) }
 for (const s of series) {
  let d = "", pen = false, prev = null;
  s.values.forEach((v, i) => { if (v == null) { pen = false; return } const t = ts[i];
   if (pen && prev != null && t - prev > bucket * 2.5) pen = false; d += (pen ? "L" : "M") + X(t).toFixed(1) + "," + Y(v).toFixed(1); pen = true; prev = t });
  svg.append(svgEl("path", {d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round"}));
 }
 const cross = svgEl("line", {y1: mt, y2: mt + ih, style: "stroke:rgba(var(--tint),.35)", "stroke-dasharray": "3 3", visibility: "hidden"}); svg.append(cross);
 const dots = series.map(s => { const c = svgEl("circle", {r: 4.5, fill: s.color, style: "stroke:var(--window-bg-2)", "stroke-width": 2, visibility: "hidden"}); svg.append(c); return c });
 const hit = svgEl("rect", {x: ml, y: mt, width: iw, height: ih, fill: "transparent"}); svg.append(hit);
 const tip = el("div", {className: "tip"});
 const hide = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); dots.forEach(d => d.setAttribute("visibility", "hidden")) };
 hit.addEventListener("pointermove", e => {
  const r = svg.getBoundingClientRect(), t = t0 + (e.clientX - r.left - ml) / iw * (t1 - t0);
  let bi = -1, bd = Infinity; ts.forEach((x, i) => { const dd = Math.abs(x - t); if (dd < bd && series.some(s => s.values[i] != null)) { bd = dd; bi = i } });
  if (bi < 0 || bd > bucket * 3) return hide();
  const x = X(ts[bi]); cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
  tip.replaceChildren(el("div", {className: "tt", textContent: fmtFull(ts[bi])}), ...series.map((s, k) => { const v = s.values[bi];
   if (v == null) { dots[k].setAttribute("visibility", "hidden"); return el("div", {}, el("i", {style: "background:" + s.color}), s.name + ": –") }
   dots[k].setAttribute("cx", x); dots[k].setAttribute("cy", Y(v)); dots[k].setAttribute("visibility", "visible");
   return el("div", {}, el("i", {style: "background:" + s.color}), s.name + ": ", el("b", {textContent: v.toFixed(1) + unit})) }));
  tip.style.display = "block"; const tw = tip.offsetWidth;
  tip.style.left = Math.min(Math.max(0, x + 12), W - tw) + "px"; tip.style.top = "4px";
 });
 hit.addEventListener("pointerleave", hide);
 host.replaceChildren(svg, tip);
}
function statLine(vals, unit) { const v = vals.filter(x => x != null); if (!v.length) return "";
 const avg = v.reduce((a, b) => a + b, 0) / v.length; return `min ${Math.min(...v).toFixed(1)}${unit} · rata-rata ${avg.toFixed(1)}${unit} · maks ${Math.max(...v).toFixed(1)}${unit}` }
function drawHistory() {
 if (!hData) return; const col = i => hData.rows.map(r => r[i]), t0 = hData.since, t1 = hData.now, bucket = hData.bucket;
 const temp = [{name: "Udara (DHT11)", color: SER.air, values: col(1)}, {name: "CPU", color: SER.cpu, values: col(4)}];
 const last = s => { for (let i = s.values.length - 1; i >= 0; i--) if (s.values[i] != null) return s.values[i].toFixed(1) + " °C"; return "–" };
 $("lg_temp").replaceChildren(...temp.map(s => el("span", {}, el("i", {style: "background:" + s.color}), s.name + " ", el("b", {textContent: last(s)}))));
 $("st_temp").textContent = statLine(col(1), "°C") ? "Udara: " + statLine(col(1), "°C") : "";
 $("st_hum").textContent = statLine(col(2), "%"); $("st_batt").textContent = statLine(col(5), "%");
 lineChart($("ch_temp"), {series: temp, t0, t1, unit: "°", bucket});
 lineChart($("ch_hum"), {series: [{name: "Kelembapan", color: SER.cpu, values: col(2)}], t0, t1, unit: "%", bucket});
 lineChart($("ch_batt"), {series: [{name: "Baterai", color: SER.air, values: col(5)}], t0, t1, unit: "%", bucket, fixed: [0, 100]});
}
async function loadHistory() {
 document.querySelectorAll("#hrange button").forEach(b => b.classList.toggle("on", b.dataset.r === hRange));
 $("hcsv").href = "/api/history.csv?range=" + hRange;
 try { hData = await api("/api/history?range=" + hRange); drawHistory() } catch (e) { $("st_temp").textContent = "Gagal memuat: " + e.message }
}
document.querySelectorAll("#hrange button").forEach(b => b.onclick = () => { hRange = b.dataset.r; store("nas_hrange", hRange); loadHistory() });
const ro = new ResizeObserver(() => { if (WM.visible("history")) drawHistory() }); ["ch_temp", "ch_hum", "ch_batt"].forEach(id => ro.observe($(id)));

/* =====================================================================
   9. APLIKASI: JARINGAN (internet lewat Ethernet / LTE, hotspot)
   ===================================================================== */
App.define({id: "network", title: "Jaringan", icon: "network", color: "var(--mauve)",
 el: "app-network", win: {x: 150, y: 60, w: 700, h: 600}, onShow: () => loadNetwork()});
function bars(n) { return el("span", {className: "signal"}, ...[1, 2, 3, 4].map(k => el("i", {className: k <= n ? "on" : "", style: "height:" + (k * 4) + "px"}))) }
function ago(s) { if (s == null) return "–"; const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? h + " j " + m + " m" : m ? m + " m" : s + " d" }
/** Kotak key-value: kv([["Label", nilai], ...]) — nilai boleh teks atau elemen */
function kv(rows) { return el("div", {className: "kv"}, ...rows.filter(r => r && r[1] != null && r[1] !== "").flatMap(([k, v]) => [el("span", {textContent: k}), typeof v === "string" ? el("span", {textContent: v}) : el("span", {}, v)])) }
function roleTag(active, standby) { return active ? el("span", {className: "tag on", textContent: "Dipakai untuk internet"}) : standby ? el("span", {className: "tag", textContent: "Cadangan"}) : null }
let netTest = null;
async function runNetTest(btn) {
 btn.disabled = true; netTest = {busy: true}; loadNetwork();
 try { netTest = await api("/api/nettest") } catch (e) { netTest = {ok: false, tcp_error: e.message} }
 btn.disabled = false; loadNetwork();
}
async function loadNetwork() {
 try {
  const n = await api("/api/network"), up = n.uplink || {}, l = n.lte, e = n.eth || {};
  const [uic, ulabel] = UPLINK[up.kind] || ["warn", "Tidak ada"];
  /* ringkasan sumber internet */
  const tb = el("button", {className: "btn soft"}, I("globe"), " Uji koneksi"); tb.onclick = () => runNetTest(tb);
  const res = !netTest ? null : netTest.busy ? el("span", {className: "note", textContent: "Menguji…"}) :
   netTest.ok ? el("span", {className: "st-ok"}, I("ok"), ` Internet OK · DNS ${netTest.dns_ms ?? "–"} ms · koneksi ${netTest.tcp_ms} ms`) :
   el("span", {className: "st-bad"}, I("bad"), " Tidak bisa menjangkau internet" + (netTest.dns_error ? " (DNS gagal)" : ""));
  $("net_up").replaceChildren(el("div", {className: "uplink"}, el("div", {className: "upic"}, I(uic)),
   el("div", {}, el("div", {className: "big", style: "font-size:1.15rem", textContent: up.iface ? ulabel : "Tidak ada koneksi internet"}),
    el("div", {className: "sub", textContent: up.iface ? [up.iface, up.ip, up.gateway ? "gateway " + up.gateway : null].filter(Boolean).join(" · ") : "Tidak ada rute default. Colok kabel Ethernet atau periksa modem LTE."}))),
   el("div", {className: "powerrow"}, tb, res));
  /* Ethernet */
  const secs = [];
  if (e.present) {
   const useEth = up.kind === "ethernet";
   secs.push({first: useEth, node: el("div", {className: "sec"}, el("h3", {}, "Ethernet ", roleTag(useEth, !useEth && e.carrier && e.ip)),
    kv([["Kabel", e.carrier ? el("span", {className: "st-ok", textContent: "Tersambung"}) : el("span", {className: "muted", textContent: "Tidak tersambung"})],
        ["Kecepatan", e.speed ? (e.speed >= 1000 ? e.speed / 1000 + " Gb/s" : e.speed + " Mb/s") : null],
        ["Antarmuka", e.iface + (e.ip ? " · " + e.ip : e.carrier ? " · menunggu IP (DHCP)" : "")],
        ["MAC", e.mac], ["Data sejak menyala", e.rx != null ? "↓ " + bytes(e.rx) + "  ↑ " + bytes(e.tx) : null]]),
    !e.carrier ? el("p", {className: "note", textContent: "Colok kabel dari router ke port Ethernet Raspberry Pi untuk memakai internet kabel. Modem LTE otomatis jadi cadangan."}) : null)});
  }
  /* LTE */
  const useLte = up.kind === "lte";
  secs.push({first: useLte, node: el("div", {className: "sec"}, el("h3", {}, "Modem LTE ", roleTag(useLte, !useLte && !!l.ip)),
   kv([["Operator", l.operator], ["Jaringan", l.tech || l.mode ? [l.tech || l.mode, l.band].filter(Boolean).join(" · ") : null],
       ["Sinyal", l.dbm != null ? el("span", {}, bars(l.bars), l.dbm + " dBm") : null], ["Status modem", l.online],
       ["Antarmuka", l.iface + (l.ip ? " · " + l.ip : " · tidak ada IP")], ["Data sejak menyala", l.rx != null ? "↓ " + bytes(l.rx) + "  ↑ " + bytes(l.tx) : null]]),
   !useLte && l.ip && up.kind === "ethernet" ? el("p", {className: "note", textContent: "Internet sedang lewat kabel Ethernet. Bila kabel dicabut, NAS otomatis kembali memakai modem LTE."}) : null,
   l.error ? el("p", {className: "note"}, I("warn"), " " + l.error) : null)});
  secs.sort((a, b) => b.first - a.first);
  $("net_ifaces").replaceChildren(...secs.map(s => s.node));
  /* hotspot */
  const c = n.hotspot.clients;
  if (!c.length) { $("clients").replaceChildren(el("p", {className: "note", textContent: "Belum ada perangkat yang tersambung ke hotspot (" + n.hotspot.iface + ")."})); return }
  $("clients").replaceChildren(el("p", {className: "note", style: "margin:0 0 8px", textContent: c.length + " perangkat · IP hotspot " + (n.hotspot.ip || "–")}),
   el("div", {style: "overflow-x:auto"}, el("table", {className: "tbl"},
   el("tr", {}, ...["Perangkat", "IP", "MAC", "Sinyal", "Tersambung", "Data ↓/↑"].map(h => el("th", {textContent: h}))),
   ...c.map(x => el("tr", {}, el("td", {}, x.name || "(tanpa nama)", x.ip && x.ip === n.you ? el("span", {className: "tag", textContent: "Anda"}) : null),
    el("td", {textContent: x.ip || "–"}), el("td", {textContent: x.mac}), el("td", {textContent: x.signal != null ? x.signal + " dBm" : "–"}),
    el("td", {textContent: ago(x.connected)}), el("td", {textContent: x.rx != null ? bytes(x.tx) + " / " + bytes(x.rx) : "–"}))))));
 } catch (e) { $("net_up").textContent = "Gagal memuat: " + e.message }
}

/* =====================================================================
   10. APLIKASI: KONTROL (daya, layanan, mode demo)
   ===================================================================== */
App.define({id: "control", title: "Kontrol", icon: "control", color: "var(--gold)",
 el: "app-control", win: {x: 210, y: 80, w: 560, h: 600}, onShow: () => { loadServices(); renderDemo(); Ctl.show() },
 onLaunch: (w, a) => { if (a && a.tab) Ctl.setTab(a.tab) }});

/* ---------- Tab Kontrol: Umum, Admin, Wi-Fi, Pengujian (tiga terakhir disembunyikan saat mode demo) ---------- */
const Ctl = {
 tab: store("nas_ctltab") || "umum",
 setTab(t) {
  if (DEMO && t !== "umum") t = "umum";
  this.tab = t; store("nas_ctltab", t);
  document.querySelectorAll("#ctl_tabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
  document.querySelectorAll("#app-control .ctl-pane").forEach(p => p.hidden = p.dataset.p !== t);
  if (WM.visible("control")) this.show();
 },
 show() {
  if (DEMO && this.tab !== "umum") return this.setTab("umum");
  if (this.tab === "admin") Admin.load(); else if (this.tab === "wifi") Wifi.load(); else if (this.tab === "uji") Tests.render();
 },
};
document.querySelectorAll("#ctl_tabs button").forEach(b => b.onclick = () => Ctl.setTab(b.dataset.t));

/* ---------- Wi-Fi: perangkat di hotspot NAS (putuskan, blokir, beri nama) ---------- */
const Wifi = {
 data: null,
 async load() {
  try { this.data = await api("/api/wifi") } catch (e) { $("wifi_list").replaceChildren(el("p", {className: "st-bad", textContent: "Gagal memuat: " + e.message})); return }
  this.render();
 },
 label(c) { return c.alias || c.name || "(tanpa nama)" },
 render() {
  const d = this.data, h = d.hotspot || {};
  $("wifi_info").textContent = [h.ssid ? `SSID "${h.ssid}"` : null, d.iface + (d.ip ? " · " + d.ip : ""), d.clients.length + " perangkat tersambung",
   d.backend ? null : "nft/iptables tidak ada: blokir tidak bisa dipakai"].filter(Boolean).join(" · ");
  const btn = (icon, title, fn, cls = "soft") => { const b = el("button", {className: "btn " + cls, title}, I(icon)); b.onclick = fn; return b };
  $("wifi_list").replaceChildren(...(d.clients.length ? d.clients.map(c => {
   const me = c.ip && c.ip === d.you;
   return el("div", {className: "svc wcl" + (c.blocked ? " isblk" : "")}, I("phone", "admic"),
    el("div", {className: "nm2"}, el("div", {}, this.label(c), me ? el("span", {className: "tag on", textContent: "Anda"}) : null, c.blocked ? el("span", {className: "tag", textContent: "diblokir"}) : null,
      c.alias && c.name ? el("span", {className: "muted", textContent: "  " + c.name}) : null),
     el("div", {className: "st", textContent: [c.ip || "tanpa IP", c.mac, c.signal != null ? c.signal + " dBm" : null, c.connected != null ? "tersambung " + ago(c.connected) : null,
      c.rx != null ? "↓ " + bytes(c.tx) + " ↑ " + bytes(c.rx) : null].filter(Boolean).join(" · ")})),
    el("div", {className: "wact"}, btn("pencil", "Beri nama", () => this.rename(c)),
     me ? null : btn("kick", "Putuskan (perangkat bisa langsung tersambung lagi)", () => this.act("kick", c)),
     me ? null : c.blocked ? btn("unlock", "Buka blokir", () => this.act("unblock", c)) : btn("block", "Blokir", () => this.act("block", c), "soft blk")));
  }) : [el("p", {className: "note", textContent: "Belum ada perangkat yang tersambung ke hotspot."})]));
  $("wifi_blocked").replaceChildren(...(d.blocked.length ? d.blocked.map(b => el("div", {className: "svc"}, I("block", "admic"),
   el("div", {className: "nm2"}, el("div", {textContent: b.alias || b.name || b.mac}),
    el("div", {className: "st", textContent: [b.alias || b.name ? b.mac : null, b.since ? "sejak " + new Date(b.since * 1000).toLocaleString("id-ID", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) : null, b.online ? "sedang menempel ke Wi-Fi" : null].filter(Boolean).join(" · ")})),
   btn("unlock", "Buka blokir", () => this.act("unblock", {mac: b.mac, alias: b.alias, name: b.name})))) : [el("p", {className: "note", style: "margin:0", textContent: "Tidak ada perangkat yang diblokir."})]));
 },
 async rename(c) {
  const n = await uiPrompt("Nama untuk perangkat " + c.mac + " (kosongkan untuk memakai nama dari perangkat):", c.alias || "", "Beri nama", {icon: "pencil"});
  if (n === null) return;
  try { await post("/api/wifi", {action: "rename", mac: c.mac, name: n}); this.load() } catch (e) { uiAlert(e.message, "Beri nama") }
 },
 async act(action, c) {
  const nm = this.label(c);
  if (action === "block" && !await uiConfirm(`Blokir "${nm}" (${c.mac})?

Perangkat akan diputus dan tidak bisa lagi memakai hotspot NAS (tidak mendapat IP, tidak bisa membuka NAS maupun internet) sampai blokirnya dibuka.`, {ok: "Blokir", danger: true})) return;
  if (action === "kick" && !await uiConfirm(`Putuskan "${nm}" dari hotspot?

Perangkat biasanya langsung tersambung lagi secara otomatis. Pakai Blokir bila ingin mencegahnya.`, {ok: "Putuskan"})) return;
  try { await post("/api/wifi", {action, mac: c.mac, label: nm}); setTimeout(() => this.load(), 800) } catch (e) { uiAlert(e.message, "Wi-Fi") }
 },
};

/* ---------- Pengujian: jalankan uji fungsi NAS dengan satu klik ---------- */
const Tests = {
 list: [
  {id: "monitor", icon: "temp", name: "Sensor & UPS", desc: "Membaca data terbaru dari nas_monitor: DHT11 (suhu, kelembapan) dan baterai UPS."},
  {id: "smart", icon: "disk", name: "Kesehatan SSD", desc: "Menjalankan smartctl sekarang (tanpa cache) dan membaca hasil uji SMART."},
  {id: "disk", icon: "folder", name: "Kecepatan penyimpanan", desc: "Menulis lalu membaca file sementara 64 MB di SSD."},
  {id: "internet", icon: "globe", name: "Koneksi internet", desc: "Ping ke 1.1.1.1 lewat Ethernet dan LTE (yang tersambung), lalu uji DNS."},
  {id: "tailscale", icon: "cloud", name: "Tailscale", desc: "Status VPN Tailscale, alamat NAS, dan perangkat lain yang online."},
  {id: "hotspot", icon: "hotspot", name: "Hotspot Wi-Fi", desc: "Profil hotspot, SSID, status, dan jumlah perangkat tersambung."},
  {id: "services", icon: "gear", name: "Layanan sistem", desc: "Status nas-web, nas-monitor, Samba, NetworkManager, dan Tailscale."},
  {id: "warning", icon: "warn", name: "Peringatan simulasi", desc: "Memunculkan peringatan palsu selama 60 detik di Status Sistem dan taskbar.", noAll: true},
 ],
 res: {}, busy: new Set(),
 render() {
  $("t_list").replaceChildren(...this.list.map(t => {
   const r = this.res[t.id], run = el("button", {className: "btn soft", disabled: this.busy.has(t.id)}, I("play"), this.busy.has(t.id) ? " Menguji…" : " Jalankan");
   run.onclick = () => this.run(t.id);
   const extra = t.id === "warning" && r && r.ok ? (() => { const b = el("button", {className: "btn soft", textContent: "Hentikan"}); b.onclick = () => this.run("warning_off"); return b })() : null;
   const chip = r ? el("span", {className: "tres " + (r.ok === true ? "ok" : r.ok === false ? "bad" : "warn"), textContent: r.ok === true ? "LULUS" : r.ok === false ? "GAGAL" : "CEK"}) : null;
   return el("div", {className: "tcard"},
    el("div", {className: "thead"}, I(t.icon, "admic"), el("div", {className: "nm2"}, el("div", {}, t.name, chip), el("div", {className: "st", textContent: t.desc})), extra, run),
    r ? el("div", {className: "tbody"}, kv(r.items), el("div", {className: "tms", textContent: (r.ms != null ? r.ms + " ms · " : "") + r.at})) : null);
  }));
  const done = this.list.filter(t => this.res[t.id] && !t.noAll), bad = done.filter(t => this.res[t.id].ok === false).length;
  $("t_sum").textContent = done.length ? `${done.length - bad} lulus/cek, ${bad} gagal` : "";
 },
 async run(id) {
  const t = this.list.find(x => x.id === id) || this.list.find(x => x.id === "warning");
  this.busy.add(t.id); this.render();
  let r;
  try {
   r = await post("/api/selftest", {test: id});
   if (id === "warning" || id === "warning_off") status();
  } catch (e) { r = {ok: false, items: [["Error", e.message]]} }
  r.at = new Date().toLocaleTimeString("id-ID");
  this.busy.delete(t.id); this.res[t.id] = id === "warning_off" ? {...r, ok: null} : r; this.render();
  return r;
 },
 async all() {
  const b = $("t_all"); b.disabled = true;
  for (const t of this.list) if (!t.noAll) await this.run(t.id);
  b.disabled = false;
 },
};
$("t_all").onclick = () => Tests.all();

/* ---------- Administrasi: hotspot, password, ambang peringatan (perlu password admin) ---------- */
const Admin = {
 data: null,
 PW: {key: "admin", label: "Password admin", type: "password", hint: "Sama dengan password untuk mematikan mode demo"},
 async load() {
  try { this.data = await api("/api/admin") } catch (e) { $("adm_rows").replaceChildren(el("span", {className: "st-bad", textContent: "Gagal memuat: " + e.message})); return }
  this.render();
 },
 row(icon, title, sub, run, label = "Ubah…") {
  const b = el("button", {className: "btn soft"}, I(label === "Ubah…" ? "m_edit" : "reboot"), " " + label); b.onclick = run;
  return el("div", {className: "svc adm"}, I(icon, "admic"), el("div", {className: "nm2"}, el("div", {textContent: title}), el("div", {className: "st"}, sub)), b);
 },
 render() {
  const d = this.data, h = d.hotspot || {}, L = d.limits;
  $("adm_rows").replaceChildren(
   this.row("hotspot", "Hotspot Wi-Fi", h.con ? [el("span", {className: "dot " + (h.active ? "ok" : "bad")}), `SSID "${h.ssid}" · ${h.active ? "aktif" : "tidak aktif"} · ${h.band}`] : "Profil hotspot tidak ditemukan", () => this.hotspot()),
   this.row("key", "Password login web", `Pengguna "${d.webUser}" · ` + (d.webPassChanged ? "sudah diganti lewat web" : "dari file layanan (NAS_WEB_PASS)"), () => this.pass("webpass")),
   this.row("shield", "Password admin", d.adminPassChanged ? "Sudah diganti lewat web" : "Dari file layanan (NAS_DEMO_PASS)", () => this.pass("adminpass")),
   this.row("reboot", "Antarmuka web (nas-web)", "Berjalan sejak " + new Date(d.webStarted * 1000).toLocaleString("id-ID", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}),
    () => this.restartWeb(), "Mulai ulang…"),
   this.row("sliders", "Ambang peringatan", `Suhu ${L.temp} °C · Lembap ${L.hum[0]}–${L.hum[1]}% · CPU ${L.cpu_temp} °C · Baterai ${L.batt}% · Sel ${L.cell} mV`, () => this.limits()));
 },
 async send(action, v, extra) { return post("/api/admin", {action, password: v.admin, ...extra}) },
 async hotspot() {
  const h = this.data.hotspot || {};
  if (!h.con) return uiAlert("Profil hotspot NetworkManager tidak ditemukan.\nAtur nama profilnya lewat NAS_HOTSPOT_CON di file layanan nas-web.", "Hotspot");
  const r = await uiForm({title: "Hotspot Wi-Fi", icon: "hotspot", color: "var(--mint)",
   intro: "Hotspot dinyalakan ulang dengan setelan baru, sehingga semua perangkat di hotspot (mungkin termasuk perangkat ini) terputus sebentar.",
   fields: [{key: "ssid", label: "Nama hotspot (SSID)", value: h.ssid, maxLength: 32},
    {key: "psk", label: "Password hotspot baru", type: "password", placeholder: "Kosongkan bila tidak diganti", hint: "8–63 karakter"},
    {key: "psk2", label: "Ulangi password hotspot", type: "password"}, this.PW],
   submit: async v => {
    if (!v.ssid) throw new Error("SSID tidak boleh kosong");
    if (v.psk && v.psk.length < 8) throw new Error("Password hotspot minimal 8 karakter");
    if (v.psk !== v.psk2) throw new Error("Ulangan password hotspot tidak sama");
    return this.send("hotspot", v, {ssid: v.ssid, psk: v.psk}) }});
  if (!r) return;
  if (!r.changed) return uiAlert("Tidak ada yang berubah.", "Hotspot");
  uiAlert(`Hotspot sedang dinyalakan ulang sebagai "${r.ssid}".\n\nBila perangkat ini tersambung lewat hotspot, sambungkan ulang ke "${r.ssid}" lalu muat ulang halaman ini (http://10.42.0.1).`, "Hotspot diperbarui");
  setTimeout(() => this.load(), 8000);
 },
 async pass(action) {
  const web = action === "webpass";
  const r = await uiForm({title: web ? "Password login web" : "Password admin", icon: web ? "key" : "shield", color: "var(--gold)",
   intro: web ? "Password untuk masuk ke antarmuka web (pengguna \"" + this.data.webUser + "\"). Setelah diganti, browser akan meminta login ulang. Password Samba tidak ikut berubah."
              : "Password admin dipakai untuk mematikan mode demo dan mengubah setelan administrasi.",
   fields: [{key: "new", label: "Password baru", type: "password", hint: "Minimal 6 karakter"}, {key: "new2", label: "Ulangi password baru", type: "password"},
    {...this.PW, label: web ? "Password admin" : "Password admin saat ini"}],
   submit: async v => {
    if (v.new.length < 6) throw new Error("Password baru minimal 6 karakter");
    if (v.new !== v.new2) throw new Error("Ulangan password tidak sama");
    return this.send(action, v, {new: v.new}) }});
  if (!r) return;
  if (web) { await uiAlert("Password login sudah diganti. Halaman akan dimuat ulang; masuk dengan password baru.", "Password login"); location.reload() }
  else { uiAlert("Password admin sudah diganti. Gunakan password baru untuk mematikan mode demo dan mengubah setelan administrasi.", "Password admin"); this.load() }
 },
 /** Sama dengan "sudo systemctl restart nas-web"; halaman dimuat ulang setelah server kembali. */
 async restartWeb() {
  const r = await uiForm({title: "Mulai ulang antarmuka web", icon: "reboot", color: "var(--gold)", ok: "Mulai ulang",
   intro: "Layanan nas-web dimulai ulang (sama dengan sudo systemctl restart nas-web). Antarmuka web terputus beberapa detik, lalu halaman dimuat ulang otomatis. Samba, hotspot, dan nas_monitor tidak terpengaruh.",
   fields: [this.PW], submit: v => this.send("restartweb", v)});
  if (!r) return;
  const box = el("p", {className: "pre", textContent: "Menunggu antarmuka web kembali…"});
  modal({title: "Memulai ulang…", icon: "reboot", color: "var(--gold)", body: box, buttons: []});
  const t0 = Date.now();
  await new Promise(res => setTimeout(res, 2500));
  while (Date.now() - t0 < 90000) {
   try { const d = await api("/api/admin"); if (d.webStarted !== r.started) return location.reload() } catch (_) {}
   box.textContent = "Menunggu antarmuka web kembali… " + Math.round((Date.now() - t0) / 1000) + " detik";
   await new Promise(res => setTimeout(res, 1500));
  }
  box.textContent = "Antarmuka web belum kembali setelah 90 detik. Periksa dengan: systemctl status nas-web";
 },
 async limits() {
  const L = this.data.limits, D0 = this.data.limitDefault;
  const F = (key, label, value, unit, min, max, step = 1) => ({key, label: label + " (" + unit + ")", type: "number", value, min, max, step, half: true});
  const fields = [F("temp", "Suhu udara maks.", L.temp, "°C", 20, 60, .5), F("cpu_temp", "Suhu CPU maks.", L.cpu_temp, "°C", 50, 85),
   F("hum_lo", "Kelembapan min.", L.hum[0], "%", 0, 60), F("hum_hi", "Kelembapan maks.", L.hum[1], "%", 40, 100),
   F("batt", "Baterai lemah", L.batt, "%", 5, 50),
   F("cell", "Selisih antarsel maks.", L.cell, "mV", 50, 1000, 10), this.PW];
  const r = await uiForm({title: "Ambang peringatan", icon: "sliders", color: "var(--amber)",
   intro: "Nilai di luar batas ini memunculkan peringatan di jendela Status Sistem dan taskbar.", fields,
   extra: [{label: "Isi nilai bawaan", run: inp => { Object.assign(inp.temp, {value: D0.temp}); inp.hum_lo.value = D0.hum[0]; inp.hum_hi.value = D0.hum[1];
    inp.cpu_temp.value = D0.cpu_temp; inp.batt.value = D0.batt; inp.cell.value = D0.cell }}],
   submit: async v => {
    const n = k => { const x = Number(v[k]); if (v[k] === "" || !isFinite(x)) throw new Error("Semua ambang harus berupa angka"); return x };
    const lim = {temp: n("temp"), hum: [n("hum_lo"), n("hum_hi")], cpu_temp: n("cpu_temp"), batt: n("batt"), cell: n("cell")};
    if (lim.hum[0] >= lim.hum[1]) throw new Error("Kelembapan min. harus lebih kecil dari maks.");
    return this.send("limits", v, {limits: lim}) }});
  if (!r) return;
  this.data.limits = r.limits; this.render(); status();
 },
};
/** Terapkan mode demo ke seluruh halaman. Elemen ber-class "nodemo" disembunyikan lewat CSS. */
function setDemo(v) {
 if (v === DEMO) return;
 DEMO = v; document.body.classList.toggle("demo", v); SET.demo = v;
 renderDemo(); if (WM.visible("control")) { loadServices(); Ctl.show() }
 if (v) for (const o of document.querySelectorAll(".overlay")) if (o.querySelector(".uiform")) o.querySelector(".window-header .wbtn.close")?.click();   // formulir administrasi yang terbuka ditutup
 buildDesktop(); if (!$("appmenu").hidden) showAppMenu();
 const tw = WM.get("trash"); if (v && tw && tw.open) tw.close();          // Tempat Sampah disembunyikan saat demo
 FileManager.each(f => f.showHidden ? f.reloadView() : f.render());   // daftar file berubah bila item tersembunyi sedang ditampilkan
}
/** true bila path berada di (atau berisi) folder abadi dan mode demo aktif */
function isKept(p) {
 if (!DEMO) return false;
 return (SET.demoKeep || []).some(k => p === k || p.startsWith(k + "/") || k.startsWith(p + "/"));
}
function renderKeep() {
 const keep = SET.demoKeep || [];
 $("keep_list").replaceChildren(...(keep.length ? keep.map(k => {
  const x = el("button", {className: "chipx", title: "Hapus dari daftar", disabled: DEMO}, I("close"));
  x.onclick = () => saveKeep(keep.filter(z => z !== k));
  return el("span", {className: "chip"}, I("folder", "k-folder"), el("a", {textContent: "/" + k, onclick: () => App.launch("files", {path: k})}), DEMO ? null : x) })
  : [el("span", {className: "muted", textContent: "Belum ada. Folder abadi = isinya tidak bisa dihapus, dipindah, atau diganti nama selama mode demo."})]));
 $("keep_add").disabled = DEMO;
 $("keep_note").textContent = DEMO ? "Daftar ini terkunci selama mode demo berjalan." : "Atur sebelum mengaktifkan mode demo. Menambah file baru ke folder abadi tetap boleh.";
}
async function saveKeep(list) {
 try { SET = await post("/api/settings", {demoKeep: list}); renderKeep(); FileManager.each(f => f.render()) } catch (e) { uiAlert(e.message, "Gagal") }
}
$("keep_add").onclick = async () => {
 const p = await chooser({title: "Pilih folder abadi", mode: "folder"});
 if (p == null) return;
 if (!p) return uiAlert("Folder utama (Share) tidak bisa dijadikan folder abadi. Pilih subfolder.", "Folder abadi");
 saveKeep([...(SET.demoKeep || []), p]);
};
function renderDemo() {
 renderKeep();
 $("demo_state").replaceChildren(DEMO ? el("b", {className: "st-warn", textContent: "Aktif"}) : el("b", {textContent: "Nonaktif"}));
 $("demo_btn").replaceChildren(I(DEMO ? "lock" : "demo"), DEMO ? " Matikan mode demo…" : " Aktifkan mode demo");
 $("demo_btn").className = "btn" + (DEMO ? " soft" : "");
 $("demo_btn").disabled = !!(DEMO && SET.demoForced);
 $("demo_lock").hidden = !(DEMO && SET.demoForced);
}
$("demo_btn").onclick = async () => {
 let body = {demo: !DEMO};
 if (DEMO) {
  const pw = await uiPrompt("Masukkan password admin untuk keluar dari mode demo:", "", "Matikan mode demo", {type: "password", icon: "lock"});
  if (pw == null) return; body.password = pw;
 } else {
  const keep = SET.demoKeep || [];
  if (!await uiConfirm("Aktifkan mode demo di semua perangkat?\n\n• Kontrol daya, restart layanan, dan Tempat Sampah disembunyikan.\n• Folder abadi: " + (keep.length ? keep.map(k => "/" + k).join(", ") : "(belum ada)") +
   "\n• Untuk mematikannya diperlukan password admin (bukan password login).", {ok: "Aktifkan"})) return;
 }
 try { SET = await post("/api/settings", body); setDemo(!!SET.demo) } catch (e) { uiAlert(e.message, "Gagal") }
};
async function loadServices() {
 try {
  const {services} = await api("/api/services");
  $("svcs").replaceChildren(...services.map(s => {
   const b = el("button", {className: "btn soft nodemo"}, I("reboot"), " Mulai ulang");
   b.onclick = async () => {
    if (s.id === "samba" && !await uiConfirm("Klien yang sedang menyalin file lewat Samba akan terputus sebentar. Lanjutkan?", {ok: "Mulai ulang"})) return;
    if (s.id === "lte" && !await uiConfirm("Koneksi internet LTE akan terputus beberapa detik. Lanjutkan?", {ok: "Sambung ulang"})) return;
    b.disabled = true; b.textContent = "Memproses…";
    try { await post("/api/service", {id: s.id}) } catch (e) { uiAlert(e.message, "Gagal: " + s.label) }
    loadServices() };
   return el("div", {className: "svc"}, el("div", {className: "nm2"}, el("div", {textContent: s.label}),
    el("div", {className: "st"}, el("span", {className: "dot " + (s.ok ? "ok" : "bad")}), (s.ok ? "aktif · " : "bermasalah · ") + s.state)), b) }));
 } catch (e) { $("svcs").textContent = "Gagal memuat: " + e.message }
}
async function power(action) {
 hideMenu();
 if (DEMO) return uiAlert("Kontrol daya dinonaktifkan selama mode demo.", "Mode demo");
 const off = action === "shutdown";
 if (!await uiConfirm(off ? "Matikan NAS sekarang?\n\nSemua transfer file akan terhenti. Sekitar 30 detik setelah sistem mati, UPS memutus daya. Untuk menyalakan lagi, toggle sakelar UPS atau colok charger."
  : "Mulai ulang NAS sekarang?\n\nWeb ini akan terputus sekitar 1 menit, lalu dimuat ulang otomatis.", {title: off ? "Matikan NAS" : "Mulai ulang NAS", ok: off ? "Matikan" : "Mulai ulang", danger: true})) return;
 try { await post("/api/power", {action}) } catch (e) { return uiAlert(e.message, "Gagal") }
 document.body.append(el("div", {className: "powerscreen"}, el("div", {}, el("div", {className: "big"}, I(off ? "power" : "reboot")),
  el("h2", {textContent: off ? "NAS sedang dimatikan…" : "NAS sedang dimulai ulang…"}),
  el("p", {textContent: off ? "Aman dicabut setelah UPS memutus daya (kipas berhenti dan LED modem padam). Halaman ini bisa ditutup." : "Halaman akan dimuat ulang otomatis setelah NAS kembali menyala."}))));
 if (!off) { await sleep(20000); for (;;) { try { await fetch("/api/status", {cache: "no-store"}).then(r => { if (!r.ok) throw 0 }); location.reload(); return } catch (_) { await sleep(4000) } } }
}
$("b_reboot").onclick = () => power("reboot"); $("b_shutdown").onclick = () => power("shutdown");

/* =====================================================================
   11. APLIKASI: TAMPILAN (tema & wallpaper)
   ===================================================================== */
App.define({id: "theme", title: "Tampilan", icon: "theme", color: "var(--mint)",
 el: "app-theme", win: {x: 250, y: 60, w: 620, h: 660}, onShow: () => renderThemeApp()});
// Tiap tema: warna aksen + warna latar jendela (v) + parameter pemandangan wallpaper (w).
const THEMES = {
 senja:{name:"Senja",v:{amber:"#FFB46B",coral:"#FF8A65",rose:"#F2668B",peach:"#FFD3A5",gold:"#FFD36E",dusk:"#8FA2E8",mauve:"#C597DB",mint:"#9BE3B0",bg:"#2a1b2e",bg2:"#21152a",ink:"#1c1222",white:"#fff6ef",p:"#c9aeb4"},
  w:{sky:["#1e0f33","#5b2463","#c8456e","#ff8a5c","#ffc27a"],sun:["#ffe08a","#ff6f61"],glow:"255,190,110",hills:["#a2416f","#7d2f63","#5a2357","#3d1a46","#261231"],stars:true,stripes:true,pos:1,size:.2}},
 fajar:{name:"Fajar",v:{amber:"#F7B2C1",coral:"#F49AC2",rose:"#E86A92",peach:"#FBD3C4",gold:"#F6D49A",dusk:"#9DB8F2",mauve:"#C3A6F0",mint:"#A8E6CF",bg:"#2a2340",bg2:"#211b33",ink:"#1d1729",white:"#fff7fb",p:"#bfb3cf"},
  w:{sky:["#2b2a5c","#5f5aa2","#b98bd1","#f3a8c0","#ffd6c2"],sun:["#fff1d6","#ffb8a8"],glow:"255,214,200",hills:["#8f7cc4","#6f5fa8","#55478c","#3c3270","#2a2350"],stars:true,stripes:false,pos:1,size:.18}},
 samudra:{name:"Samudra",v:{amber:"#6FD3E0",coral:"#5BB8F5",rose:"#F2789A",peach:"#9FE7E0",gold:"#F7D46B",dusk:"#8FA8F0",mauve:"#B39DF2",mint:"#7FE3B8",bg:"#132a36",bg2:"#0e1f29",ink:"#06161d",white:"#f0fbff",p:"#9fbdc8"},
  w:{sky:["#04121f","#0b3550","#17698a","#3fa6b8","#9fe0d6"],sun:["#fffbe0","#bdf4ff"],glow:"190,240,255",hills:["#1b7a93","#14607a","#0e4a61","#0a3549","#062433"],stars:true,stripes:false,pos:.55,size:.1}},
 hutan:{name:"Hutan",v:{amber:"#B8D86B",coral:"#E8A15A",rose:"#E86F6F",peach:"#E9D8A6",gold:"#F2D16B",dusk:"#7FB8D8",mauve:"#B9A3D9",mint:"#7ED6A0",bg:"#1d2a22",bg2:"#16201a",ink:"#0f1711",white:"#f4fbf2",p:"#a9bca9"},
  w:{sky:["#0f2a2a","#1f4f43","#5c8a5c","#c9c27a","#f2dd9a"],sun:["#fff3b0","#f6c76a"],glow:"255,230,150",hills:["#4f7d4a","#3d6a3e","#2d5532","#1f4026","#132b19"],stars:false,stripes:false,pos:.9,size:.16}},
 malam:{name:"Malam",v:{amber:"#9AA8FF",coral:"#C08CFF",rose:"#FF7AB6",peach:"#C7CCFF",gold:"#FFE08A",dusk:"#7CC4FF",mauve:"#B6A0FF",mint:"#8BE9C9",bg:"#171a33",bg2:"#111327",ink:"#0b0c1a",white:"#f3f4ff",p:"#a3a7cc"},
  w:{sky:["#05060f","#0d1030","#1c1f55","#30307a","#4a3f8a"],sun:["#f4f1ff","#c9c6f5"],glow:"200,200,255",hills:["#2c2a66","#232156","#1a1946","#121236","#0b0b24"],stars:true,stripes:false,pos:.38,size:.09}},
 sakura:{name:"Sakura",v:{amber:"#FFB3C8",coral:"#FF8FB1",rose:"#E8577E",peach:"#FFD1DC",gold:"#FFE3A3",dusk:"#A9B8FF",mauve:"#D7A6E8",mint:"#A6E3C9",bg:"#2e1f2b",bg2:"#241823",ink:"#1f121b",white:"#fff5f8",p:"#cbb0bf"},
  w:{sky:["#3a1f3d","#7a3b6b","#d0729a","#f6b0c4","#fde2e7"],sun:["#fff4f6","#ffc2d1"],glow:"255,210,225",hills:["#c26a92","#9d4f78","#7a3a5e","#562844","#38192c"],stars:false,stripes:true,pos:1,size:.18}},
 grafit:{name:"Grafit",v:{on:"#8AB4F8",amber:"#E0E0E0",coral:"#BDBDBD",rose:"#FF6B6B",peach:"#D6D6D6",gold:"#F0C674",dusk:"#8AB4F8",mauve:"#B5A7E8",mint:"#8FD9A8",bg:"#1f1f22",bg2:"#18181b",ink:"#121214",white:"#f5f5f5",p:"#a5a5ad"},
  w:{sky:["#0c0c0e","#1a1a1f","#2a2a31","#3a3a42","#4a4a54"],sun:["#e8e8e8","#9a9aa3"],glow:"220,220,230",hills:["#3b3b43","#313138","#27272d","#1d1d22","#141417"],stars:true,stripes:true,pos:1,size:.16}},
 kopi:{name:"Kopi",v:{amber:"#E3B07A",coral:"#E08F6A",rose:"#E2697A",peach:"#F0CFAE",gold:"#EBC77A",dusk:"#9DB2D6",mauve:"#C3A3C9",mint:"#A7D8B0",bg:"#2b211c",bg2:"#221a16",ink:"#1a1210",white:"#fbf3ec",p:"#c4b2a5"},
  w:{sky:["#140c09","#2e1a12","#5a3322","#9a5a36","#d8955e"],sun:["#ffe2b8","#e9a066"],glow:"240,180,120",hills:["#6b3f2a","#563222","#43271b","#311c14","#22130e"],stars:true,stripes:false,pos:1,size:.17}},
 aurora:{name:"Aurora",v:{amber:"#7EF0C4",coral:"#6FD0F0",rose:"#F27BA8",peach:"#B5F2DC",gold:"#F2E27A",dusk:"#8AA6F5",mauve:"#C29BF5",mint:"#8EF0A6",bg:"#13222a",bg2:"#0e1a20",ink:"#061114",white:"#effcf8",p:"#9cc0b9"},
  w:{sky:["#030b12","#062033","#0c3a4a","#13605e","#2aa38a"],sun:["#e8fff6","#8af0c8"],glow:"120,240,200",hills:["#11473f","#0d3a35","#0a2e2b","#072221","#041716"],stars:true,stripes:false,pos:.42,size:.08}},
 // tema terang: aksen sengaja lebih gelap (kontras ≥ 4:1 terhadap latar terang dan terhadap teks putih di atasnya)
 pagi:{name:"Pagi",light:true,v:{amber:"#B4517A",coral:"#C14E6A",rose:"#B42F4C",peach:"#A85E3C",gold:"#8A6A00",dusk:"#3D67C4",mauve:"#7A52C4",mint:"#1F7D55",bg:"#f8f5fb",bg2:"#ede7f5",ink:"#ffffff",white:"#2b2238",p:"#665c78"},
  w:{sky:["#9ec5f0","#bcd6f5","#e3d9f2","#f8d9e0","#fde8da"],sun:["#fffaf0","#ffd2b0"],glow:"255,235,215",hills:["#d6c8ee","#c6b6e4","#b6a6d9","#a898cf","#9b8bc4"],stars:false,stripes:false,pos:1,size:.18}},
 kertas:{name:"Kertas",light:true,v:{on:"#2F63C9",amber:"#5B6573",coral:"#A8583E",rose:"#B5333F",peach:"#8C6448",gold:"#7F6A12",dusk:"#3A66B0",mauve:"#7258A8",mint:"#2E7A50",bg:"#f6f4f0",bg2:"#ebe8e2",ink:"#ffffff",white:"#24221f",p:"#666159"},
  w:{sky:["#e4e0d8","#ebe7e0","#f1ede6","#f0e9de","#ebe1d1"],sun:["#ffffff","#e6d9c3"],glow:"255,250,240",hills:["#d9d3c7","#cfc8bb","#c5bdaf","#bbb2a3","#b1a797"],stars:false,stripes:true,pos:1,size:.16}},
 matcha:{name:"Matcha",light:true,v:{amber:"#4F7F2A",coral:"#B5522F",rose:"#B33246",peach:"#9B6335",gold:"#806A00",dusk:"#2F6E9E",mauve:"#7356AD",mint:"#2C7A47",bg:"#f3f6ee",bg2:"#e4ebda",ink:"#ffffff",white:"#1f2a1f",p:"#5a6857"},
  w:{sky:["#cfe6d2","#dcedd5","#ecf3d6","#f6f1d2","#faf0d8"],sun:["#fffbe6","#ffe2a0"],glow:"255,245,200",hills:["#b9dba8","#a8cf98","#98c389","#88b67b","#7aa96e"],stars:false,stripes:false,pos:.8,size:.15}}};
let SET = {theme: "fajar", wallpaper: null, wpFit: "cover", wpPos: "center", wpDim: .15, wpAnim: true, demo: false};
const theme = () => THEMES[SET.theme] || THEMES.fajar;
/** Terapkan tema. fade = transisi warna halus (dipakai saat pengguna mengganti palet). */
function applyTheme(fade = false) {
 const v = theme().v, r = document.documentElement.style, root = document.documentElement;
 if (fade && !REDUCED) {
  root.classList.add("theme-fade"); clearTimeout(applyTheme._t); applyTheme._t = setTimeout(() => root.classList.remove("theme-fade"), 700);
  const c = $("wall"), f = $("wallfade");                // wallpaper lama memudar di atas yang baru
  if (!c.hidden && c.width) { f.width = c.width; f.height = c.height; f.style.cssText = c.style.cssText; f.getContext("2d").drawImage(c, 0, 0); f.hidden = false;
   anim(f, [{opacity: 1}, {opacity: 0}], {duration: 650, easing: "ease"}).then(() => { f.hidden = true }) }
 }
 for (const k of ["amber","coral","rose","peach","gold","dusk","mauve","mint","ink","white","p"]) r.setProperty("--" + k, v[k]);
 r.setProperty("--on", v.on || v.amber);   // warna tombol "aktif" (Grafit memakai biru agar beda jelas dari putih)
 r.setProperty("--window-bg", v.bg); r.setProperty("--window-bg-2", v.bg2);
 root.classList.toggle("light", !!theme().light);
 if (hData && WM.visible("history")) drawHistory();   // warna garis grafik ikut tema
 r.setProperty("--taskbar-bg", `color-mix(in srgb,${v.bg2} 88%,transparent)`);
 document.querySelector('meta[name="theme-color"]').content = v.bg;
 drawWall();
}
/* pemandangan bawaan tema (digambar di canvas) */
function hash(i, s) { let h = (i * 374761393 + s * 668265263) | 0; h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) / 4294967296 }
function noise(x, s) { const i = Math.floor(x), f = x - i, t = f * f * (3 - 2 * f), a = hash(i, s); return a + (hash(i + 1, s) - a) * t }
function scene(g, W, Hh, w) {
 const hz = Hh * .66;
 const sky = g.createLinearGradient(0, 0, 0, hz); [0, .35, .68, .9, 1].forEach((p, i) => sky.addColorStop(p, w.sky[i]));
 g.fillStyle = sky; g.fillRect(0, 0, W, Hh);
 if (w.stars) { let sd = 11; const r = () => (sd = sd * 16807 % 2147483647) / 2147483647; g.fillStyle = "#fff4ea";
  for (let k = 0; k < 110; k++) { const x = r() * W, y = r() * hz * .55, s = r() * 1.2 + .3; g.globalAlpha = (.15 + r() * .55) * (1 - y / (hz * .55)); g.beginPath(); g.arc(x, y, s, 0, 7); g.fill() } g.globalAlpha = 1 }
 const R = Math.min(W, Hh) * w.size, sx = W * .5, sy = w.pos >= 1 ? hz - R * .15 : hz * w.pos;
 const glow = g.createRadialGradient(sx, sy, R * .6, sx, sy, R * 2.8); glow.addColorStop(0, `rgba(${w.glow},.5)`); glow.addColorStop(1, `rgba(${w.glow},0)`);
 g.fillStyle = glow; g.fillRect(0, 0, W, Hh);
 g.save(); g.beginPath(); g.arc(sx, sy, R, 0, 7); g.clip();
 const sun = g.createLinearGradient(0, sy - R, 0, sy + R); sun.addColorStop(0, w.sun[0]); sun.addColorStop(1, w.sun[1]); g.fillStyle = sun; g.fillRect(sx - R, sy - R, R * 2, R * 2);
 if (w.stripes) { g.fillStyle = sky; for (let k = 0; k < 7; k++) { const y = sy + R * (.05 + k * .14); g.fillRect(sx - R, y, R * 2, 1.5 + k * 1.6) } }
 g.restore();
 w.hills.forEach((col, i) => {
  const base = hz - (Hh - hz) * .1 + (Hh - hz) * i * .17; g.fillStyle = col; g.beginPath(); g.moveTo(0, Hh);
  for (let x = 0; x <= W + 10; x += 10) { const n = .65 * noise(x * .0018, i + 3) + .35 * noise(x * .006, i + 40); g.lineTo(x, base - n * Hh * .16 * (1 - i * .12)) }
  g.lineTo(W, Hh); g.closePath(); g.fill();
 });
}
/* Wallpaper gambar:
   - wpAnim aktif  → <img id="wallimg"> (GIF/WebP animasi ikut bergerak)
   - wpAnim mati   → digambar sekali ke canvas (frame diam, lebih hemat baterai HP)
   Peredup memakai warna latar tema (gradasi bg2 → bg), bukan hitam. */
let wpStatic = null, wpStaticPath = null, wpFailed = null;
function dimFill(g, W, Hh) {
 const v = theme().v, gr = g.createLinearGradient(0, 0, 0, Hh); gr.addColorStop(0, v.bg2); gr.addColorStop(1, v.bg);
 g.globalAlpha = SET.wpDim; g.fillStyle = gr; g.fillRect(0, 0, W, Hh); g.globalAlpha = 1;
}
/* perataan wallpaper: [x, y] 0 = kiri/atas, .5 = tengah, 1 = kanan/bawah */
const WP_ALIGN = {center: [.5, .5], top: [.5, 0], bottom: [.5, 1], left: [0, .5], right: [1, .5]};
const WP_POS = {center: "center", top: "center top", bottom: "center bottom", left: "left center", right: "right center"};
function drawWall() {
 const c = $("wall"), img = $("wallimg"), dim = $("walldim"), dpr = Math.min(devicePixelRatio || 1, 2), W = innerWidth, Hh = innerHeight;
 const v = theme().v, wp = SET.wallpaper && SET.wallpaper !== wpFailed ? SET.wallpaper : null;
 dim.style.background = `linear-gradient(${v.bg2},${v.bg})`; dim.style.opacity = SET.wpDim;
 if (wp && SET.wpAnim !== false) {
  if (img.dataset.p !== wp) {
   img.dataset.p = wp; img.hidden = true;
   img.onload = () => { if (img.dataset.p === SET.wallpaper) { img.hidden = false; c.hidden = true; dim.hidden = false } };
   img.onerror = () => { wpFailed = wp; img.dataset.p = ""; drawWall() };
   img.src = fileUrl(wp, true);
  } else if (img.complete && img.naturalWidth) { img.hidden = false; c.hidden = true; dim.hidden = false }
  img.className = "fit-" + SET.wpFit; img.style.backgroundColor = v.bg2; img.style.objectPosition = WP_POS[SET.wpPos] || "center";
  return;
 }
 img.hidden = true; dim.hidden = true; c.hidden = false;
 c.width = W * dpr; c.height = Hh * dpr; c.style.width = W + "px"; c.style.height = Hh + "px";
 const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
 if (wp) {
  if (wpStaticPath !== wp) { wpStaticPath = wp; wpStatic = new Image(); wpStatic.onload = drawWall; wpStatic.onerror = () => { wpFailed = wp; drawWall() }; wpStatic.src = fileUrl(wp, true) }
  if (wpStatic && wpStatic.complete && wpStatic.naturalWidth) {
   const iw = wpStatic.naturalWidth, ih = wpStatic.naturalHeight;
   const s = SET.wpFit === "contain" ? Math.min(W / iw, Hh / ih) : SET.wpFit === "center" ? 1 : Math.max(W / iw, Hh / ih);
   g.fillStyle = v.bg2; g.fillRect(0, 0, W, Hh);
   const [ax, ay] = WP_ALIGN[SET.wpPos] || [.5, .5];
   g.drawImage(wpStatic, (W - iw * s) * ax, (Hh - ih * s) * ay, iw * s, ih * s);
   if (SET.wpDim > 0) dimFill(g, W, Hh);
   return;
  }
 }
 scene(g, W, Hh, theme().w);
}
async function saveSettings(patch) {
 const old = SET.theme;
 try { SET = await post("/api/settings", patch) } catch (e) { uiAlert(e.message, "Gagal menyimpan pengaturan"); return }
 wpFailed = null; applyTheme(old !== SET.theme); if (WM.visible("theme")) renderThemeApp();
}
function setWallpaper(p) { saveSettings({wallpaper: p}) }
let dimSlider = null;
function renderThemeApp() {
 const card = ([id, t]) => {
  const sky = el("div", {className: "sky", style: `background:linear-gradient(${t.w.sky.join(",")}),${t.w.hills[0]}`});
  sky.append(el("div", {style: `position:absolute;left:0;right:0;bottom:0;height:34%;background:linear-gradient(${t.w.hills[1]},${t.w.hills[4]})`}));
  const b = el("button", {className: "theme" + (SET.theme === id ? " on" : "")}, sky,
   el("div", {className: "sw"}, ...["amber", "coral", "rose", "dusk", "mint"].map(k => el("i", {style: "background:" + t.v[k]}))),
   el("div", {className: "tn"}, el("span", {textContent: t.name}), SET.theme === id ? I("ok") : ""));
  b.onclick = () => saveSettings({theme: id}); return b };
 const all = Object.entries(THEMES), grp = (label, list) => [el("div", {className: "tgroup", textContent: label}), ...list.map(card)];
 $("themes").replaceChildren(...grp("Gelap", all.filter(([, t]) => !t.light)), ...grp("Terang", all.filter(([, t]) => t.light)));
 const wp = SET.wallpaper, v = theme().v;
 $("wp_name").textContent = wp ? "Gambar: /" + wp + (wpFailed === wp ? " (tidak ditemukan)" : "") : "Pemandangan bawaan tema " + theme().name;
 $("wp_thumb").style.backgroundImage = wp ? `url("${fileUrl(wp, true)}")` : "";
 $("wp_thumb").style.setProperty("--dimc", `linear-gradient(${v.bg2},${v.bg})`); $("wp_thumb").style.setProperty("--dim", SET.wpDim);
 $("wp_thumb").classList.toggle("img", !!wp);
 $("wp_thumb").firstChild.textContent = wp ? "" : "Pemandangan";
 $("wp_default").disabled = !wp; $("wp_opts").style.display = wp ? "grid" : "none";
 $("ptr_drag").checked = Pointer.dragScroll; $("ptr_one").checked = Pointer.oneClick;
 $("wp_fit").value = SET.wpFit; $("wp_pos").value = SET.wpPos || "center"; $("wp_anim").checked = SET.wpAnim !== false;
 $("wp_thumb").style.backgroundPosition = WP_POS[SET.wpPos] || "center";
 if (!dimSlider) { dimSlider = slider({onSeek: (f, done) => { SET.wpDim = f * .8; drawWall(); $("wp_thumb").style.setProperty("--dim", SET.wpDim); if (done) saveSettings({wpDim: SET.wpDim}) }, tip: f => Math.round(f * 80) + "%"}); $("wp_dim").append(dimSlider.el) }
 dimSlider.set(SET.wpDim / .8);
}
$("wp_pick").onclick = async () => { const p = await chooser({title: "Pilih gambar wallpaper (GIF animasi didukung)", mode: "image", start: parentOf(SET.wallpaper || "")}); if (p) setWallpaper(p) };
$("wp_default").onclick = () => setWallpaper(null);
$("wp_fit").onchange = e => saveSettings({wpFit: e.target.value});
$("wp_pos").onchange = e => saveSettings({wpPos: e.target.value});
$("wp_anim").onchange = e => saveSettings({wpAnim: e.target.checked});
$("ptr_drag").onchange = e => Pointer.set("dragScroll", e.target.checked);
$("ptr_one").onchange = e => Pointer.set("oneClick", e.target.checked);

/* =====================================================================
   12. APLIKASI: PENGELOLA FILE (bisa banyak jendela)
   ===================================================================== */
// Papan klip dipakai bersama semua jendela: potong di satu jendela, tempel di jendela lain.
let CLIP = null;                                  // {mode: "cut"|"copy", items: [path, ...]}
function setClip(c) { CLIP = c; FileManager.each(f => f.refresh()) }

class FileManager {
 static all = new Set();
 static each(fn) { for (const f of this.all) fn(f) }
 /** Muat ulang semua jendela yang sedang membuka salah satu folder ini (atau semua bila kosong) */
 static reloadFolders(folders) { const s = folders ? new Set(folders) : null; this.each(f => { if (!s || f.searchQ !== null || s.has(f.cwd)) f.reloadView() }) }

 constructor(win, path = "") {
  this.win = win; this.node = win.body.firstElementChild;
  const q = c => this.node.querySelector("." + c);
  this.$ = {up: q("f-up"), crumbs: q("f-crumbs"), q: q("f-q"), sort: q("f-sort"), sortdir: q("f-sortdir"), views: q("f-views"),
   hidden: q("f-hidden"), newwin: q("f-newwin"), mk: q("f-mk"), pick: q("f-pick"), pickdir: q("f-pickdir"), upl: q("f-upl"), dl: q("f-dl"), cut: q("f-cut"), copy: q("f-copy"),
   paste: q("f-paste"), ren: q("f-ren"), del: q("f-del"), prop: q("f-prop"), selinfo: q("f-selinfo"), clipinfo: q("f-clipinfo"), upinfo: q("f-upinfo"),
   searchinfo: q("f-searchinfo"), endsearch: q("f-endsearch"), dhead: q("dhead"), wrap: q("viewwrap"), view: q("fview"), empty: q("fempty")};
  this.cwd = path; this.entries = []; this.list = []; this.sel = new Set(); this.anchor = null;
  this.view = store("nas_view") || (coarse ? "icons" : "details");
  this.sortBy = store("nas_sort") || {k: "name", d: 1};
  this.showHidden = !!store("nas_hidden");
  this.searchQ = null; this.filterQ = "";
  FileManager.all.add(this);
  this.wire();
  this.load(path);
  Uploads.renderInfo();
 }
 destroy() { FileManager.all.delete(this) }

 /* ----- memuat folder & pencarian ----- */
 setEntries(arr) { this.entries = arr.map(f => ({...f, p: f.p || join(this.cwd, f.name)})) }
 async load(path) {
  if (path !== this.cwd || this.searchQ !== null) { this.sel.clear(); this.anchor = null }
  this.cwd = path; this.searchQ = null; this.filterQ = ""; this.$.q.value = "";
  const parts = path ? path.split("/") : [];
  this.$.crumbs.replaceChildren(el("a", {textContent: "Share", onclick: () => this.load("")}),
   ...parts.flatMap((p, i) => [" / ", el("a", {textContent: p, onclick: () => this.load(parts.slice(0, i + 1).join("/"))})]));
  this.win.setTitle(path ? baseName(path) + " — File" : "Pengelola File", path ? baseName(path) : "File");
  try {
   const r = await api("/api/files?path=" + enc(path) + (this.hid() ? "&hidden=1" : ""));
   if (r.thumbs) THUMBS = r.thumbs;
   if (this.cwd !== path) return;                  // folder lain sudah dibuka selagi menunggu
   this.setEntries(r.entries);
   for (const n of [...this.sel]) if (!this.entries.some(f => f.p === n)) this.sel.delete(n);
  } catch (e) {
   this.entries = [];
   if (e.status === 404 && path) { return this.load(parentOf(path)) }   // folder sudah tidak ada: naik satu tingkat
   uiAlert(e.message, "Gagal memuat folder");
  }
  this.render(); WM.save();
 }
 async runSearch(q) {
  q = q.trim(); if (!q) return;
  this.$.searchinfo.textContent = "Mencari \"" + q + "\"…"; this.node.classList.add("searching");
  try {
   const r = await api("/api/search?path=" + enc(this.cwd) + "&q=" + enc(q) + (this.hid() ? "&hidden=1" : ""));
   this.searchQ = q; this.filterQ = ""; this.sel.clear(); this.setEntries(r.entries);
   this.$.searchinfo.textContent = `${r.entries.length}${r.limited ? "+" : ""} hasil untuk "${q}" di /${this.cwd}` + (r.limited ? " (dibatasi)" : "");
  } catch (e) { uiAlert(e.message, "Pencarian gagal") }
  this.render();
 }
 up() { if (this.searchQ !== null) return this.load(this.cwd); if (this.cwd) this.load(parentOf(this.cwd)) }
 reloadView() { this.searchQ !== null ? this.runSearch(this.searchQ) : this.load(this.cwd) }

 /* ----- tampilan ----- */
 sorted(arr) {
  const k = this.sortBy.k, d = this.sortBy.d, typ = f => f.dir ? "" : ext(f.name);
  return [...arr].sort((a, b) => { if (a.dir !== b.dir) return a.dir ? -1 : 1; let r = 0;
   if (k === "size") r = (a.size || 0) - (b.size || 0); else if (k === "mtime") r = a.mtime - b.mtime; else if (k === "type") r = typ(a).localeCompare(typ(b));
   if (!r) r = a.name.localeCompare(b.name, "id", {numeric: true, sensitivity: "base"}); return r * d });
 }
 render() {
  const $ = this.$, srch = this.searchQ !== null;
  this.node.className = "app-files v-" + this.view + (srch ? " searching" : "") + (this.sel.size ? " selecting" : "");
  $.views.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === this.view));
  $.hidden.classList.toggle("on", this.showHidden); $.hidden.replaceChildren(I(this.showHidden ? "shown" : "hidden"));
  $.hidden.title = this.showHidden ? "Sembunyikan file & folder tersembunyi" : "Tampilkan file & folder tersembunyi (mis. .thumbs)";
  $.sort.value = this.sortBy.k; $.sortdir.replaceChildren(I(this.sortBy.d > 0 ? "sortup" : "sortdown"));
  $.dhead.querySelectorAll(".sk").forEach(s => { s.classList.toggle("on", s.dataset.k === this.sortBy.k);
   const base = s.dataset.k === "type" && srch ? "Lokasi" : s.dataset.label || (s.dataset.label = s.textContent);
   s.textContent = base + (s.dataset.k === this.sortBy.k ? (this.sortBy.d > 0 ? " ↑" : " ↓") : "") });
  const q = this.filterQ.toLowerCase();
  this.list = this.sorted(q ? this.entries.filter(f => f.name.toLowerCase().includes(q)) : this.entries);
  $.empty.hidden = this.list.length > 0;
  $.empty.textContent = srch ? "Tidak ada hasil." : q ? "Tidak ada yang cocok dengan \"" + this.filterQ + "\". Tekan Enter untuk mencari di semua subfolder." : "Folder kosong — seret file ke sini, atau klik kanan untuk opsi";
  $.view.replaceChildren(...this.list.map((f, i) => this.itemEl(f, i))); this.refresh();
 }
 itemEl(f, i) {
  const [ik, label] = kind(f), srch = this.searchQ !== null;
  const chk = el("input", {type: "checkbox", className: "chk", title: "Pilih"});
  chk.onclick = e => { e.stopPropagation(); this.toggle(i); this.anchor = i; this.refresh() };
  const more = el("button", {className: "more", textContent: "⋮", title: "Opsi"});
  more.onclick = e => { e.stopPropagation(); if (!this.sel.has(f.p)) this.selectOnly(i); const r = more.getBoundingClientRect(); this.itemMenu(r.left, r.bottom) };
  const ic = el("span", {className: "ic"}, I(ik, "k-" + ik));
  if (canThumb(f)) {                               // thumbnail kecil dari folder .thumbs
   const im = el("img", {className: "th", loading: "lazy", decoding: "async", alt: "", draggable: false, src: thumbUrl(f)});
   im.onload = () => ic.classList.add("has-th"); im.onerror = () => im.remove();
   ic.append(im); if (typeOf(f).id === "video") ic.append(el("span", {className: "thplay"}, I("play")));
  }
  if (isKept(f.p) && (SET.demoKeep || []).includes(f.p)) ic.append(el("span", {className: "keepb", title: "Folder abadi (mode demo)"}, I("keep")));
  const d = el("div", {className: "item" + (f.name[0] === "." ? " hid" : "") + (isKept(f.p) ? " kept" : "")}, chk, ic,
   el("span", {className: "nm", textContent: f.name, title: srch ? f.p : f.name}),
   el("span", {className: "sz", textContent: f.dir ? "—" : bytes(f.size)}), el("span", {className: "ty", textContent: label}),
   el("span", {className: "loc", textContent: "/" + parentOf(f.p), title: "/" + parentOf(f.p)}), el("span", {className: "mt", textContent: date(f.mtime)}), more);
  d.dataset.i = i; d.onclick = e => this.click(e, i); d.ondblclick = () => { if (!coarse && !this._lasso && !Pointer.oneClick) this.open(i) };
  d.oncontextmenu = e => { e.preventDefault(); e.stopPropagation(); if (!this.sel.has(f.p)) this.selectOnly(i); this.itemMenu(e.clientX, e.clientY) };
  if (!coarse) this.dragSource(d, f, i);
  if (f.dir) this.dropTarget(d, () => f.p);
  return d;
 }
 refresh() {
  const $ = this.$, cutSet = CLIP && CLIP.mode === "cut" ? new Set(CLIP.items) : null;
  $.view.querySelectorAll(".item").forEach(d => { const f = this.list[d.dataset.i], on = this.sel.has(f.p);
   d.classList.toggle("sel", on); d.querySelector(".chk").checked = on; d.classList.toggle("cut", !!cutSet && cutSet.has(f.p)) });
  const n = this.sel.size, srch = this.searchQ !== null;
  $.cut.disabled = $.copy.disabled = $.del.disabled = $.dl.disabled = !n; $.ren.disabled = n !== 1;
  $.paste.disabled = !CLIP || srch; $.mk.disabled = srch; $.upl.classList.toggle("off", srch);
  $.up.disabled = !this.cwd && !srch;
  $.dl.title = n === 1 && !this.selected()[0].dir ? "Unduh file ini" : n ? "Unduh " + n + " item sebagai ZIP" : "Pilih file atau folder yang akan diunduh";
  if (n) { const size = this.selected().filter(f => !f.dir).reduce((a, f) => a + f.size, 0);
   const clr = el("a", {className: "selclr", textContent: "✕ batal pilih", onclick: () => { this.sel.clear(); this.refresh() }});
   $.selinfo.replaceChildren(el("b", {textContent: n + " dipilih"}), size ? " · " + bytes(size) : "", coarse ? clr : "") }
  else $.selinfo.textContent = this.list.length + " item" + (coarse ? " · tekan lama untuk memilih" : "");
  this.node.classList.toggle("selecting", n > 0);
  $.clipinfo.textContent = CLIP ? `📋 ${CLIP.items.length} item siap ${CLIP.mode === "cut" ? "dipindah" : "disalin"} — buka folder tujuan lalu Tempel` : "";
 }

 /* ----- pilihan ----- */
 /** Klik/ketuk item.
  *  Mouse : klik = pilih, Ctrl = tambah/kurangi, Shift = rentang, dobel klik = buka.
  *  Sentuh: ketuk = buka; tekan lama = mulai memilih (bisa diseret jadi lasso);
  *          saat ada pilihan, ketuk item lain = tambah ke pilihan, ketuk item terpilih = panel aksi. */
 click(e, i) {
  hideMenu();
  if (this.swallowClick()) return;                 // klik sisa dari lasso / tekan lama
  const p = this.list[i].p;
  if (e.ctrlKey || e.metaKey) { this.toggle(i); this.anchor = i }
  else if (e.shiftKey && this.anchor != null) { this.sel.clear(); const a = Math.min(this.anchor, i), b = Math.max(this.anchor, i); for (let k = a; k <= b; k++) this.sel.add(this.list[k].p) }
  else if (coarse) {
   if (this.sel.has(p)) return this.itemMenu(e.clientX, e.clientY);
   if (!this.sel.size) return this.open(i);
   this.toggle(i); this.anchor = i;
  }
  else if (Pointer.oneClick) {                     // setelan "klik sekali untuk membuka"
   this.selectOnly(i); this.refresh();
   this._noClick = Date.now();                     // klik kedua dari klik ganda tidak ikut membuka item di folder baru
   return this.open(i);
  }
  else this.selectOnly(i);
  this.refresh();
 }

 /** Klik pertama sesaat (< 0,35 dtk) setelah lasso/tekan lama selesai dibuang — hanya sekali. */
 swallowClick() { const t = this._noClick; this._noClick = 0; return !!t && Date.now() - t < 350 }
 /* ----- lasso: kotak pilihan dengan menyeret ----- */
 lassoBegin(x, y, additive) {
  const wrap = this.$.wrap, r = wrap.getBoundingClientRect();
  this._lasso = {x0: x - r.left + wrap.scrollLeft, y0: y - r.top + wrap.scrollTop, x, y, moved: false,
   base: additive ? new Set(this.sel) : new Set(), box: el("div", {className: "lasso"})};
  wrap.append(this._lasso.box);
  this._lasso.timer = setInterval(() => this.lassoEdge(), 30);
 }
 lassoMove(x, y) {
  const L = this._lasso; if (!L) return; L.x = x; L.y = y;
  const wrap = this.$.wrap, r = wrap.getBoundingClientRect();
  const cx = x - r.left + wrap.scrollLeft, cy = y - r.top + wrap.scrollTop;
  if (!L.moved && Math.hypot(cx - L.x0, cy - L.y0) < 6) return;
  L.moved = true;
  const left = Math.min(cx, L.x0), top = Math.min(cy, L.y0), w = Math.abs(cx - L.x0), h = Math.abs(cy - L.y0);
  Object.assign(L.box.style, {left: left + "px", top: top + "px", width: w + "px", height: h + "px", display: "block"});
  const x0 = left - wrap.scrollLeft + r.left, y0 = top - wrap.scrollTop + r.top, x1 = x0 + w, y1 = y0 + h;
  this.sel = new Set(L.base);
  this.$.view.querySelectorAll(".item").forEach(d => { const b = d.getBoundingClientRect();
   if (b.right > x0 && b.left < x1 && b.bottom > y0 && b.top < y1) this.sel.add(this.list[d.dataset.i].p) });
  this.refresh();
 }
 lassoEdge() {                                    // gulir otomatis saat lasso menyentuh tepi atas/bawah
  const L = this._lasso; if (!L) return; const wrap = this.$.wrap, r = wrap.getBoundingClientRect();
  const d = L.y < r.top + 30 ? -14 : L.y > r.bottom - 30 ? 14 : 0;
  if (d && L.moved) { wrap.scrollTop += d; this.lassoMove(L.x, L.y) }
 }
 lassoEnd() { const L = this._lasso; if (!L) return false; clearInterval(L.timer); L.box.remove(); this._lasso = null; return L.moved }
 toggle(i) { const p = this.list[i].p; this.sel.has(p) ? this.sel.delete(p) : this.sel.add(p) }
 selectOnly(i) { this.sel.clear(); this.sel.add(this.list[i].p); this.anchor = i; this.refresh() }
 selectAll() { this.list.forEach(f => this.sel.add(f.p)); this.refresh() }
 selected() { return this.list.filter(f => this.sel.has(f.p)) }
 selPaths() { return this.selected().map(f => f.p) }
 open(i) { const f = this.list[i]; if (f.dir) this.load(f.p); else openFile(f, this.list.filter(x => !x.dir)) }

 /* ----- operasi file ----- */
 doClip(mode) {
  if (!this.sel.size) return;
  if (mode === "cut" && this.selected().some(f => isKept(f.p))) return uiAlert("Item di folder abadi tidak bisa dipindah selama mode demo.", "Folder abadi");
  setClip({mode, items: this.selPaths()});
  if (coarse) { this.sel.clear(); this.refresh() }  // HP: kosongkan pilihan supaya ketukan berikutnya langsung membuka folder tujuan
 }
 async doPaste(dest = this.cwd) {
  if (!CLIP || (this.searchQ !== null && dest === this.cwd)) return;
  await pasteItems(CLIP.mode, CLIP.items, dest, this);
  if (CLIP && CLIP.mode === "cut") setClip(null);
 }
 /** Hapus = pindah ke Tempat Sampah (bisa dipulihkan 60 hari). permanent = langsung hilang (tidak bisa saat demo). */
 async doDelete(permanent = false) {
  const s = this.selected(); if (!s.length) return;
  if (s.some(f => isKept(f.p))) return uiAlert("Item di folder abadi tidak bisa dihapus selama mode demo.", "Folder abadi");
  const what = s.length === 1 ? `${s[0].dir ? "folder" : "file"} "${s[0].name}"${s[0].dir ? " beserta isinya" : ""}` : `${s.length} item yang dipilih`;
  const perm = permanent && !DEMO;
  const msg = perm ? `Hapus permanen ${what}?\n\nItem tidak masuk Tempat Sampah dan tidak bisa dipulihkan.`
   : DEMO ? `Hapus ${what}?` : `Pindahkan ${what} ke Tempat Sampah?\n\nMasih bisa dipulihkan selama ${TRASH_DAYS} hari.`;
  if (!await uiConfirm(msg, {title: perm ? "Hapus permanen" : "Hapus", ok: perm ? "Hapus permanen" : "Hapus", danger: true})) return;
  try { report(await post("/api/delete", {paths: this.selPaths(), permanent: perm})) } catch (e) { uiAlert(e.message, "Gagal menghapus") }
  this.sel.clear(); FileManager.reloadFolders([this.cwd, ...s.map(f => parentOf(f.p))]); Trash.refresh();
 }
 async doRename() {
  const s = this.selected(); if (s.length !== 1) return;
  if (isKept(s[0].p)) return uiAlert("Item di folder abadi tidak bisa diganti nama selama mode demo.", "Folder abadi");
  const name = await uiPrompt("Nama baru untuk \"" + s[0].name + "\":", s[0].name, "Ganti nama"); if (!name || name === s[0].name) return;
  try { await post("/api/rename", {path: s[0].p, name}); this.sel.clear(); this.sel.add(join(parentOf(s[0].p), name)) } catch (e) { uiAlert(e.message, "Gagal mengganti nama") }
  FileManager.reloadFolders([parentOf(s[0].p)]);
 }
 async doMkdir() {
  if (this.searchQ !== null) return;
  const name = await uiPrompt("Nama folder baru:", "", "Folder baru"); if (!name) return;
  try { await post("/api/mkdir", {path: this.cwd, name}); this.sel.clear(); this.sel.add(join(this.cwd, name)) } catch (e) { uiAlert(e.message, "Gagal membuat folder") }
  FileManager.reloadFolders([this.cwd]);
 }
 async doNewText() {
  if (this.searchQ !== null) return;
  const name = await uiPrompt("Nama file teks baru:", "Catatan baru.txt", "File teks baru", {icon: "newfile"}); if (!name) return;
  const p = join(this.cwd, name);
  try { await saveText(p, "", {isNew: true}) } catch (e) { return uiAlert(e.message, "Gagal membuat file") }
  this.sel.clear(); this.sel.add(p); FileManager.reloadFolders([this.cwd]);
  App.launch("editor", {file: {name, p, dir: false}});
 }
 doDownload() {
  const s = this.selected(); if (!s.length) return;
  if (s.length === 1 && !s[0].dir) return trigger(fileUrl(s[0].p));
  trigger("/download-zip?" + s.map(f => "path=" + enc(f.p)).join("&"));
 }
 upload(files) {
  if (this.searchQ !== null) return uiAlert("Tutup pencarian dulu, lalu buka folder tujuan untuk mengunggah.", "Unggah");
  Uploads.add(files, this.cwd);                  // folder tujuan dicatat sekarang, bukan saat file mulai dikirim
 }
 /** Menu tombol Unggah: pilih file atau satu folder (beserta isinya) */
 uploadMenu() {
  const r = this.$.upl.getBoundingClientRect();
  showMenu(r.left, r.bottom + 4, [mi("upload", "Unggah file…", () => this.$.pick.click()),
   mi("uploaddir", "Unggah folder…", () => this.$.pickdir.click(), {enabled: "webkitdirectory" in this.$.pickdir})], {title: "Unggah ke /" + this.cwd});
 }
 /** item tersembunyi benar-benar ditampilkan? (selalu tidak selama mode demo; pilihan pengguna tetap diingat) */
 hid() { return this.showHidden && !DEMO }
 toggleHidden() { if (DEMO) return; this.showHidden = !this.showHidden; store("nas_hidden", this.showHidden); this.reloadView() }

 /* ----- seret & lepas antar jendela (desktop) ----- */
 dragSource(d, f, i) {
  d.draggable = !Pointer.dragScroll;              // saat "seret untuk menggulir" aktif, menyeret item = menggulir (pindah lewat Potong/Tempel)
  d.ondragstart = e => {
   if (!this.sel.has(f.p)) this.selectOnly(i);
   const paths = this.selPaths();
   e.dataTransfer.setData("application/x-nas-paths", JSON.stringify(paths));
   e.dataTransfer.effectAllowed = "copyMove";
   // Chrome: seret satu file ke desktop komputer = unduh
   if (paths.length === 1 && !f.dir) e.dataTransfer.setData("DownloadURL", `application/octet-stream:${f.name}:${location.origin}${fileUrl(f.p)}`);
   document.body.classList.add("dragfiles");
  };
  d.ondragend = () => document.body.classList.remove("dragfiles");
 }
 /** Terima file dari komputer (unggah) atau item NAS dari jendela lain (pindah; Ctrl = salin) */
 dropTarget(node, destFn) {
  const isNas = e => e.dataTransfer.types.includes("application/x-nas-paths"), isFiles = e => e.dataTransfer.types.includes("Files");
  node.addEventListener("dragover", e => {
   if (!isNas(e) && !isFiles(e)) return;
   e.preventDefault(); e.stopPropagation();
   if (isNas(e)) e.dataTransfer.dropEffect = e.ctrlKey || e.altKey ? "copy" : "move";
   node.classList.add("over");
  });
  node.addEventListener("dragleave", e => { if (!node.contains(e.relatedTarget)) node.classList.remove("over") });
  node.addEventListener("drop", e => {
   node.classList.remove("over"); document.body.classList.remove("dragfiles");
   if (!isNas(e) && !isFiles(e)) return;
   e.preventDefault(); e.stopPropagation();
   const dest = destFn();
   if (isNas(e)) {
    let paths = []; try { paths = JSON.parse(e.dataTransfer.getData("application/x-nas-paths")) } catch (_) {}
    paths = paths.filter(p => p !== dest && parentOf(p) !== dest || (e.ctrlKey || e.altKey));
    if (paths.length) pasteItems(e.ctrlKey || e.altKey ? "copy" : "cut", paths, dest, this);
   } else {
    if (this.searchQ !== null && dest === this.cwd) return this.upload([]);
    // Folder hanya bisa dibaca lewat webkitGetAsEntry, dan harus diambil SEKARANG (data seret hilang setelah event selesai)
    const entries = [...(e.dataTransfer.items || [])].filter(it => it.kind === "file").map(it => it.webkitGetAsEntry && it.webkitGetAsEntry());
    if (entries.length && entries.every(Boolean) && entries.some(x => x.isDirectory)) return Uploads.addEntries(entries, dest);
    const files = [...e.dataTransfer.files]; if (!files.length) return;
    Uploads.add(files, dest);
   }
  });
 }

 /* ----- menu konteks ----- */
 itemMenu(x, y) {
  const s = this.selected(), one = s.length === 1 ? s[0] : null, t = one && typeOf(one), kept = s.some(f => isKept(f.p));
  showMenu(x, y, [
   one && one.dir && mi("openfolder", "Buka folder", () => this.load(one.p), {key: "Enter"}),
   one && one.dir && mi("newwin", "Buka di jendela baru", () => App.launch("files", {path: one.p, newWindow: true})),
   one && !one.dir && t.open === "editor" && mi("editor", "Edit", () => openFile(one), {key: "Enter"}),
   one && !one.dir && t.open === "music" && mi("music", "Putar di Musik", () => openFile(one, this.list.filter(x => !x.dir)), {key: "Enter"}),
   s.length > 1 && s.every(f => typeOf(f).open === "music") && mi("playall", "Putar " + s.length + " lagu", () => App.launch("music", {file: s[0], list: s})),
   one && !one.dir && t.open === "preview" && mi("preview", "Pratinjau", () => openFile(one, this.list.filter(x => !x.dir)), {key: "Enter"}),
   one && !one.dir && t.open === "preview" && !pvType(one) && one.size < 2 * 1024 * 1024 && mi("editor", "Buka dengan editor teks", () => App.launch("editor", {file: one})),
   one && !one.dir && mi("newtab", "Buka di tab baru", () => window.open(fileUrl(one.p, true), "_blank")),
   one && pvType(one) === "img" && mi("wallpaper", "Jadikan wallpaper", () => setWallpaper(one.p)),
   one && this.searchQ !== null && mi("locate", "Buka lokasi file", () => this.load(parentOf(one.p))),
   mi("download", one && !one.dir ? "Unduh" : "Unduh sebagai ZIP", () => this.doDownload()),
   "-", mi("cut", "Potong", () => this.doClip("cut"), {key: "Ctrl+X", enabled: !kept}), mi("copy", "Salin", () => this.doClip("copy"), {key: "Ctrl+C"}),
   one && one.dir && mi("paste", "Tempel ke folder ini", () => this.doPaste(one.p), {enabled: !!CLIP}),
   "-", one && mi("rename", "Ganti nama", () => this.doRename(), {key: "F2", enabled: !kept}),
   mi("trash", DEMO ? "Hapus" : "Pindah ke Tempat Sampah", () => this.doDelete(), {key: "Del", danger: true, enabled: !kept}),
   !DEMO && mi("close", "Hapus permanen…", () => this.doDelete(true), {key: "Shift+Del", danger: true, enabled: !kept}),
   kept && mi("keep", "Folder abadi (mode demo)", () => {}, {enabled: false}),
   "-", mi("info", "Properti", () => doProps(this.selPaths()))], {title: one ? one.name : s.length + " item dipilih"});
 }
 bgMenu(x, y) {
  const srch = this.searchQ !== null;
  showMenu(x, y, [mi("paste", "Tempel", () => this.doPaste(), {key: "Ctrl+V", enabled: !!CLIP && !srch}), "-",
   mi("newfolder", "Folder baru", () => this.doMkdir(), {enabled: !srch}), mi("newfile", "File teks baru", () => this.doNewText(), {enabled: !srch}),
   mi("upload", "Unggah file", () => this.$.pick.click(), {enabled: !srch}),
   mi("uploaddir", "Unggah folder", () => this.$.pickdir.click(), {enabled: !srch && "webkitdirectory" in this.$.pickdir}), "-",
   mi("selectall", "Pilih semua", () => this.selectAll(), {key: "Ctrl+A", enabled: this.list.length > 0}),
   ...(DEMO ? [] : [mi(this.showHidden ? "hidden" : "shown", this.showHidden ? "Sembunyikan item tersembunyi" : "Tampilkan item tersembunyi", () => this.toggleHidden(), {key: "Ctrl+H"})]),
   mi("reload", "Muat ulang", () => this.reloadView()), mi("newwin", "Jendela baru", () => App.launch("files", {path: this.cwd, newWindow: true}), {key: "Alt+N"}),
   "-", mi("info", "Properti folder ini", () => doProps([this.cwd]))], {title: "/" + this.cwd});
 }

 /* ----- event ----- */
 wire() {
  const $ = this.$;
  $.up.onclick = () => this.up(); $.mk.onclick = () => this.doMkdir();
  $.cut.onclick = () => this.doClip("cut"); $.copy.onclick = () => this.doClip("copy"); $.paste.onclick = () => this.doPaste();
  $.ren.onclick = () => this.doRename(); $.del.onclick = () => this.doDelete(); $.dl.onclick = () => this.doDownload();
  $.prop.onclick = () => doProps(this.sel.size ? this.selPaths() : [this.cwd]);
  $.hidden.onclick = () => this.toggleHidden();
  $.newwin.onclick = () => App.launch("files", {path: this.cwd, newWindow: true});
  $.upinfo.onclick = () => App.launch("logs", {tab: "file"});
  $.endsearch.onclick = () => this.load(this.cwd);
  $.pick.onchange = e => { this.upload([...e.target.files]); e.target.value = "" };
  $.upl.onclick = e => { e.stopPropagation(); this.uploadMenu() };
  $.pickdir.onchange = e => {                     // file dari pemilih folder membawa webkitRelativePath ("Folder/sub/file")
   const files = [...e.target.files]; e.target.value = "";
   if (this.searchQ !== null) return this.upload([]);
   if (files.length) Uploads.addTree(files.map(f => ({file: f, path: f.webkitRelativePath || f.name})), [], this.cwd);
  };
  $.q.oninput = e => { if (this.searchQ !== null) return; this.filterQ = e.target.value; this.render() };
  $.q.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); this.runSearch(e.target.value) } else if (e.key === "Escape") { e.target.value = ""; this.filterQ = ""; if (this.searchQ !== null) this.load(this.cwd); else this.render() } };
  const saveSort = () => { store("nas_sort", this.sortBy); this.render(); WM.save() };
  $.sort.onchange = e => { this.sortBy = {k: e.target.value, d: this.sortBy.d}; saveSort() };
  $.sortdir.onclick = () => { this.sortBy = {k: this.sortBy.k, d: -this.sortBy.d}; saveSort() };
  $.dhead.querySelectorAll(".sk").forEach(s => s.onclick = () => { const k = s.dataset.k; this.sortBy = {k, d: this.sortBy.k === k ? -this.sortBy.d : 1}; saveSort() });
  $.views.querySelectorAll("button").forEach(b => b.onclick = () => { this.view = b.dataset.v; store("nas_view", this.view); this.render(); WM.save() });
  const vw = $.wrap;
  vw.onclick = e => { if (this.swallowClick()) return;
   if (e.target === vw || e.target === $.view || e.target === $.empty) { this.sel.clear(); hideMenu(); this.refresh() } };
  vw.oncontextmenu = e => { e.preventDefault(); this.sel.clear(); this.refresh(); this.bgMenu(e.clientX, e.clientY) };
  this.dropTarget(vw, () => this.cwd);
  /* mouse: seret dari area kosong = lasso (Ctrl/Shift = tambahkan ke pilihan).
     Bila setelan "seret untuk menggulir" aktif, seret biasa = menggulir; lasso dengan menahan Shift/Ctrl. */
  vw.addEventListener("pointerdown", e => {
   if (e.pointerType !== "mouse" || e.button !== 0 || e.target.closest(".item, .more, input, .lasso")) return;
   if (Pointer.dragScroll && !(e.ctrlKey || e.shiftKey || e.metaKey)) return;
   e.preventDefault(); getSelection().removeAllRanges();           // jangan sampai teks (mis. "10 item") ikut terblok
   this.lassoBegin(e.clientX, e.clientY, e.ctrlKey || e.shiftKey || e.metaKey); vw.setPointerCapture(e.pointerId);
  });
  vw.addEventListener("pointermove", e => { if (e.pointerType === "mouse" && this._lasso) this.lassoMove(e.clientX, e.clientY) });
  vw.addEventListener("pointerup", e => { if (e.pointerType === "mouse" && this._lasso && this.lassoEnd()) this._noClick = Date.now() });
  /* sentuh: tekan lama (0,45 dtk) = pilih item, lalu seret = lasso; tekan lama di area kosong = menu folder */
  vw.addEventListener("pointerdown", e => {
   if (e.pointerType === "mouse" || e.target.closest(".more, .chk")) return;
   const it = e.target.closest(".item");
   const T = this._touch = {x: e.clientX, y: e.clientY, it, id: e.pointerId, long: false};
   T.timer = setTimeout(() => {
    T.long = true; if (navigator.vibrate) navigator.vibrate(12);
    if (it) { this.sel.add(this.list[it.dataset.i].p); this.anchor = +it.dataset.i; this.refresh() }
    this.lassoBegin(T.x, T.y, true); this._lasso.bg = !it;
   }, 450);
  });
  vw.addEventListener("pointermove", e => {
   const T = this._touch; if (!T || e.pointerId !== T.id) return;
   if (!T.long) { if (Math.hypot(e.clientX - T.x, e.clientY - T.y) > 10) { clearTimeout(T.timer); this._touch = null } return }
   this.lassoMove(e.clientX, e.clientY);
  });
  const tEnd = e => {
   const T = this._touch; if (!T || e.pointerId !== T.id) return; clearTimeout(T.timer); this._touch = null;
   if (!T.long) return;                            // ketukan biasa ditangani oleh click()
   const bg = this._lasso && this._lasso.bg, moved = this.lassoEnd(); this._noClick = Date.now();
   if (!moved && bg) { this.sel.clear(); this.refresh(); this.bgMenu(T.x, T.y) }
  };
  vw.addEventListener("pointerup", tEnd); vw.addEventListener("pointercancel", tEnd);
  vw.addEventListener("touchmove", e => { if (this._lasso) e.preventDefault() }, {passive: false});   // jangan menggulir saat lasso
  vw.addEventListener("contextmenu", e => { if (coarse) { e.preventDefault(); e.stopPropagation() } }, true);   // menu bawaan HP diganti tekan lama
 }
 onKey(e) {
  const k = e.key.toLowerCase(), c = e.ctrlKey || e.metaKey;
  if (k === "escape") { if (this.sel.size) { this.sel.clear(); this.refresh() } return }
  if (c && k === "a") { e.preventDefault(); this.selectAll() }
  else if (c && k === "f") { e.preventDefault(); this.$.q.focus() }
  else if (e.altKey && k === "n") { e.preventDefault(); App.launch("files", {path: this.cwd, newWindow: true}) }   // Ctrl+N dipakai browser
  else if (c && k === "h") { e.preventDefault(); this.toggleHidden() }
  else if (c && k === "c") this.doClip("copy");
  else if (c && k === "x") this.doClip("cut");
  else if (c && k === "v") this.doPaste();
  else if (k === "delete") this.doDelete(e.shiftKey);
  else if (k === "f2") { e.preventDefault(); this.doRename() }
  else if (k === "enter" && this.sel.size === 1) this.open(this.list.findIndex(f => this.sel.has(f.p)));
  else if (k === "backspace") { e.preventDefault(); this.up() }
 }
}

/** Tempel/pindah item ke folder tujuan, lalu muat ulang semua jendela yang terpengaruh */
async function pasteItems(mode, paths, dest, fm) {
 const info = fm && fm.$.clipinfo;
 try {
  if (info) info.textContent = (mode === "cut" ? "Memindahkan" : "Menyalin") + "… mohon tunggu";
  report(await post("/api/paste", {mode, paths, dest}));
 } catch (e) { uiAlert(e.message, "Gagal menempel") }
 FileManager.reloadFolders([dest, ...paths.map(parentOf)]);
}

async function doProps(paths) {
 hideMenu();
 const table = el("table", {className: "ptable"}, el("tr", {}, el("td", {textContent: "Memuat…"})));
 const m = modal({title: "Properti", icon: "info", color: "var(--peach)", body: table, buttons: [{label: "Tutup", value: true, primary: true}]});
 try {
  const p = await api("/api/props?" + paths.map(x => "path=" + enc(x)).join("&"));
  const sz = n => bytes(n) + " (" + n.toLocaleString("id-ID") + " byte)", rows = [];
  if (p.multi) rows.push(["Item", p.count + " item dipilih"], ["Lokasi", p.location], ["Ukuran total", sz(p.size)], ["Isi", p.files + " file, " + p.dirs + " folder"]);
  else { const [icon, label] = kind({dir: p.dir, name: p.name});
   rows.push(["Nama", el("span", {}, I(icon, "k-" + icon), " " + p.name)], ["Jenis", label], ["Lokasi", p.location], ["Ukuran", sz(p.size)]);
   if (p.dir) rows.push(["Isi", p.files + " file, " + p.dirs + " folder"]);
   rows.push(["Diubah", date(p.mtime)], ["Diakses", date(p.atime)], ["Status berubah", date(p.ctime)], ["Izin", p.mode], ["Pemilik", p.owner + " : " + p.group]) }
  table.replaceChildren(...rows.map(([k, v]) => el("tr", {}, el("td", {textContent: k}), typeof v === "string" ? el("td", {textContent: v}) : el("td", {}, v))));
 } catch (e) { table.replaceChildren(el("tr", {}, el("td", {textContent: "Gagal: " + e.message}))) }
 return m;
}

App.define({id: "files", title: "Pengelola File", short: "File", icon: "files", color: "var(--coral)",
 single: false, template: "tpl-files", noscroll: true,
 win: {x: 610, y: 44, w: Math.max(480, Math.min(820, innerWidth - 610 - 130)), h: 620},
 create: (win, args) => new FileManager(win, args.path || ""),
 find: (w, a) => a.path != null && w.inst.cwd === a.path && w.inst.searchQ === null,
 reuse: a => a.path == null,                      // ikon "File" tanpa folder tertentu: pakai jendela terakhir
 onLaunch: (w, a) => { if (a.path != null && w.inst.cwd !== a.path) w.inst.load(a.path) },
 onKey: (e, w) => w.inst.onKey(e),
 onClose: w => w.inst.destroy(),
 session: w => ({path: w.inst.cwd}),
});

/* =====================================================================
   13. APLIKASI: LOGGING (log file & sistem + antrean unggahan)
   ===================================================================== */
App.define({id: "logs", title: "Logging", icon: "logs", color: "var(--peach)", el: "app-logs",
 win: {x: Math.max(20, innerWidth - 720), y: Math.max(20, innerHeight - TB - 580), w: 680, h: 560},
 onShow: () => Logs.show(), onLaunch: (w, a) => { if (a.tab) Logs.setTab(a.tab) }});

// Ikon & label tiap jenis aksi. Tambahkan di sini bila server mencatat aksi baru (log_event di server.py).
const LOG_ACTS = {
 upload: ["upload", "Unggah"], download: ["download", "Unduh"], delete: ["trash", "Hapus"], rename: ["rename", "Ganti nama"],
 move: ["cut", "Pindah"], copy: ["copy", "Salin"], mkdir: ["newfolder", "Folder"], save: ["save", "Simpan"], thumb: ["image", "Thumbnail"],
 pesan: ["info", "Pesan"], web: ["globe", "Web"], monitor: ["status", "Monitor"], power: ["power", "Daya"], service: ["reboot", "Layanan"],
 settings: ["control", "Pengaturan"], browser: ["code", "Browser"],
 restore: ["restore", "Pulihkan"], trash: ["trashapp", "Sampah"], admin: ["shield", "Administrasi"], wifi: ["wifi", "Wi-Fi"], test: ["test", "Pengujian"]};
const LOG_LEVELS = {info: ["info", "Info"], warning: ["warn", "Peringatan"], error: ["bad", "Error"]};

const Logs = {
 tab: store("nas_log_tab") === "system" ? "system" : "file",
 data: {file: [], system: []}, last: {file: 0, system: 0}, seq: 0, alert: 0, localAlert: false,
 /** Ambil entri baru dari server (hanya yang id-nya lebih besar dari yang sudah ada) */
 busy: {},
 fetch(kind) {                                     // satu permintaan per jenis log dalam satu waktu
  if (!this.busy[kind]) this.busy[kind] = this._fetch(kind).finally(() => { this.busy[kind] = null });
  return this.busy[kind];
 },
 async _fetch(kind) {
  const r = await api(`/api/logs?kind=${kind}&after=${this.last[kind]}`);
  let arr = this.data[kind];
  if (r.last < this.last[kind]) {                 // web dimulai ulang: nomor log mulai dari awal lagi
   arr = this.data[kind] = arr.filter(e => e.local); this.last[kind] = 0; return this._fetch(kind) }
  const known = this.last[kind];
  for (const e of r.entries) {
   if (e.id <= known) continue;
   if (e.replaces) { const i = arr.findIndex(x => x.id === e.replaces); if (i >= 0) arr.splice(i, 1) }
   arr.push(e) }
  if (arr.length > 3000) arr.splice(0, arr.length - 3000);
  this.last[kind] = r.last;
  return r.entries.length > 0;
 },
 async refresh(force = false) {
  if (!WM.visible("logs")) return;
  try { const changed = await this.fetch(this.tab); if (changed || force) this.render() }
  catch (e) { if (force) $("lg_list").replaceChildren(el("div", {className: "empty", textContent: "Gagal memuat log: " + e.message})) }
  if (this.tab === "system") this.markSeen();
 },
 /** Catatan dari browser ini sendiri (mis. error JavaScript) — tidak dikirim ke server */
 local(level, act, msg) {
  this.data.system.push({id: "b" + (++this.seq), t: Date.now() / 1000, level, act, msg, src: "browser ini", local: true});
  if (WM.visible("logs") && this.tab === "system") this.render(); else if (level !== "info") { this.localAlert = true; this.badge() }
 },
 show() { this.setTab(this.tab) },
 setTab(t) {
  this.tab = t; store("nas_log_tab", t);
  document.querySelectorAll("#lg_tabs button").forEach(b => b.classList.toggle("on", b.dataset.k === t));
  $("lg_act").value = ""; this.render(); this.refresh(true);
  if (t === "system") this.markSeen();
  Uploads.render();
 },
 /* ----- lencana taskbar: unggahan berjalan / gagal / peringatan sistem baru ----- */
 serverAlert(log) {
  if (!log) return;
  const seen = store("nas_log_seen") || 0;
  if (log.last < seen) store("nas_log_seen", 0);   // web dimulai ulang
  this.alert = log.alert; this.badge();
  if (WM.visible("logs")) this.refresh();
 },
 markSeen() { store("nas_log_seen", this.alert); this.localAlert = false; this.badge() },
 badge() {
  const c = Uploads.counts(), active = c.run + c.wait;
  const sysNew = this.localAlert || this.alert > (store("nas_log_seen") || 0);
  Taskbar.setBadge("logs", active ? String(active) : c.err || sysNew ? "!" : null);
  $("lg_tabs").querySelector("[data-k=system] .dot2").hidden = !sysNew;
 },
 /* ----- daftar ----- */
 filtered() {
  const lv = $("lg_level").value, act = $("lg_act").value, q = $("lg_q").value.trim().toLowerCase();
  return this.data[this.tab].filter(e => (!lv || e.level === lv) && (!act || e.act === act) &&
   (!q || (e.msg + " " + (e.path || "") + " " + (e.ip || "") + " " + (e.src || "")).toLowerCase().includes(q)));
 },
 fmtT(t) {
  const d = new Date(t * 1000), today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString("id-ID", {hour: "2-digit", minute: "2-digit", second: "2-digit"})
   : d.toLocaleString("id-ID", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"});
 },
 row(e) {
  const [aic, alabel] = LOG_ACTS[e.act] || ["info", e.act], [lic, llabel] = LOG_LEVELS[e.level] || LOG_LEVELS.info;
  const meta = [];
  if (e.path != null && this.tab === "file") meta.push(el("a", {textContent: "/" + e.path, title: "Buka lokasinya di Pengelola File", onclick: () => App.launch("files", {path: parentOf(e.path)})}));
  if (e.src) meta.push(el("span", {textContent: e.src}));
  if (e.ip) meta.push(el("span", {textContent: e.ip}));
  return el("div", {className: "lrow lv-" + e.level},
   el("span", {className: "lt", textContent: this.fmtT(e.t), title: new Date(e.t * 1000).toLocaleString("id-ID")}),
   el("span", {className: "llv", title: llabel}, I(lic)),
   el("span", {className: "lact"}, I(aic), " " + alabel),
   el("div", {className: "lmsg"}, el("span", {textContent: e.msg}), e.n > 1 ? el("b", {className: "lcount", textContent: " ×" + e.n}) : null,
    meta.length ? el("div", {className: "lmeta"}, ...meta) : null));
 },
 render() {
  // pilihan saring "jenis aksi" dibuat dari aksi yang memang ada di log
  const sel = $("lg_act"), cur = sel.value, acts = [...new Set(this.data[this.tab].map(e => e.act))];
  sel.replaceChildren(el("option", {value: "", textContent: "Semua aksi"}), ...acts.map(a => el("option", {value: a, textContent: (LOG_ACTS[a] || [0, a])[1]})));
  sel.value = acts.includes(cur) ? cur : "";
  const rows = this.filtered().map((e, i) => [e, i]).sort((a, b) => b[0].t - a[0].t || b[1] - a[1]).map(x => x[0]), shown = rows.slice(0, 600);
  $("lg_list").replaceChildren(...shown.map(e => this.row(e)),
   ...rows.length <= shown.length ? [] : [el("div", {className: "note", style: "padding:8px 12px", textContent: `… ${rows.length - shown.length} entri lama tidak ditampilkan (pakai saringan atau unduh log).`})]);
  $("lg_empty").hidden = rows.length > 0;
  $("lg_empty").textContent = this.data[this.tab].length ? "Tidak ada entri yang cocok dengan saringan." :
   this.tab === "file" ? "Belum ada aktivitas file. Unggah, unduh, hapus, pindah, salin, dan pembuatan thumbnail akan tercatat di sini." : "Belum ada pesan sistem.";
  const cnt = k => this.data[k].length; document.querySelectorAll("#lg_tabs button").forEach(b => b.querySelector(".cnt").textContent = cnt(b.dataset.k) || "");
 },
 exportTxt() {
  const lines = this.filtered().sort((a, b) => a.t - b.t).map(e => {
   const d = new Date(e.t * 1000), p2 = n => String(n).padStart(2, "0");
   const ts = `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}:${p2(d.getSeconds())}`;
   return [ts, `[${e.level.toUpperCase()}]`, (LOG_ACTS[e.act] || [0, e.act])[1] + ":", e.msg + (e.n > 1 ? ` (×${e.n})` : ""), e.path != null ? "/" + e.path : "", e.src || "", e.ip || ""].filter(Boolean).join(" ");
  });
  const a = el("a", {href: URL.createObjectURL(new Blob([lines.join("\n") + "\n"], {type: "text/plain"})), download: `log-${this.tab}-${new Date().toISOString().slice(0, 10)}.txt`});
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
 },
 async clear() {
  if (!await uiConfirm(`Kosongkan semua log ${this.tab === "file" ? "file" : "sistem"}? Log yang dihapus tidak bisa dikembalikan.`, {title: "Kosongkan log", ok: "Kosongkan", danger: true})) return;
  try { await post("/api/logs/clear", {kind: this.tab}) } catch (e) { return uiAlert(e.message, "Gagal") }
  this.data[this.tab] = []; this.refresh(true);
 },
};
document.querySelectorAll("#lg_tabs button").forEach(b => b.onclick = () => Logs.setTab(b.dataset.k));
$("lg_level").onchange = $("lg_act").onchange = () => Logs.render();
$("lg_q").oninput = () => { clearTimeout(Logs._qt); Logs._qt = setTimeout(() => Logs.render(), 150) };
$("lg_export").onclick = () => Logs.exportTxt();
$("lg_clear").onclick = () => Logs.clear();
addEventListener("error", e => Logs.local("error", "browser", (e.message || "Error JavaScript") + (e.lineno ? ` (baris ${e.lineno})` : "")));
addEventListener("unhandledrejection", e => Logs.local("error", "browser", "Promise gagal: " + (e.reason && e.reason.message || e.reason)));

/* antrean unggahan (tampil di tab File aplikasi Logging) */
const Uploads = {
 jobs: [], seq: 0, busy: false,
 /** Masukkan file ke antrean. dest = folder tujuan (dicatat saat ini juga). */
 add(files, dest, sub = []) {
  files.forEach((file, i) => this.jobs.push({id: ++this.seq, file, dest, sub: sub[i] || "", state: "wait", loaded: 0, total: file.size, error: "", t0: 0, rate: 0}));
  this.render(); this.kick();
  const w = WM.get("logs");
  if (Logs.tab !== "file") Logs.setTab("file");
  if (!WM.mobile && !w.visible) w.show({focus: false});        // tampil di belakang jendela aktif
 },
 kick() {
  if (this.busy) return;
  const j = this.jobs.find(j => j.state === "wait"); if (!j) return;
  this.busy = true; this.send(j);
 },
 send(j) {
  j.state = "run"; j.loaded = 0; j.error = ""; j.t0 = performance.now(); j.rate = 0;
  const x = new XMLHttpRequest(); j.xhr = x;
  x.open("PUT", "/api/upload?path=" + enc(j.dest) + "&name=" + enc(j.file.name) + (j.sub ? "&sub=" + enc(j.sub) : ""));
  x.setRequestHeader("X-NAS-Request", "1");
  let lastT = j.t0, lastB = 0;
  x.upload.onprogress = e => {
   if (!e.lengthComputable) return; j.loaded = e.loaded; j.total = e.total;
   const now = performance.now(); if (now - lastT > 700) { const r = (e.loaded - lastB) / ((now - lastT) / 1000); j.rate = j.rate ? j.rate * .6 + r * .4 : r; lastT = now; lastB = e.loaded }
   this.update(j);
  };
  const finish = (state, error = "") => {
   j.state = state; j.error = error; j.xhr = null; this.busy = false;
   this.update(j); this.renderInfo();
   if (state === "ok") { FileManager.reloadFolders([j.dest, ...(j.sub ? [j.dest ? j.dest + "/" + j.sub : j.sub] : [])]); setTimeout(() => this.dismiss(j), 5000) }   // tercatat di log; baris hilang sendiri
   Logs.refresh();
   this.kick();
  };
  x.onload = () => { let r = {}; try { r = JSON.parse(x.responseText) } catch (_) {}
   if (x.status === 200) { j.savedAs = r.saved_as; finish("ok") } else finish("err", r.error || "HTTP " + x.status) };
  x.onerror = () => finish("err", "koneksi terputus");
  x.onabort = () => finish("cancel", "dibatalkan");
  x.send(j.file);
 },
 /** Folder yang diseret dari komputer: baca isinya (rekursif), lalu masukkan ke antrean seperti unggah folder */
 async addEntries(entries, dest) {
  const files = [], dirs = [];
  const readAll = d => new Promise(res => { const r = d.createReader(), out = [];
   const next = () => r.readEntries(b => { if (!b.length) return res(out); out.push(...b); next() }, () => res(out)); next() });   // readEntries memberi ±100 item per panggilan
  const walk = async (en, base) => {
   const p = base ? base + "/" + en.name : en.name;
   if (en.isFile) { const f = await new Promise(res => en.file(res, () => res(null))); if (f) files.push({file: f, path: p}) }
   else if (en.isDirectory) { const kids = await readAll(en); if (!kids.length) dirs.push(p); for (const k of kids) await walk(k, p) }
  };
  Logs.setTab("file"); $("up_sum").textContent = "Membaca isi folder…";
  for (const en of entries) await walk(en, "");
  this.addTree(files, dirs, dest);
 },
 /** items: [{file, path:"Folder/sub/nama.ext"}] (path tanpa "/" = file biasa); dirs: folder kosong "Folder/sub".
  *  Folder teratas dibuat dulu di dest; bila namanya sudah dipakai, server memberi nama baru, mis. "Foto (2)". */
 async addTree(items, dirs, dest) {
  const tops = [...new Set([...items.map(x => x.path), ...dirs].filter(p => p.includes("/") || dirs.includes(p)).map(p => p.split("/")[0]))];
  const name = {};
  for (const t of tops) {
   try { name[t] = (await post("/api/mkdir", {path: dest, name: t, unique: true})).name || t }
   catch (e) { uiAlert("Folder \"" + t + "\" tidak bisa dibuat: " + e.message, "Unggah folder"); return }
  }
  const rename = p => { const [t, ...rest] = p.split("/"); return [name[t] || t, ...rest].join("/") };
  for (const d of dirs) { const p = rename(d).split("/"), last = p.pop();
   if (p.length) try { await post("/api/mkdir", {path: dest, sub: p.join("/"), name: last, parents: true}) } catch (_) {} }
  const plain = items.filter(x => !x.path.includes("/")), nested = items.filter(x => x.path.includes("/"));
  if (plain.length) this.add(plain.map(x => x.file), dest);
  if (nested.length) this.add(nested.map(x => x.file), dest, nested.map(x => rename(x.path).split("/").slice(0, -1).join("/")));
  if (!items.length) { FileManager.reloadFolders([dest]); this.renderInfo() }
 },
 cancel(j) { if (j.state === "run" && j.xhr) j.xhr.abort(); else if (j.state === "wait") { j.state = "cancel"; j.error = "dibatalkan"; this.update(j); this.renderInfo() } },
 retry(j) { j.state = "wait"; j.error = ""; this.update(j); this.renderInfo(); this.kick() },
 dismiss(j) { if (!this.jobs.includes(j)) return; this.jobs = this.jobs.filter(x => x !== j); this.render() },
 clearDone() { this.jobs = this.jobs.filter(j => j.state === "run" || j.state === "wait"); this.render() },
 counts() { const c = {wait: 0, run: 0, ok: 0, err: 0, cancel: 0}; for (const j of this.jobs) c[j.state]++; return c },

 /* ----- tampilan ----- */
 rows: new Map(),
 row(j) {
  let r = this.rows.get(j.id); if (r) return r;
  const bar = el("i"), pct = el("span", {className: "upct"}), st = el("div", {className: "ust"}), btns = el("div", {className: "ubtns"});
  const name = el("div", {className: "unm", textContent: j.file.name, title: j.file.name});
  const to = [j.dest, j.sub].filter(Boolean).join("/");
  const dest = el("a", {className: "udest", textContent: "/" + to, title: "Buka folder tujuan", onclick: () => App.launch("files", {path: to})});
  r = {node: el("div", {className: "urow"}, el("div", {className: "uic"}), el("div", {className: "umain"}, el("div", {className: "uline"}, name, pct), el("div", {className: "ubar"}, bar), el("div", {className: "uline"}, st, dest)), btns),
   bar, pct, st, btns, ic: null};
  this.rows.set(j.id, r); return r;
 },
 update(j) {
  const r = this.row(j), f = j.total ? j.loaded / j.total : 0;
  r.node.className = "urow " + j.state;
  const ic = {wait: "wait", run: "upload", ok: "ok", err: "bad", cancel: "stop"}[j.state];
  if (r.ic !== ic) { r.node.firstChild.replaceChildren(I(ic)); r.ic = ic }
  r.bar.style.width = (j.state === "ok" ? 100 : f * 100).toFixed(1) + "%";
  r.pct.textContent = j.state === "run" ? (f * 100).toFixed(0) + "%" : j.state === "ok" ? bytes(j.total) : "";
  const left = j.rate > 0 ? (j.total - j.loaded) / j.rate : null;
  r.st.textContent = {wait: "Menunggu · " + bytes(j.total),
   run: bytes(j.loaded) + " / " + bytes(j.total) + (j.rate ? " · " + bytes(j.rate) + "/s" + (left != null ? " · sisa " + fmtDur(left) : "") : ""),
   ok: "Selesai" + (j.savedAs && j.savedAs !== j.file.name ? " · disimpan sebagai " + j.savedAs : ""),
   err: "Gagal: " + j.error, cancel: "Dibatalkan"}[j.state];
  const B = (ic, title, fn, cls = "") => { const b = el("button", {className: "more " + cls, title}, I(ic)); b.onclick = fn; return b };
  const key = j.state;
  if (r.btnState !== key) {
   r.btnState = key;
   r.btns.replaceChildren(...(j.state === "run" || j.state === "wait" ? [B("stop", "Batalkan", () => this.cancel(j))] :
    [...(j.state === "err" || j.state === "cancel" ? [B("reload", "Ulangi", () => this.retry(j))] : []), B("close", "Hapus dari daftar", () => this.dismiss(j), "x")]));
  }
 },
 render() {
  const live = new Set(this.jobs.map(j => j.id));
  for (const id of [...this.rows.keys()]) if (!live.has(id)) this.rows.delete(id);
  $("up_list").replaceChildren(...[...this.jobs].reverse().map(j => { this.update(j); return this.row(j).node }));
  $("up_box").hidden = Logs.tab !== "file" || !this.jobs.length;
  this.renderInfo();
 },
 /** Ringkasan di aplikasi Logging, tiap Pengelola File, dan lencana taskbar */
 renderInfo() {
  const c = this.counts(), active = c.run + c.wait;
  const run = this.jobs.filter(j => j.state === "run" || j.state === "wait");
  const tot = run.reduce((a, j) => a + j.total, 0), done = run.reduce((a, j) => a + j.loaded, 0);
  const sum = active ? `Mengunggah ${active} file · ${tot ? (100 * done / tot).toFixed(0) : 0}%`
   : [c.ok && c.ok + " selesai", c.err && c.err + " gagal", c.cancel && c.cancel + " dibatalkan"].filter(Boolean).join(" · ");
  $("up_sum").textContent = sum || "Unggahan";
  $("up_clear").disabled = !this.jobs.some(j => j.state !== "run" && j.state !== "wait");
  FileManager.each(f => {
   const a = f.$.upinfo;
   a.hidden = !active && !c.err;
   a.className = "f-upinfo" + (c.err && !active ? " bad" : "");
   a.textContent = active ? "⤒ " + sum : c.err ? "✖ " + c.err + " unggahan gagal — lihat" : "";
  });
  Logs.badge();
 },
};
$("up_clear").onclick = () => Uploads.clearDone();

/* =====================================================================
   14. APLIKASI: PRATINJAU (gambar, video, PDF — bisa banyak jendela)
   ===================================================================== */
let actx = null;
/* Isi ◀ ▶ dipisah per kelompok: gambar+video dan dokumen lain. Audio dibuka oleh aplikasi Musik. */
function pvGroup(f) { const t = pvType(f); return t === "img" || t === "video" ? "visual" : "doc" }
App.define({id: "preview", title: "Pratinjau", icon: "preview", color: "var(--peach)",
 single: false, template: "tpl-preview", noscroll: true, win: {x: 260, y: 30, w: 820, h: 660},
 create(win, args) {
  const node = win.body.firstElementChild, q = c => node.querySelector("." + c);
  const P = {win, node, list: [], idx: 0, cleanup: [], zoom: null, stage: q("pvstage"), name: q("pvname"),
   prev: q("pv-prev"), next: q("pv-next"), tab: q("pv-tab"), dl: q("pv-dl"), wall: q("pv-wall"), dup: q("pv-dup"), edit: q("pv-edit"), open: q("pv-open"),
   cur() { return this.list[this.idx] }};
  P.prev.onclick = () => pvStep(P, -1); P.next.onclick = () => pvStep(P, 1);
  P.wall.onclick = () => { const f = P.cur(); if (f) setWallpaper(f.p) };
  P.dup.onclick = () => { const f = P.cur(); App.launch("preview", f ? {file: f, list: P.list, newWindow: true} : {newWindow: true}) };
  P.edit.onclick = () => { const f = P.cur(); if (f) App.launch("editor", {file: f}) };
  P.open.onclick = async () => { const r = await chooser({title: "Buka di Pratinjau", mode: "media", start: P.cur() ? parentOf(P.cur().p) : ""}); if (r) pvLoad(P, r.file, r.list) };
  pvDrop(P);
  win.inst = P;
  if (args.file) pvLoad(P, args.file, args.list); else pvBlank(P);
  return P;
 },
 find: (w, a) => !!a.file && w.inst.cur() && w.inst.cur().p === a.file.p,
 reuse: a => !a.file,                              // dari menu/desktop: pakai jendela yang sudah ada
 onKey: (e, w) => previewKey(e, w.inst),
 onHide: w => w.inst.stage.querySelectorAll("video").forEach(v => v.pause()),
 onClose: w => stopMedia(w.inst),
});
/** Ganti isi jendela pratinjau dengan file baru (beserta daftar ◀ ▶ dari folder yang sama) */
function pvLoad(P, file, list) {
 if (typeOf(file).open === "music") return App.launch("music", {file, list});
 if (typeOf(file).open === "editor") return App.launch("editor", {file});
 const g = pvGroup(file);
 P.list = (list || [file]).filter(x => !x.dir && typeOf(x).open === "preview" && pvGroup(x) === g);
 if (!P.list.some(x => x.p === file.p)) P.list.unshift(file);
 P.idx = Math.max(0, P.list.findIndex(x => x.p === file.p));
 showPreview(P);
}
/** Jendela kosong: ajak memilih file atau menyeret file dari Pengelola File */
function pvBlank(P) {
 stopMedia(P); P.list = []; P.idx = 0;
 const b = el("button", {className: "btn"}, I("openfolder"), " Pilih file…"); b.onclick = () => P.open.click();
 P.stage.replaceChildren(el("div", {className: "pvempty"}, el("div", {className: "big"}, I("preview", "k-image")),
  el("div", {textContent: "Belum ada file yang dibuka."}), el("small", {textContent: "Pilih gambar, video, atau PDF dari NAS, atau seret file dari Pengelola File ke sini."}),
  el("div", {className: "powerrow", style: "justify-content:center;margin-top:12px"}, b)));
 P.win.setTitle("Pratinjau", "Pratinjau"); P.name.replaceChildren(el("small", {textContent: "Tidak ada file"}));
 for (const k of ["prev", "next"]) P[k].disabled = true;
 for (const k of ["wall", "edit"]) P[k].hidden = true;
 P.tab.removeAttribute("href"); P.dl.removeAttribute("href"); P.node.classList.add("blank");
}
/** Terima file yang diseret dari jendela Pengelola File */
function pvDrop(P) {
 const n = P.node, nas = e => e.dataTransfer.types.includes("application/x-nas-paths");
 n.addEventListener("dragover", e => { if (nas(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; n.classList.add("dropping") } });
 n.addEventListener("dragleave", e => { if (!n.contains(e.relatedTarget)) n.classList.remove("dropping") });
 n.addEventListener("drop", async e => {
  if (!nas(e)) return; e.preventDefault(); e.stopPropagation(); n.classList.remove("dropping");
  let paths = []; try { paths = JSON.parse(e.dataTransfer.getData("application/x-nas-paths")) } catch (_) {}
  if (!paths.length) return;
  const dir = parentOf(paths[0]);
  try {
   const {entries} = await api("/api/files?path=" + enc(dir));
   const list = entries.filter(f => !f.dir).map(f => ({...f, p: join(dir, f.name)})).sort((a, b) => a.name.localeCompare(b.name, "id", {numeric: true}));
   const f = list.find(x => x.p === paths[0]);
   if (!f) return uiAlert("Folder tidak bisa ditampilkan di Pratinjau. Seret sebuah file.", "Pratinjau");
   pvLoad(P, f, list);
  } catch (err) { uiAlert(err.message, "Gagal membuka") }
 });
}
function stopMedia(P) { P.cleanup.forEach(fn => { try { fn() } catch (_) {} }); P.cleanup = []; P.zoom = null; P.stage.classList.remove("idle", "media", "playing") }
function fmtDur(t) { if (!isFinite(t) || t < 0) return "0:00"; t = Math.floor(t); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = String(t % 60).padStart(2, "0"); return h ? h + ":" + String(m).padStart(2, "0") + ":" + s : m + ":" + s }
function toggleFS(node, media) {
 if (document.fullscreenElement) return document.exitFullscreen().catch(() => {});
 if (node.requestFullscreen) node.requestFullscreen().catch(() => {});
 else if (media && media.webkitEnterFullscreen) media.webkitEnterFullscreen();    // iPhone
}
/** Slider kustom (posisi lagu/video, volume, redup wallpaper). onSeek(fraksi, selesai) */
function slider({onSeek, tip}) {
 const fill = el("div", {className: "fill"}), buf = el("div", {className: "buf"}), thumb = el("div", {className: "thumb"}), tipx = el("div", {className: "tipx"});
 const s = el("div", {className: "slider"}, el("div", {className: "trk"}, buf, fill), thumb, tipx);
 const frac = e => { const r = s.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) };
 let drag = false;
 const o = {el: s, get dragging() { return drag },
  set(f) { fill.style.width = f * 100 + "%"; thumb.style.left = f * 100 + "%" }, setBuf(f) { buf.style.width = f * 100 + "%" }};
 s.onpointerdown = e => { e.stopPropagation(); drag = true; s.classList.add("drag"); s.setPointerCapture(e.pointerId); const f = frac(e); o.set(f); onSeek(f, false) };
 s.onpointermove = e => { const f = frac(e); if (tip) { tipx.textContent = tip(f); tipx.style.left = f * 100 + "%" } if (drag) { o.set(f); onSeek(f, false) } };
 s.onpointerup = s.onpointercancel = e => { if (!drag) return; drag = false; s.classList.remove("drag"); onSeek(frac(e), true) };
 return o;
}
/* bilah kontrol pemutar. pl = playlist (khusus audio) */
function mediaControls(m, {isVideo, stage, pl}) {
 const B = (k, title, cls = "") => el("button", {className: "mbtn " + cls, title}, I(k));
 const play = el("button", {className: "mbtn play", title: "Putar / jeda (Spasi)"});
 const time = el("span", {className: "mtime", textContent: "0:00 / 0:00"}), tcur = el("span", {className: "mtime", textContent: "0:00"}), tdur = el("span", {className: "mtime", textContent: "0:00"});
 const seek = slider({onSeek: f => { if (isFinite(m.duration)) m.currentTime = f * m.duration }, tip: f => fmtDur(f * (m.duration || 0))});
 const mute = el("button", {className: "mbtn", title: "Bisukan (M)"});
 const vol = slider({onSeek: f => { m.volume = f; m.muted = f === 0 }}); vol.el.classList.add("vol");
 const speeds = [0.5, 0.75, 1, 1.25, 1.5, 2];
 const spd = el("button", {className: "mbtn speed opt", title: "Kecepatan putar", textContent: "1×"});
 const setPlay = () => { play.replaceChildren(I(m.paused ? "play" : "pause")); stage.classList.toggle("playing", !m.paused) };
 const setVol = () => { mute.replaceChildren(I(m.muted || m.volume === 0 ? "mute" : m.volume < .5 ? "vol1" : "vol2")); if (!vol.dragging) vol.set(m.muted ? 0 : m.volume) };
 const upd = () => { time.textContent = fmtDur(m.currentTime) + " / " + fmtDur(m.duration); tcur.textContent = fmtDur(m.currentTime); tdur.textContent = fmtDur(m.duration);
  if (!seek.dragging) seek.set(m.duration > 0 && isFinite(m.duration) ? m.currentTime / m.duration : 0);
  try { const b = m.buffered; seek.setBuf(b.length && m.duration > 0 ? b.end(b.length - 1) / m.duration : 0) } catch (_) {} };
 play.onclick = () => { m.paused ? m.play().catch(() => {}) : m.pause() };
 mute.onclick = () => { if (m.muted || m.volume === 0) { m.muted = false; if (m.volume === 0) m.volume = .6 } else m.muted = true };
 spd.onclick = () => { const i = (speeds.indexOf(m.playbackRate) + 1) % speeds.length; m.playbackRate = speeds[i]; spd.textContent = speeds[i] + "×" };
 ["timeupdate", "durationchange", "progress", "loadedmetadata", "seeked", "emptied"].forEach(ev => m.addEventListener(ev, upd));
 ["play", "pause", "ended", "emptied"].forEach(ev => m.addEventListener(ev, setPlay));
 m.addEventListener("volumechange", setVol);
 setPlay(); setVol(); upd();
 let bar;
 if (pl) {                                          // audio: dua baris ala pemutar musik
  const shuf = B("shuffle", "Acak", "tg"), prev = B("prevtrack", "Lagu sebelumnya"), next = B("nexttrack", "Lagu berikutnya"), rep = el("button", {className: "mbtn tg", title: "Ulangi"});
  const sync = () => { shuf.classList.toggle("on", pl.shuffle); rep.replaceChildren(I(pl.repeat === "one" ? "repeat1" : "loop")); rep.classList.toggle("on", pl.repeat !== "off");
   rep.title = {off: "Ulangi: mati", all: "Ulangi: semua lagu", one: "Ulangi: lagu ini"}[pl.repeat]; shuf.title = "Acak: " + (pl.shuffle ? "aktif" : "mati") };
  shuf.onclick = () => { pl.toggleShuffle(); sync() }; rep.onclick = () => { pl.cycleRepeat(); sync() };
  prev.onclick = () => pl.prev(); next.onclick = () => pl.next(false); pl.sync = sync; sync();
  bar = el("div", {className: "mctl aud"}, el("div", {className: "r1"}, tcur, seek.el, tdur),
   el("div", {className: "r2"}, el("div", {className: "lft"}, spd), el("div", {className: "mid"}, shuf, prev, play, next, rep), el("div", {className: "rgt"}, mute, vol.el)));
 } else {
  const back = B("back10", "Mundur 10 detik"), fwd = B("fwd10", "Maju 10 detik"), loop = B("loop", "Ulangi", "opt tg");
  back.onclick = () => { m.currentTime = Math.max(0, m.currentTime - 10) };
  fwd.onclick = () => { if (isFinite(m.duration)) m.currentTime = Math.min(m.duration, m.currentTime + 10) };
  loop.onclick = () => { m.loop = !m.loop; loop.classList.toggle("on", m.loop) };
  const fs = isVideo ? B("fullscreen", "Layar penuh (F)") : null; if (fs) fs.onclick = () => toggleFS(stage, m);
  bar = el("div", {className: "mctl" + (isVideo ? " over" : "")}, back, play, fwd, time, seek.el, mute, vol.el, spd, loop, fs);
 }
 for (const ev of ["pointerdown", "click", "dblclick", "wheel"]) bar.addEventListener(ev, e => e.stopPropagation());
 return bar;
}
/* zoom & geser untuk gambar/video: roda mouse, cubit dua jari, dobel klik */
function zoomable(wrap, media, {onTap, cleanup = []} = {}) {
 let s = 1, x = 0, y = 0, start = null, moved = false, pinch = null, tapT = null; const pts = new Map();
 const W = () => wrap.clientWidth, Hh = () => wrap.clientHeight;
 const label = el("button", {title: "Pas ke jendela (0)", textContent: "100%"});
 const apply = () => { x = Math.min(0, Math.max(W() - W() * s, x)); y = Math.min(0, Math.max(Hh() - Hh() * s, y));
  media.style.transform = `translate(${x}px,${y}px) scale(${s})`; wrap.classList.toggle("zoomed", s > 1.001); label.textContent = Math.round(s * 100) + "%" };
 const zoomAt = (ns, px, py) => { ns = Math.min(8, Math.max(1, ns)); x = px - (px - x) * ns / s; y = py - (py - y) * ns / s; s = ns; apply() };
 const reset = () => { s = 1; x = 0; y = 0; apply() };
 const rel = e => { const r = wrap.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] };
 wrap.addEventListener("wheel", e => { e.preventDefault(); const [px, py] = rel(e); zoomAt(s * Math.exp(-e.deltaY * .0015), px, py) }, {passive: false});
 wrap.addEventListener("pointerdown", e => {
  wrap.setPointerCapture(e.pointerId); pts.set(e.pointerId, rel(e));
  if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = {d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, s}; moved = true }
  else { start = {p: rel(e), x, y}; moved = false } });
 wrap.addEventListener("pointermove", e => {
  if (!pts.has(e.pointerId)) return; pts.set(e.pointerId, rel(e));
  if (pts.size === 2 && pinch) { const [a, b] = [...pts.values()]; zoomAt(pinch.s * Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.d, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2); return }
  if (start) { const [px, py] = rel(e), dx = px - start.p[0], dy = py - start.p[1]; if (Math.abs(dx) + Math.abs(dy) > 5) moved = true;
   if (moved && s > 1.001) { x = start.x + dx; y = start.y + dy; wrap.classList.add("panning"); apply() } } });
 const end = e => { pts.delete(e.pointerId); wrap.classList.remove("panning");
  if (pts.size < 2) pinch = null;
  if (pts.size === 1) { const p = [...pts.values()][0]; start = {p, x, y} }
  else if (!pts.size) { if (!moved && start && onTap) { clearTimeout(tapT); tapT = setTimeout(onTap, 240) } start = null } };
 wrap.addEventListener("pointerup", end); wrap.addEventListener("pointercancel", end);
 wrap.addEventListener("dblclick", e => { clearTimeout(tapT); const [px, py] = rel(e); s > 1.01 ? reset() : zoomAt(2.5, px, py) });
 const ro_ = new ResizeObserver(apply); ro_.observe(wrap); cleanup.push(() => ro_.disconnect());
 const btn = (k, t, fn) => { const b = el("button", {title: t}, I(k)); b.onclick = fn; return b };
 label.onclick = reset;
 const zin = () => zoomAt(s * 1.4, W() / 2, Hh() / 2), zout = () => zoomAt(s / 1.4, W() / 2, Hh() / 2);
 const bar = el("div", {className: "zoombar"}, btn("zoomout", "Perkecil (−)", zout), label, btn("zoomin", "Perbesar (+)", zin));
 for (const ev of ["pointerdown", "click", "dblclick", "wheel"]) bar.addEventListener(ev, e => e.stopPropagation());
 return {bar, zoomIn: zin, zoomOut: zout, reset};
}
function autoHide(st, m, cleanup) {
 let t = null; const wake = () => { st.classList.remove("idle"); clearTimeout(t); t = setTimeout(() => { if (!m.paused) st.classList.add("idle") }, 2500) };
 st.addEventListener("pointermove", wake); st.addEventListener("pointerdown", wake); m.addEventListener("pause", wake); m.addEventListener("play", wake); wake();
 cleanup.push(() => { clearTimeout(t); st.removeEventListener("pointermove", wake); st.removeEventListener("pointerdown", wake) });
}
function shuffled(arr) { const a = [...arr]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]] } return a }
function pvHeader(P, f) {
 P.node.classList.remove("blank");
 P.win.setTitle("Pratinjau — " + f.name, f.name); P.win.setIcon("preview");
 P.name.replaceChildren(f.name, el("small", {textContent: bytes(f.size) + " · " + (P.idx + 1) + "/" + P.list.length}));
 P.tab.href = fileUrl(f.p, true); P.dl.href = fileUrl(f.p, false);
 P.prev.disabled = P.idx <= 0; P.next.disabled = P.idx >= P.list.length - 1;
 P.wall.hidden = pvType(f) !== "img";
 P.edit.hidden = !!pvType(f) || f.size > 2 * 1024 * 1024;
}
function showPreview(P) {
 const f = P.cur(); if (!f) return pvBlank(P);
 const typ = pvType(f);
 stopMedia(P);
 const url = fileUrl(f.p, true), [ik] = kind(f), st = P.stage;
 if (typ === "img") {
  st.classList.add("media");
  const img = el("img", {src: url, alt: f.name, draggable: false}), wrap = el("div", {className: "zoomwrap"}, img);
  P.zoom = zoomable(wrap, img, {cleanup: P.cleanup}); st.replaceChildren(wrap, P.zoom.bar);
 } else if (typ === "video") {
  st.classList.add("media");
  const v = el("video", {src: url, preload: "metadata", playsInline: true}), wrap = el("div", {className: "zoomwrap"}, v);
  P.zoom = zoomable(wrap, v, {cleanup: P.cleanup, onTap: () => { v.paused ? v.play().catch(() => {}) : v.pause() }});
  st.replaceChildren(wrap, P.zoom.bar, mediaControls(v, {isVideo: true, stage: st}));
  autoHide(st, v, P.cleanup); v.play().catch(() => {});
  v.addEventListener("play", () => Music.a.pause());              // video berbunyi: musik dijeda
  P.cleanup.push(() => { v.pause(); v.removeAttribute("src"); v.load() });
 } else if (typ === "pdf") st.replaceChildren(el("iframe", {src: url, title: f.name}));
 else {
  const ed = el("button", {className: "btn soft"}, I("editor"), " Buka dengan editor teks"); ed.onclick = () => App.launch("editor", {file: f});
  st.replaceChildren(el("div", {className: "pvempty"}, el("div", {className: "big"}, I(ik, "k-" + ik)), el("div", {textContent: "Pratinjau tidak tersedia untuk jenis file ini."}),
   el("div", {className: "powerrow", style: "justify-content:center;margin-top:12px"}, el("a", {className: "btn", href: fileUrl(f.p, false), style: "text-decoration:none"}, I("download"), " Unduh " + bytes(f.size)),
    f.size <= 2 * 1024 * 1024 ? ed : null)));
 }
 pvHeader(P, f);
}
function pvStep(P, d) { const n = P.idx + d; if (n < 0 || n >= P.list.length) return; P.idx = n; showPreview(P) }
function previewKey(e, P) {
 const m = P.stage.querySelector("video"), k = e.key.toLowerCase();
 if (k === " " && e.target.tagName === "BUTTON") return;            // tombol yang sedang fokus menangani spasi sendiri
 if (k === " " && m) { e.preventDefault(); m.paused ? m.play().catch(() => {}) : m.pause() }
 else if (e.shiftKey && m && (k === "arrowleft" || k === "arrowright")) { e.preventDefault(); m.currentTime = Math.max(0, m.currentTime + (k === "arrowleft" ? -5 : 5)) }
 else if (k === "arrowleft") pvStep(P, -1);
 else if (k === "arrowright") pvStep(P, 1);
 else if (k === "m" && m) m.muted = !m.muted;
 else if (k === "f" && m) toggleFS(P.stage, m);
 else if ((k === "+" || k === "=") && P.zoom) P.zoom.zoomIn();
 else if (k === "-" && P.zoom) P.zoom.zoomOut();
 else if (k === "0" && P.zoom) P.zoom.reset();
 else if (k === "o" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); P.open.click() }
}

/* =====================================================================
   14b. VISUALISASI SPEKTRUM AUDIO
   Skala frekuensi logaritmik (40 Hz – 16 kHz), level dalam dB dengan kemiringan
   +3 dB/oktaf supaya bass, mid, dan treble tampil seimbang. Naik seketika,
   turun cepat (release pendek) supaya terasa "punchy", plus garis puncak.
   ===================================================================== */
const VIZ = {fmin: 40, fmax: 16000, tilt: 3, floor: -78, ceil: -18, release: 2.6, peakHold: .22, peakFall: 1.1};
/** Sambungkan elemen audio ke penganalisis Web Audio (sekali per elemen; hanya bila konteks sudah berjalan). */
function vizAnalyser(a) {
 if (a._an !== undefined) return Promise.resolve(a._an);
 try {
  actx = actx || new (window.AudioContext || window.webkitAudioContext)();
  return actx.resume().then(() => {
   if (a._an !== undefined) return a._an;
   if (actx.state !== "running") return null;    // belum ada interaksi pengguna: jangan sambungkan (audio bisa bisu)
   const src = actx.createMediaElementSource(a), an = actx.createAnalyser();
   an.fftSize = 4096; an.smoothingTimeConstant = .35; an.minDecibels = -100; an.maxDecibels = -10;
   src.connect(an); an.connect(actx.destination); return a._an = an;
  }).catch(() => null);
 } catch (_) { a._an = null; return Promise.resolve(null) }
}
function audioViz(a, cv) {
 let raf = 0, an = null, buf = null, lvl = [], pk = [], pkT = [], last = performance.now();
 const hook = () => vizAnalyser(a).then(x => { if (x) { an = x; buf = new Float32Array(x.frequencyBinCount) } });
 a.addEventListener("play", hook); if (!a.paused) hook();
 const draw = now => {
  raf = requestAnimationFrame(draw);
  const dt = Math.min(.1, (now - last) / 1000); last = now;
  const w = cv.clientWidth, h = cv.clientHeight, d = devicePixelRatio || 1; if (!w || !h) return;   // tersembunyi: tidak menggambar
  if (cv.width !== Math.round(w * d) || cv.height !== Math.round(h * d)) { cv.width = Math.round(w * d); cv.height = Math.round(h * d) }
  const n = Math.max(16, Math.min(64, Math.floor(w / 9))), bw = w / n;
  if (lvl.length !== n) { lvl = new Array(n).fill(0); pk = new Array(n).fill(0); pkT = new Array(n).fill(0) }
  const live = an && !a.paused;
  if (live) an.getFloatFrequencyData(buf);
  const hz = an ? actx.sampleRate / an.fftSize : 0, t = now / 1000;
  for (let i = 0; i < n; i++) {
   let v;
   if (live) {
    const f0 = VIZ.fmin * Math.pow(VIZ.fmax / VIZ.fmin, i / n), f1 = VIZ.fmin * Math.pow(VIZ.fmax / VIZ.fmin, (i + 1) / n);
    let b0 = Math.floor(f0 / hz), b1 = Math.max(b0, Math.ceil(f1 / hz) - 1), db = -Infinity;
    for (let b = b0; b <= b1 && b < buf.length; b++) if (buf[b] > db) db = buf[b];
    db += VIZ.tilt * Math.log2(Math.sqrt(f0 * f1) / 1000);                       // kemiringan: treble diangkat, bass diturunkan
    v = Math.min(1, Math.max(0, (db - VIZ.floor) / (VIZ.ceil - VIZ.floor)));
    v = v * v * (1.6 - .6 * v);                                                  // kontras: bagian lemah ditekan, puncak tetap penuh
   } else v = a.paused || !a.src ? 0 : .12 + .1 * Math.abs(Math.sin(t * 3 + i * .55));   // tanpa Web Audio: animasi sederhana
   lvl[i] = v >= lvl[i] ? v : Math.max(v, lvl[i] - VIZ.release * dt);                    // attack seketika, release singkat
   if (lvl[i] >= pk[i]) { pk[i] = lvl[i]; pkT[i] = VIZ.peakHold } else if ((pkT[i] -= dt) < 0) pk[i] = Math.max(lvl[i], pk[i] - VIZ.peakFall * dt);
  }
  const g = cv.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h);
  const css = getComputedStyle(cv), gr = g.createLinearGradient(0, h, 0, 0);
  gr.addColorStop(0, css.getPropertyValue("--amber").trim() || "#FFB46B"); gr.addColorStop(1, css.getPropertyValue("--rose").trim() || "#F2668B");
  g.fillStyle = gr;
  for (let i = 0; i < n; i++) {
   const bh = Math.max(2, lvl[i] * (h - 4)), x = i * bw + 1.5, ww = Math.max(1, bw - 3);
   g.beginPath(); g.roundRect ? g.roundRect(x, h - bh, ww, bh, [2, 2, 0, 0]) : g.rect(x, h - bh, ww, bh); g.fill();
  }
  g.globalAlpha = .85; g.fillStyle = css.getPropertyValue("--white").trim() || "#fff";
  for (let i = 0; i < n; i++) if (pk[i] > .03) g.fillRect(i * bw + 1.5, h - 2 - pk[i] * (h - 4), Math.max(1, bw - 3), 2);
  g.globalAlpha = 1;
 };
 raf = requestAnimationFrame(draw);
 return () => { cancelAnimationFrame(raf); a.removeEventListener("play", hook) };
}

/* =====================================================================
   14c. APLIKASI: MUSIK (pustaka semua lagu di NAS + antrean putar)
   ===================================================================== */
const Music = {
 a: $("mu_audio"), node: $("app-music"), queue: [], idx: -1, order: [], pos: 0, src: "",
 shuffle: !!store("nas_shuffle"), repeat: store("nas_repeat") || "off", lib: null, libBusy: null, tab: "lib",
 init() {
  const a = this.a;
  a.loop = this.repeat === "one";
  $("mu_ctl").replaceWith(Object.assign(mediaControls(a, {isVideo: false, stage: this.node, pl: this}), {id: "mu_ctl"}));
  audioViz(a, $("mu_viz"));
  a.addEventListener("ended", () => this.next(true));
  a.addEventListener("play", () => { for (const w of WM.list("preview")) w.inst.stage.querySelectorAll("video").forEach(v => v.pause()); this.mark() });
  a.addEventListener("pause", () => this.mark());
  a.addEventListener("error", () => { if (a.src) $("mu_sub").textContent = "Gagal memutar file ini." });
  this.node.querySelectorAll(".mu-tabs button").forEach(b => b.onclick = () => this.setTab(b.dataset.t));
  $("mu_q").oninput = () => { clearTimeout(this._qt); this._qt = setTimeout(() => this.renderLib(), 150) };
  $("mu_all").onclick = () => this.playAll();
  $("mu_rescan").onclick = () => this.loadLib(true);
  if ("mediaSession" in navigator) try { const ms = navigator.mediaSession;
   ms.setActionHandler("play", () => a.play().catch(() => {})); ms.setActionHandler("pause", () => a.pause());
   ms.setActionHandler("previoustrack", () => this.prev()); ms.setActionHandler("nexttrack", () => this.next(false));
   ms.setActionHandler("seekto", e => { if (isFinite(a.duration)) a.currentTime = e.seekTime }) } catch (_) {}
  this.renderQueue(); this.setTab("lib");
 },
 setTab(t) { this.tab = t; this.node.dataset.t = t; this.node.querySelectorAll(".mu-tabs button").forEach(b => b.classList.toggle("on", b.dataset.t === t)); if (t === "lib") this.loadLib() },
 /* ----- antrean ----- */
 mkOrder() { const all = this.queue.map((_, i) => i); this.order = this.shuffle ? [this.idx, ...shuffled(all.filter(i => i !== this.idx))] : all; this.pos = Math.max(0, this.order.indexOf(this.idx)) },
 /** Ganti antrean lalu putar lagu ke-start. src = nama sumber (folder / "Semua lagu"). */
 setQueue(tracks, start = 0, src = "") {
  this.queue = tracks; this.src = src; this.idx = Math.max(0, Math.min(start, tracks.length - 1)); this.mkOrder();
  this.renderQueue(); if (tracks.length) this.play(this.idx);
 },
 play(i) {
  const t = this.queue[i]; if (!t) return;
  this.idx = i; if (this.order[this.pos] !== i) { if (this.shuffle) this.mkOrder(); else this.pos = i }
  const a = this.a; a.src = fileUrl(t.p, true); a.play().catch(() => {});
  const nm = t.name.replace(/\.[^.]+$/, ""), folder = parentOf(t.p);
  $("mu_title").textContent = nm; $("mu_title").title = t.name;
  $("mu_sub").textContent = (folder ? folder.split("/").pop() : "Share") + " · lagu " + (i + 1) + " dari " + this.queue.length;
  const w = WM.get("music"); if (w) { w.setTitle("Musik — " + nm, nm) }
  const meta = art => { if ("mediaSession" in navigator) try { navigator.mediaSession.metadata = new MediaMetadata({title: nm, artist: "NasPI", album: folder || "Share",
   artwork: art ? [{src: new URL(art, location.href).href, sizes: "512x512"}] : []}) } catch (_) {} };
  meta(null); this.setCover(t, meta);
  this.mark();
 },
 /** Cover art lagu di jendela "Diputar"; tanpa cover = ikon musik bawaan. */
 setCover(t, done) {
  const box = $("mu_cover"), old = box.querySelector("img.art"); box.classList.remove("has-art");
  if (!t) { if (old) old.remove(); return }
  const url = coverUrl(t), im = el("img", {className: "art", alt: "", draggable: false});
  im.onload = () => { if (this.queue[this.idx] !== t) return; box.querySelectorAll("img.art").forEach(x => x !== im && x.remove()); box.classList.add("has-art"); if (done) done(url) };
  im.onerror = () => { im.remove(); if (this.queue[this.idx] === t && old) old.remove() };
  box.append(im); im.src = url;
 },
 next(auto) {
  if (!this.queue.length) return;
  if (this.pos + 1 < this.order.length) this.pos++;
  else if (this.repeat === "all") { if (this.shuffle) this.order = shuffled(this.order); this.pos = 0 }
  else { if (auto) { this.a.currentTime = 0; this.a.pause() } return }
  this.play(this.order[this.pos]);
 },
 prev() {
  const a = this.a; if (a.currentTime > 3 || !this.queue.length) { a.currentTime = 0; return }
  if (this.pos > 0) this.pos--; else if (this.repeat === "all") this.pos = this.order.length - 1; else { a.currentTime = 0; return }
  this.play(this.order[this.pos]);
 },
 toggleShuffle() { this.shuffle = !this.shuffle; store("nas_shuffle", this.shuffle); if (this.queue.length) this.mkOrder() },
 cycleRepeat() { this.repeat = {off: "all", all: "one", one: "off"}[this.repeat]; store("nas_repeat", this.repeat); this.a.loop = this.repeat === "one" },
 sync() {},                                        // diganti oleh mediaControls
 stop() { const a = this.a; a.pause(); a.removeAttribute("src"); a.load(); this.queue = []; this.idx = -1; this.renderQueue(); this.setCover(null);
  $("mu_title").textContent = "Belum ada lagu"; $("mu_sub").textContent = "Pilih lagu dari Pustaka, atau buka file audio dari Pengelola File.";
  const w = WM.get("music"); if (w) w.setTitle("Musik", "Musik"); if ("mediaSession" in navigator) try { navigator.mediaSession.metadata = null } catch (_) {} },
 /** Tandai lagu yang sedang diputar di antrean & pustaka */
 mark() {
  const cur = this.queue[this.idx], p = cur && cur.p, playing = !this.a.paused;
  this.node.classList.toggle("playing", playing);
  this.node.querySelectorAll(".ptrk").forEach(r => r.classList.toggle("cur", r.dataset.p === p));
 },
 row(t, i, onclick, sub) {
  const r = el("div", {className: "ptrk"}, el("span", {className: "tn", textContent: i + 1}),
   el("span", {className: "pth"}, I("audio"), artImg(thumbUrl(t), "")),
   el("span", {className: "tt", title: t.name}, t.name.replace(/\.[^.]+$/, ""), sub ? el("small", {textContent: sub}) : null),
   el("span", {className: "eq"}, el("i"), el("i"), el("i")));
  r.dataset.p = t.p; r.onclick = onclick;
  r.oncontextmenu = e => { e.preventDefault(); showMenu(e.clientX, e.clientY, [
   mi("play", "Putar", onclick), mi("folder", "Buka lokasi file", () => App.launch("files", {path: parentOf(t.p)})),
   mi("download", "Unduh", () => { location.href = fileUrl(t.p, false) })], {title: t.name}) };
  return r;
 },
 renderQueue() {
  const q = $("mu_queue");
  if (!this.queue.length) return q.replaceChildren(el("h4", {}, el("span", {textContent: "Antrean"})), el("div", {className: "empty", textContent: "Antrean kosong."}));
  q.replaceChildren(el("h4", {}, el("span", {textContent: "Antrean · " + (this.src || "Share")}), el("span", {textContent: this.queue.length + " lagu"})),
   ...this.queue.map((t, i) => this.row(t, i, () => this.play(i))));
  this.mark();
 },
 /* ----- pustaka ----- */
 loadLib(refresh) {
  if (this.lib && !refresh) return this.renderLib();
  if (this.libBusy) return this.libBusy;
  if (!this.lib) $("mu_lib").replaceChildren(el("div", {className: "empty", textContent: "Memindai lagu di NAS…"}));
  return this.libBusy = api("/api/media" + (refresh ? "?refresh=1" : "")).then(r => { this.lib = r; this.renderLib() })
   .catch(e => $("mu_lib").replaceChildren(el("div", {className: "empty", textContent: "Gagal memuat: " + e.message}))).finally(() => { this.libBusy = null });
 },
 filtered() {
  const q = $("mu_q").value.trim().toLowerCase(), all = (this.lib && this.lib.tracks) || [];
  return q ? all.filter(t => t.p.toLowerCase().includes(q)) : all;
 },
 renderLib() {
  const box = $("mu_lib"), list = this.filtered(), all = (this.lib && this.lib.tracks) || [];
  if (!all.length) return box.replaceChildren(el("div", {className: "empty", textContent: "Belum ada file musik di NAS. Unggah MP3, FLAC, M4A, OGG, atau WAV lewat Pengelola File."}));
  if (!list.length) return box.replaceChildren(el("div", {className: "empty", textContent: "Tidak ada lagu yang cocok."}));
  const groups = new Map();
  for (const t of list) { const f = parentOf(t.p); if (!groups.has(f)) groups.set(f, []); groups.get(f).push(t) }
  const out = [el("div", {className: "info", textContent: list.length + " lagu dalam " + groups.size + " folder" + (this.lib.limited ? " (pemindaian dibatasi)" : "")})];
  let shown = 0;
  for (const [f, tracks] of [...groups].sort((a, b) => a[0].localeCompare(b[0], "id", {numeric: true}))) {
   if (shown > 1500) { out.push(el("div", {className: "empty", textContent: "…dan lainnya. Gunakan pencarian untuk mempersempit."})); break }
   const name = f ? f.split("/").pop() : "Share", play = el("button", {className: "mbtn", title: "Putar folder ini"}, I("play"));
   play.onclick = e => { e.stopPropagation(); this.setQueue(tracks, 0, name); this.setTab("now") };
   const head = el("div", {className: "mu-folder"}, el("span", {className: "fth"}, I("album"), artImg(thumbUrl(tracks[0]), "")), el("span", {className: "tt"}, name, el("small", {textContent: "/" + f})), el("span", {className: "n", textContent: tracks.length}), play);
   out.push(head, ...tracks.map((t, i) => this.row(t, i, () => { this.setQueue(tracks, i, name); if (WM.mobile || this.node.clientWidth < 620) this.setTab("now") })));
   shown += tracks.length;
  }
  box.replaceChildren(...out); this.mark();
 },
 async playAll() {
  await this.loadLib(); const list = this.filtered(); if (!list.length) return;
  if (!this.shuffle) { this.shuffle = true; store("nas_shuffle", true); this.sync() }
  this.setQueue(list, Math.floor(Math.random() * list.length), $("mu_q").value.trim() ? "Hasil cari" : "Semua lagu"); this.setTab("now");
 },
 /** Dibuka dari Pengelola File: antrean = semua lagu di folder yang sama */
 open(file, list) {
  const tracks = (list || [file]).filter(x => !x.dir && typeOf(x).open === "music");
  if (!tracks.some(x => x.p === file.p)) tracks.unshift(file);
  const f = parentOf(file.p);
  this.setQueue(tracks, tracks.findIndex(x => x.p === file.p), f ? f.split("/").pop() : "Share"); this.setTab("now");
 },
};
App.define({id: "music", title: "Musik", icon: "music", color: "var(--rose)", el: "app-music", noscroll: true,
 win: {x: 180, y: 50, w: 760, h: 560},
 onLaunch: (w, a) => { if (a.file) Music.open(a.file, a.list) },
 onKey(e) {
  const a = Music.a, k = e.key.toLowerCase();
  if (e.target.tagName === "INPUT") return;
  if (k === " " && e.target.tagName !== "BUTTON") { e.preventDefault(); if (a.src) a.paused ? a.play().catch(() => {}) : a.pause() }
  else if (e.shiftKey && k === "arrowright") Music.next(false);
  else if (e.shiftKey && k === "arrowleft") Music.prev();
  else if (k === "arrowright" && isFinite(a.duration)) a.currentTime = Math.min(a.duration, a.currentTime + 5);
  else if (k === "arrowleft") a.currentTime = Math.max(0, a.currentTime - 5);
  else if (k === "m") a.muted = !a.muted;
 },
 onClose: () => Music.stop(),                     // tutup = berhenti; minimize = tetap diputar
});

/* =====================================================================
   14d. APLIKASI: TEMPAT SAMPAH (disembunyikan saat mode demo)
   ===================================================================== */
const TRASH_DAYS = 60;
const Trash = {
 items: [], sel: new Set(), days: TRASH_DAYS, busy: null,
 refresh() {
  if (DEMO || !WM.visible("trash")) return Promise.resolve();
  return this.busy = this.busy || api("/api/trash").then(r => { this.items = r.items; this.days = r.days; this.size = r.size;
   const ids = new Set(r.items.map(x => x.id)); this.sel = new Set([...this.sel].filter(x => ids.has(x))); this.render() })
   .catch(e => { $("tr_list").replaceChildren(el("div", {className: "empty", textContent: "Gagal memuat: " + e.message})) }).finally(() => { this.busy = null });
 },
 render() {
  const list = $("tr_list"), n = this.items.length, s = this.sel.size;
  $("tr_empty_msg").hidden = n > 0; list.hidden = !n;
  $("tr_sum").replaceChildren(s ? el("b", {textContent: s + " dipilih"}) : n + " item", " · " + bytes(this.size || 0) + " · terhapus otomatis setelah " + this.days + " hari");
  $("tr_restore").disabled = $("tr_delete").disabled = !s; $("tr_empty").disabled = !n;
  list.replaceChildren(...this.items.map(m => {
   const [ik] = kind({name: m.name, dir: m.dir}), on = this.sel.has(m.id), dir = parentOf(m.path);
   const loc = el("a", {textContent: "/" + dir, title: "Buka lokasi asal", onclick: e => { e.stopPropagation(); App.launch("files", {path: dir}) }});
   const r = el("div", {className: "trow" + (on ? " sel" : "")},
    el("input", {type: "checkbox", className: "chk", checked: on, onclick: e => { e.stopPropagation(); this.toggle(m.id) }}),
    el("span", {className: "ic"}, I(ik, "k-" + ik)),
    el("span", {className: "nm"}, el("b", {textContent: m.name, title: m.path}), el("small", {}, "dari ", loc)),
    el("span", {className: "dt", textContent: new Date(m.deleted * 1000).toLocaleString("id-ID", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"})}),
    el("span", {className: "left" + (m.left <= 7 ? " soon" : ""), textContent: m.left < 1 ? "hari ini" : Math.ceil(m.left) + " hari lagi"}),
    el("span", {className: "sz", textContent: bytes(m.size || 0)}));
   r.onclick = e => { if (coarse || e.ctrlKey || e.metaKey) this.toggle(m.id); else { this.sel = new Set([m.id]); this.render() } };
   r.ondblclick = () => { if (!coarse) this.restore([m.id]) };
   r.oncontextmenu = e => { e.preventDefault(); if (!this.sel.has(m.id)) { this.sel = new Set([m.id]); this.render() } this.menu(e.clientX, e.clientY) };
   return r;
  }));
 },
 toggle(id) { this.sel.has(id) ? this.sel.delete(id) : this.sel.add(id); this.render() },
 menu(x, y) {
  const ids = [...this.sel], one = ids.length === 1 ? this.items.find(m => m.id === ids[0]) : null;
  showMenu(x, y, [mi("restore", "Pulihkan", () => this.restore(ids)), one && mi("folder", "Buka lokasi asal", () => App.launch("files", {path: parentOf(one.path)})),
   "-", mi("close", "Hapus permanen…", () => this.remove(ids), {danger: true})], {title: one ? one.name : ids.length + " item dipilih"});
 },
 async restore(ids) {
  if (!ids.length) return;
  try { const r = await post("/api/trash/restore", {ids}); report(r) } catch (e) { uiAlert(e.message, "Gagal memulihkan") }
  const dirs = this.items.filter(m => ids.includes(m.id)).map(m => parentOf(m.path));
  this.sel.clear(); FileManager.reloadFolders(dirs); this.refresh();
 },
 async remove(ids, all = false) {
  const n = all ? this.items.length : ids.length; if (!n) return;
  const msg = all ? `Kosongkan Tempat Sampah?\n\n${n} item (${bytes(this.size || 0)}) akan dihapus permanen.` : `Hapus permanen ${n} item?`;
  if (!await uiConfirm(msg + "\n\nTindakan ini tidak bisa dibatalkan.", {title: all ? "Kosongkan" : "Hapus permanen", ok: "Hapus permanen", danger: true})) return;
  try { report(await post("/api/trash/delete", all ? {all: true} : {ids})) } catch (e) { uiAlert(e.message, "Gagal menghapus") }
  this.sel.clear(); this.refresh();
 },
};
$("tr_restore").onclick = () => Trash.restore([...Trash.sel]);
$("tr_delete").onclick = () => Trash.remove([...Trash.sel]);
$("tr_empty").onclick = () => Trash.remove([], true);
App.define({id: "trash", title: "Tempat Sampah", short: "Sampah", icon: "trashapp", color: "var(--slate, #8A94A6)", el: "app-trash",
 win: {x: 220, y: 70, w: 720, h: 480},
 hidden: () => DEMO, hiddenMsg: "Tempat Sampah tidak tersedia selama mode demo.",
 onShow: () => Trash.refresh(),
 onKey(e) {
  const k = e.key;
  if (k === "Delete") Trash.remove([...Trash.sel]);
  else if (k === "Enter") Trash.restore([...Trash.sel]);
  else if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === "a") { e.preventDefault(); Trash.sel = new Set(Trash.items.map(m => m.id)); Trash.render() }
 },
});
setInterval(() => Trash.refresh(), 30000);

/* =====================================================================
   15. APLIKASI: EDITOR TEKS (bisa banyak jendela)
   ===================================================================== */
/** Simpan teks ke NAS. isNew = gagal bila nama sudah ada; version = versi saat dibuka (deteksi bentrok). */
async function saveText(path, text, {isNew = false, version = null, force = false} = {}) {
 const qs = "path=" + enc(path) + (isNew ? "&new=1" : "") + (force ? "&force=1" : "");
 const headers = {...H, "Content-Type": "text/plain; charset=utf-8"};
 if (version) headers["X-NAS-Version"] = version;
 return api("/api/text?" + qs, {method: "PUT", headers, body: text});
}
const ED_FONT = [11, 12, 13, 14, 15, 16, 18, 20, 22, 24, 28, 32];
const HL_MAX = 600000;                            // teks lebih panjang: sorotan hasil cari dimatikan (supaya tetap ringan)

class Editor {
 constructor(win, file) {
  this.win = win; this.node = win.body.firstElementChild;
  const q = c => this.node.querySelector("." + c);
  this.$ = {save: q("e-save"), saveas: q("e-saveas"), find: q("e-find"), repl: q("e-repl"), wrap: q("e-wrap"), fdown: q("e-fdown"), fup: q("e-fup"),
   fsize: q("e-fsize"), reload: q("e-reload"), dl: q("e-dl"), panel: q("efind"), q: q("e-q"), r: q("e-r"), rrow: q("e-rrow"), cs: q("e-case"), re: q("e-re"),
   count: q("e-count"), prev: q("e-prev"), next: q("e-next"), r1: q("e-r1"), rall: q("e-rall"), fclose: q("e-fclose"), warn: q("ewarn"),
   ta: q("etext"), hl: q("ehl"), hlIn: q("ehl-in"), pos: q("e-pos"), info: q("e-info"), eol: q("e-eol"), mod: q("e-mod")};
  this.path = file ? file.p : null; this.name = file ? file.name : "Tanpa judul.txt";
  this.folder = file ? parentOf(file.p) : (FileManager.all.size ? [...FileManager.all].pop().cwd : "");
  this.version = null; this.eol = "\n"; this.bom = false; this.saved = ""; this.readOnly = false;
  this.wrapOn = store("nas_ed_wrap") ?? true; this.font = store("nas_ed_font") || 14;
  this.matches = []; this.mi = -1; this.caseS = false; this.useRe = false;
  this.wire(); this.applyPrefs();
  if (this.path) this.load(); else { this.setText(""); this.updTitle(); setTimeout(() => this.$.ta.focus(), 30) }
 }
 get dirty() { return !this.readOnly && this.$.ta.value !== this.saved }

 /* ----- muat & simpan ----- */
 async load() {
  const $ = this.$;
  $.ta.value = ""; $.ta.placeholder = "Memuat…"; $.ta.readOnly = true;
  try {
   const t = await api("/api/text?path=" + enc(this.path));
   this.version = t.version; this.bom = t.bom;
   this.eol = /\r\n/.test(t.text) ? "\r\n" : "\n";
   this.setText(t.text.replace(/\r\n/g, "\n"));
   const warn = t.binary ? "File ini sepertinya bukan file teks (berisi data biner). Dibuka hanya-baca." :
    t.truncated ? `File terlalu besar (${bytes(t.size)}); hanya 2 MB pertama yang ditampilkan, hanya-baca.` :
    t.lossy ? "File ini bukan UTF-8. Beberapa karakter tidak bisa ditampilkan; menyimpan akan menggantinya dengan �." : "";
   this.setReadOnly(t.binary || t.truncated, warn, t.lossy && !t.binary && !t.truncated);
  } catch (e) { this.setText(""); this.setReadOnly(true, "Gagal memuat: " + e.message) }
  $.ta.placeholder = ""; this.updTitle(); this.updPos();
  if (!this.readOnly) { $.ta.focus(); $.ta.setSelectionRange(0, 0); $.ta.scrollTop = 0 }
 }
 setText(t) { this.$.ta.value = t; this.saved = t; this.updInfo(); this.findUpdate() }
 setReadOnly(ro, msg = "", lossy = false) {
  this.readOnly = ro; this.$.ta.readOnly = ro; this.$.save.disabled = ro; this.$.rrow.classList.toggle("off", ro);
  this.$.warn.hidden = !msg; this.$.warn.replaceChildren(...(msg ? [I("warn"), " " + msg] : []));
  if (lossy) { const b = el("button", {className: "btn soft", textContent: "Mengerti"}); b.onclick = () => { this.$.warn.hidden = true }; this.$.warn.append(" ", b) }
 }
 /** Teks siap disimpan: baris dikembalikan ke format aslinya (CRLF/LF) dan BOM dipertahankan */
 output() { let t = this.$.ta.value; if (this.eol === "\r\n") t = t.replace(/\n/g, "\r\n"); return (this.bom ? "﻿" : "") + t }
 async save() {
  if (this.readOnly) return false;
  if (!this.path) return this.saveAs();
  const text = this.$.ta.value;
  try {
   const r = await saveText(this.path, this.output(), {version: this.version});
   this.version = r.version; this.saved = text;
  } catch (e) {
   if (e.data && e.data.conflict) {
    if (!await uiConfirm("File \"" + this.name + "\" sudah diubah di tempat lain (misalnya lewat Samba atau jendela lain) sejak dibuka.\n\nTimpa dengan isi editor ini?", {title: "Bentrok perubahan", ok: "Timpa", danger: true})) return false;
    try { const r = await saveText(this.path, this.output(), {force: true}); this.version = r.version; this.saved = text } catch (e2) { uiAlert(e2.message, "Gagal menyimpan"); return false }
   } else { uiAlert(e.message, "Gagal menyimpan"); return false }
  }
  this.updTitle(); this.flash("Tersimpan"); FileManager.reloadFolders([parentOf(this.path)]);
  return true;
 }
 async saveAs() {
  const folder = await chooser({title: "Simpan ke folder…", mode: "folder", start: this.folder}); if (folder == null) return false;
  const name = await uiPrompt("Nama file:", this.name, "Simpan sebagai", {icon: "saveas"}); if (!name) return false;
  const p = join(folder, name), text = this.$.ta.value;
  try { var r = await saveText(p, this.output(), {isNew: true}) }
  catch (e) {
   if (!(e.data && e.data.exists)) { uiAlert(e.message, "Gagal menyimpan"); return false }
   if (!await uiConfirm("\"" + name + "\" sudah ada di /" + folder + ". Timpa?", {title: "File sudah ada", ok: "Timpa", danger: true})) return false;
   try { r = await saveText(p, this.output(), {force: true}) } catch (e2) { uiAlert(e2.message, "Gagal menyimpan"); return false }
  }
  this.path = p; this.name = name; this.folder = folder; this.version = r.version; this.saved = text;
  this.setReadOnly(false); this.updTitle(); this.flash("Tersimpan"); FileManager.reloadFolders([folder]);
  return true;
 }
 async reload() {
  if (!this.path) return;
  if (this.dirty && !await uiConfirm("Buang perubahan yang belum disimpan dan muat ulang dari NAS?", {ok: "Muat ulang", danger: true})) return;
  this.load();
 }
 flash(t) { const m = this.$.mod; m.textContent = t; m.className = "e-mod ok"; clearTimeout(this._fl); this._fl = setTimeout(() => this.updTitle(), 1600) }

 /* ----- tampilan ----- */
 updTitle() {
  const d = this.dirty;
  this.win.setTitle((d ? "● " : "") + this.name + (this.path && parentOf(this.path) ? " — /" + parentOf(this.path) : "") + (this.readOnly ? " (hanya-baca)" : ""), (d ? "● " : "") + this.name);
  this.$.mod.textContent = this.readOnly ? "Hanya-baca" : d ? "Belum disimpan" : this.path ? "Tersimpan" : "Baru";
  this.$.mod.className = "e-mod" + (d ? " dirty" : "");
  this.$.dl.hidden = !this.path; if (this.path) this.$.dl.href = fileUrl(this.path, false);
  this.$.reload.hidden = !this.path;
  this.$.eol.textContent = (this.eol === "\r\n" ? "CRLF" : "LF") + " · UTF-8" + (this.bom ? " BOM" : "");
 }
 updInfo() { const v = this.$.ta.value; this.$.info.textContent = v.length.toLocaleString("id-ID") + " karakter · " + (v ? v.split("\n").length : 1).toLocaleString("id-ID") + " baris" }
 updPos() {
  const ta = this.$.ta, i = ta.selectionStart, before = ta.value.slice(0, i), line = before.split("\n").length, col = i - before.lastIndexOf("\n");
  const n = Math.abs(ta.selectionEnd - ta.selectionStart);
  this.$.pos.textContent = `Baris ${line}, Kolom ${col}` + (n ? ` · ${n} dipilih` : "");
 }
 applyPrefs() {
  const ta = this.$.ta;
  ta.wrap = this.wrapOn ? "soft" : "off";
  this.node.classList.toggle("nowrap", !this.wrapOn); this.$.wrap.classList.toggle("on", this.wrapOn);
  this.node.style.setProperty("--efs", this.font + "px"); this.$.fsize.textContent = this.font + "px";
  this.findUpdate();
 }
 setFont(d) { const i = Math.max(0, Math.min(ED_FONT.length - 1, ED_FONT.indexOf(this.font) + d)); this.font = ED_FONT[i < 0 ? 3 : i]; store("nas_ed_font", this.font); this.applyPrefs() }
 toggleWrap() { this.wrapOn = !this.wrapOn; store("nas_ed_wrap", this.wrapOn); this.applyPrefs() }

 /* ----- cari & ganti ----- */
 openFind(replace) {
  const $ = this.$; $.panel.hidden = false; $.rrow.hidden = !replace;
  $.find.classList.add("on"); $.repl.classList.toggle("on", replace);
  const sel = $.ta.value.slice($.ta.selectionStart, $.ta.selectionEnd);
  if (sel && !sel.includes("\n")) $.q.value = sel;
  (replace && $.q.value ? $.r : $.q).focus(); $.q.select();
  this.findUpdate();
 }
 closeFind() { const $ = this.$; $.panel.hidden = true; $.find.classList.remove("on"); $.repl.classList.remove("on"); this.matches = []; this.mi = -1; this.drawHL(); $.ta.focus() }
 regex() {
  const q = this.$.q.value; if (!q) return null;
  try { return new RegExp(this.useRe ? q : q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "g" + (this.caseS ? "" : "i") + "m") }
  catch (e) { return e }
 }
 /** Hitung ulang semua hasil cari (dipanggil saat teks/kata kunci berubah) */
 findUpdate() {
  if (!this.$ || this.$.panel.hidden) { this.matches = []; this.drawHL(); return }
  const re = this.regex(), v = this.$.ta.value; this.matches = [];
  if (re instanceof Error) { this.$.count.textContent = "regex salah"; this.$.count.className = "e-count bad"; this.drawHL(); return }
  if (re) { let m; while ((m = re.exec(v)) && this.matches.length < 20000) { if (m[0] === "") { re.lastIndex++; continue } this.matches.push([m.index, m.index + m[0].length]) } }
  const pos = this.$.ta.selectionStart;
  this.mi = this.matches.length ? Math.max(0, this.matches.findIndex(([a]) => a >= pos)) : -1;
  if (this.mi < 0 && this.matches.length) this.mi = 0;
  this.updCount(); this.drawHL();
 }
 updCount() {
  const n = this.matches.length, c = this.$.count;
  c.className = "e-count" + (this.$.q.value && !n ? " bad" : "");
  c.textContent = !this.$.q.value ? "" : n ? `${this.mi + 1} / ${n}${n >= 20000 ? "+" : ""}` : "Tidak ditemukan";
 }
 go(d) {
  const n = this.matches.length; if (!n) return;
  this.mi = (this.mi + d + n) % n; const [a, b] = this.matches[this.mi];
  const ta = this.$.ta, keep = document.activeElement;
  ta.focus(); ta.setSelectionRange(a, b);
  this.scrollTo(a); if (keep && keep !== ta && this.$.panel.contains(keep)) keep.focus();
  this.updCount(); this.drawHL(); this.updPos();
 }
 scrollTo(i) {
  const mark = this.$.hlIn.querySelector("mark.cur");
  const ta = this.$.ta;
  if (mark) { const y = mark.offsetTop, x = mark.offsetLeft; if (y < ta.scrollTop || y > ta.scrollTop + ta.clientHeight - 40) ta.scrollTop = Math.max(0, y - ta.clientHeight / 3);
   if (!this.wrapOn && (x < ta.scrollLeft || x > ta.scrollLeft + ta.clientWidth - 40)) ta.scrollLeft = Math.max(0, x - ta.clientWidth / 3); return }
  const line = ta.value.slice(0, i).split("\n").length, lh = this.font * 1.5;   // tanpa sorotan: perkirakan dari nomor baris
  ta.scrollTop = Math.max(0, (line - 1) * lh - ta.clientHeight / 3);
 }
 /** Insert teks lewat execCommand supaya Ctrl+Z tetap bisa membatalkan */
 insert(a, b, text) {
  const ta = this.$.ta; ta.focus(); ta.setSelectionRange(a, b);
  if (!document.execCommand("insertText", false, text)) ta.setRangeText(text, a, b, "end");
  this.onInput();
 }
 replaceOne() {
  if (this.readOnly || !this.matches.length) return;
  const [a, b] = this.matches[this.mi], ta = this.$.ta;
  if (ta.selectionStart !== a || ta.selectionEnd !== b) return this.go(0);      // pilih dulu hasil yang akan diganti
  const re = this.regex(), src = ta.value.slice(a, b), rep = this.useRe ? src.replace(new RegExp(re.source, re.flags.replace("g", "")), this.$.r.value) : this.$.r.value;
  this.insert(a, b, rep);
  const pos = a + rep.length; this.findUpdate();
  this.mi = this.matches.findIndex(([x]) => x >= pos); if (this.mi < 0) this.mi = 0;
  if (this.matches.length) this.go(0); this.$.r.focus();
 }
 replaceAll() {
  if (this.readOnly) return; const re = this.regex(); if (!re || re instanceof Error) return;
  const n = this.matches.length; if (!n) return;
  const ta = this.$.ta, v = ta.value, out = this.useRe ? v.replace(re, this.$.r.value) : v.replace(re, () => this.$.r.value);
  this.insert(0, v.length, out); ta.setSelectionRange(0, 0);
  this.findUpdate(); this.flash(n + " diganti");
 }
 /* sorotan hasil cari: lapisan di belakang textarea yang meniru teksnya */
 drawHL() {
  const $ = this.$; if (!$) return;
  if (!this.matches.length || $.ta.value.length > HL_MAX) { if ($.hlIn.firstChild) $.hlIn.replaceChildren(); return }
  const v = $.ta.value, frag = []; let last = 0;
  this.matches.forEach(([a, b], k) => { frag.push(document.createTextNode(v.slice(last, a)), el("mark", {className: k === this.mi ? "cur" : "", textContent: v.slice(a, b)})); last = b });
  frag.push(document.createTextNode(v.slice(last) + "\n"));
  $.hlIn.replaceChildren(...frag); this.syncHL();
 }
 syncHL() { const ta = this.$.ta, s = this.$.hlIn.style; s.width = ta.clientWidth + "px"; s.transform = `translate(${-ta.scrollLeft}px,${-ta.scrollTop}px)` }

 /* ----- event ----- */
 onInput() { this.updTitle(); this.updInfo(); this.updPos(); clearTimeout(this._fu); this._fu = setTimeout(() => this.findUpdate(), 150) }
 wire() {
  const $ = this.$, ta = $.ta;
  $.save.onclick = () => this.save(); $.saveas.onclick = () => this.saveAs(); $.reload.onclick = () => this.reload();
  $.find.onclick = () => $.panel.hidden || !$.rrow.hidden ? this.openFind(false) : this.closeFind();
  $.repl.onclick = () => $.panel.hidden || $.rrow.hidden ? this.openFind(true) : this.closeFind();
  $.wrap.onclick = () => this.toggleWrap(); $.fdown.onclick = () => this.setFont(-1); $.fup.onclick = () => this.setFont(1);
  $.fclose.onclick = () => this.closeFind(); $.prev.onclick = () => this.go(-1); $.next.onclick = () => this.go(1);
  $.r1.onclick = () => this.replaceOne(); $.rall.onclick = () => this.replaceAll();
  $.cs.onclick = () => { this.caseS = !this.caseS; $.cs.classList.toggle("on", this.caseS); this.findUpdate() };
  $.re.onclick = () => { this.useRe = !this.useRe; $.re.classList.toggle("on", this.useRe); this.findUpdate() };
  $.q.oninput = () => this.findUpdate();
  $.q.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); this.go(e.shiftKey ? -1 : this.matches[this.mi] && ta.selectionStart === this.matches[this.mi][0] ? 1 : 0) } else if (e.key === "Escape") { e.preventDefault(); this.closeFind() } };
  $.r.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); e.ctrlKey ? this.replaceAll() : this.replaceOne() } else if (e.key === "Escape") { e.preventDefault(); this.closeFind() } };
  ta.oninput = () => this.onInput();
  for (const ev of ["keyup", "click", "select"]) ta.addEventListener(ev, () => this.updPos());
  ta.onscroll = () => this.syncHL();
  new ResizeObserver(() => { this.syncHL(); if (this.matches.length) this.drawHL() }).observe(ta);
  ta.onkeydown = e => {
   if (e.key === "Tab" && !e.ctrlKey && !e.altKey && !this.readOnly) { e.preventDefault(); this.insert(ta.selectionStart, ta.selectionEnd, "\t") }
  };
 }
 /** Pintasan keyboard (dipanggil dari penangan global, juga saat fokus di textarea) */
 onKey(e) {
  const k = e.key.toLowerCase(), c = e.ctrlKey || e.metaKey;
  if (c && k === "s") { e.preventDefault(); e.shiftKey ? this.saveAs() : this.save() }
  else if (c && k === "f") { e.preventDefault(); this.openFind(false) }
  else if (c && k === "h") { e.preventDefault(); this.openFind(true) }
  else if (c && (k === "=" || k === "+")) { e.preventDefault(); this.setFont(1) }
  else if (c && k === "-") { e.preventDefault(); this.setFont(-1) }
  else if (c && k === "0") { e.preventDefault(); this.font = 14; store("nas_ed_font", 14); this.applyPrefs() }
  else if (e.altKey && k === "z") { e.preventDefault(); this.toggleWrap() }
  else if (k === "f3") { e.preventDefault(); this.$.panel.hidden ? this.openFind(false) : this.go(e.shiftKey ? -1 : 1) }
  else if (k === "escape" && !this.$.panel.hidden) { e.preventDefault(); this.closeFind() }
 }
}

App.define({id: "editor", title: "Editor Teks", short: "Editor", icon: "editor", color: "var(--dusk)",
 single: false, template: "tpl-editor", noscroll: true, win: {x: 200, y: 40, w: 780, h: 600},
 create: (win, {file}) => new Editor(win, file),
 find: (w, a) => !!a.file && w.inst.path === a.file.p,
 onKey: (e, w) => w.inst.onKey(e),
 keysInInputs: true,                               // pintasan tetap jalan walau fokus di kotak teks
 beforeClose: async w => !w.inst.dirty || await uiConfirm("\"" + w.inst.name + "\" belum disimpan.\n\nTutup dan buang perubahan?", {title: "Perubahan belum disimpan", ok: "Buang", danger: true}),
});
addEventListener("beforeunload", e => { if (WM.list("editor").some(w => w.inst.dirty)) { e.preventDefault(); e.returnValue = "" } });

/* =====================================================================
   16. KEYBOARD GLOBAL & MULAI
   ===================================================================== */
document.addEventListener("pointerdown", e => { if (!$("menu").contains(e.target)) hideMenu() });
addEventListener("blur", hideMenu);
document.addEventListener("keydown", e => {
 if (e.key === "Escape") hideMenu();
 if (modalOpen) return;
 const w = WM.active;
 if (!w || !w.visible || !w.def.onKey) return;
 const typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName);
 if (typing && !w.def.keysInInputs) return;
 if (!w.el.contains(e.target) && e.target !== document.body) return;
 w.def.onKey(e, w);
});

function start() {
 fillIcons();
 loadBootstrapIcons();
 Music.init();
 buildDesktop();
 for (const def of Object.values(App.defs)) if (def.single) WM.create(def);
 const hadSession = WM.restore();
 if (!hadSession && !WM.list("files").length) App.launch("files", {focus: false});     // kunjungan pertama
 const h = location.hash.slice(1), hd = App.get(h);       // mis. http://10.42.0.1/#history
 const hw = hd ? (hd.single ? WM.get(h) : WM.list(h)[0] || App.launch(h, {focus: false})) : null;
 layout();
 if (WM.mobile) WM.setTab((hw || WM.get("status")).id);
 else {
  if (hw) hw.show();
  else { const f = WM.list("files").sort((a, b) => b.lastFocus - a.lastFocus)[0]; (f && f.visible ? f : WM.top() || WM.get("status")).focus() }
 }
 for (const w of WM.list()) if (w.visible && w.def.onShow) w.def.onShow(w);
 let rt; addEventListener("resize", () => { hideMenu(); clearTimeout(rt); rt = setTimeout(() => { layout(); drawWall() }, 120) });
 applyTheme();
 api("/api/settings").then(x => { SET = x; setDemo(!!x.demo); renderDemo(); applyTheme(); if (WM.visible("theme")) renderThemeApp() }).catch(() => {});
 clock(); setInterval(clock, 10000);
 status(); setInterval(status, 3000);
 setInterval(() => { if (WM.visible("network")) loadNetwork(); if (WM.visible("control")) loadServices() }, 10000);
 setInterval(() => { if (WM.visible("control") && Ctl.tab === "wifi" && !DEMO && !document.hidden) Wifi.load() }, 5000);
 Ctl.setTab(Ctl.tab);
 setInterval(() => { if (WM.visible("history")) loadHistory() }, 60000);
 setInterval(() => { if (hRange === "1m" && WM.visible("history") && !document.hidden) loadHistory() }, 2000);   // 1 menit: perbarui tiap 2 detik
 setInterval(() => Logs.refresh(), 3000);
 Uploads.render();
}
start();
