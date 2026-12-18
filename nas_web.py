#!/usr/bin/env python3
"""
Web interface NasPI (satu file).
- Status: baterai UPS, suhu & kelembapan, jaringan, sistem, penyimpanan.
- File manager: tampilan ikon/daftar/detail, unduh (file atau ZIP), unggah,
  buat folder, ganti nama, hapus, potong/salin/tempel, cari, urutkan,
  pratinjau, menu konteks, properti.
- Thumbnail gambar/video (folder tersembunyi .thumbs), editor teks.
- Riwayat sensor (grafik + CSV), suhu SSD (SMART), info LTE/Ethernet & hotspot,
  restart layanan, shutdown/restart NAS, mode demo, setelan administrasi (hotspot,
  password login/admin, ambang peringatan), cover art lagu, unggah folder.

Data sensor dibaca dari /run/nas-status.json yang ditulis nas_monitor.py,
jadi web ini tidak menyentuh DHT11 / I2C sama sekali.

Jalankan (sebagai root, port 80):
    NAS_WEB_USER=admin NAS_WEB_PASS=rahasia python3 nas_web.py
"""

import csv
import glob
import gzip
import hashlib
import hmac
import io
import json
import logging
import base64
import secrets
import mimetypes
import os
import re
import select
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import termios
import threading
import time
import zipfile
from collections import deque
from contextlib import closing
from datetime import datetime
from urllib.parse import quote

import psutil
from flask import (Flask, Response, abort, has_request_context, jsonify, request,
                   send_file, stream_with_context)

# ============================================================
# Konfigurasi (bisa ditimpa lewat environment variable)
# ============================================================
SHARE_ROOT    = os.environ.get("NAS_SHARE", "/media/azkazavian/New Volume/shared")
STATUS_FILE   = os.environ.get("NAS_STATUS_FILE", "/run/nas-status.json")
WEB_USER      = os.environ.get("NAS_WEB_USER", "admin")
WEB_PASS      = os.environ.get("NAS_WEB_PASS", "")
PORT          = int(os.environ.get("NAS_WEB_PORT", "80"))
HOTSPOT_IFACE = os.environ.get("NAS_HOTSPOT_IFACE", "wlan0")
LTE_IFACE     = os.environ.get("NAS_LTE_IFACE", "usb0")
LTE_AT_PORT   = os.environ.get("NAS_LTE_AT_PORT", "/dev/ttyUSB2")
ETH_IFACE     = os.environ.get("NAS_ETH_IFACE", "eth0")
DATA_DIR      = os.environ.get("NAS_DATA_DIR", "/var/lib/nas-web")   # database riwayat
DRY_RUN       = os.environ.get("NAS_DRY_RUN") == "1"   # uji coba: shutdown/restart tidak dijalankan
POWER_REASON_FILE = "/run/nas-power-reason"   # dibaca nas_monitor.py agar OLED menulis "via WEB"
DEMO_FORCED   = os.environ.get("NAS_DEMO") == "1"  # mode demo permanen (tidak bisa dimatikan dari web)
MONITOR_UNIT  = os.environ.get("NAS_MONITOR_UNIT", "nas-monitor")  # log-nya ikut tampil di aplikasi Logging
# Password untuk MEMATIKAN mode demo. Sengaja berbeda dari password login, karena saat demo
# pengunjung mungkin ikut login ke web. GANTI sebelum presentasi (atau lewat NAS_DEMO_PASS).
DEMO_PASS     = os.environ.get("NAS_DEMO_PASS", "demo-polmed")
# Password admin = password demo di atas. Dipakai untuk mematikan mode demo DAN untuk setelan
# administrasi (hotspot, password, ambang peringatan). Bila diganti lewat web, hash-nya disimpan
# di DATA_DIR/admin.json dan menggantikan nilai di atas; hapus file itu untuk kembali ke bawaan.
HOTSPOT_CON   = os.environ.get("NAS_HOTSPOT_CON", "")   # nama profil NetworkManager hotspot (kosong = cari otomatis)

# Ambang peringatan lingkungan sekitar SSD
TEMP_WARN     = 40.0     # °C
HUM_LOW_WARN  = 30.0     # %
HUM_HIGH_WARN = 70.0     # %
BATT_WARN     = 20       # %
SSD_TEMP_WARN = 60.0     # °C, suhu internal SSD (SMART)
STATUS_STALE  = 15       # detik; lebih lama dari ini -> nas_monitor dianggap mati

CHUNK = 1024 * 1024      # 1 MB per potong saat upload/unduh ZIP
HISTORY_INTERVAL  = 60   # detik antar pencatatan riwayat
HISTORY_KEEP_DAYS = 35
FAST_INTERVAL     = 2    # detik; riwayat rinci (RAM) untuk rentang 1 menit, 10 menit & 1 jam
CPU_TEMP_WARN     = 75.0 # °C; Raspberry Pi mulai membatasi kecepatan di 80 °C
SEARCH_LIMIT      = 300
TEXT_MAX          = 2 * 1024 * 1024   # file teks lebih besar dari ini dibuka hanya-baca (terpotong)

# Thumbnail: disimpan di <share>/.thumbs/<path asli>.jpg (folder tersembunyi)
THUMB_DIR      = ".thumbs"
THUMB_SIZE     = 256      # px, sisi terpanjang
VIDEO_THUMB_AT = 0.0      # detik; posisi frame video yang diambil (0 = frame pertama)
THUMB_IMG_EXT  = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff")
THUMB_VID_EXT  = (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".3gp", ".ogv", ".ts")
AUDIO_EXT      = (".mp3", ".wav", ".flac", ".aac", ".ogg", ".oga", ".m4a", ".opus")

# Tempat sampah: <share>/.trash/<id>/<nama asli> + <id>.json (asal, waktu hapus)
TRASH_DIR      = ".trash"
TRASH_DAYS     = 60       # item dihapus permanen otomatis setelah sekian hari
CELL_SPREAD_WARN = 300     # mV; selisih tegangan antarsel baterai yang dianggap tidak seimbang

app = Flask(__name__)
psutil.cpu_percent(interval=None)   # inisialisasi agar pembacaan pertama tidak 0


# ============================================================
# Keamanan
# ============================================================
@app.before_request
def require_login():
    auth = request.authorization
    ok = (auth is not None
          and hmac.compare_digest((auth.username or "").encode(), WEB_USER.encode())
          and web_pass_ok(auth.password or ""))
    if not ok:
        return Response("Login diperlukan", 401,
                        {"WWW-Authenticate": 'Basic realm="NasPI"'})
    # Perintah yang mengubah data wajib membawa header khusus.
    # Browser tidak bisa menambah header ini dari situs lain (mencegah CSRF).
    if request.method in ("POST", "PUT", "DELETE") and \
            request.headers.get("X-NAS-Request") != "1":
        abort(403)


def share_root():
    return os.path.realpath(SHARE_ROOT)


def resolve(rel):
    """Ubah path relatif dari browser menjadi path absolut di dalam share.
    Menolak '..' dan apa pun yang keluar dari folder share."""
    parts = [p for p in (rel or "").replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        abort(400, "path tidak valid")
    if parts and parts[0] == TRASH_DIR:
        abort(403, "isi tempat sampah hanya bisa diakses lewat aplikasi Tempat Sampah")
    if any(p.startswith(".") for p in parts) and demo_on():
        abort(404, "item tersembunyi tidak tersedia selama mode demo")
    root = share_root()
    full = os.path.realpath(os.path.join(root, *parts))
    if full != root and not full.startswith(root + os.sep):
        abort(403)
    return full


def valid_name(name):
    return (bool(name) and len(name.encode()) <= 255 and name not in (".", "..")
            and not any(c in name for c in '/\\\0'))


def match_owner(path):
    """File baru dibuat sebagai root; samakan pemiliknya dengan folder share
    supaya tetap bisa diubah lewat Samba."""
    try:
        st = os.stat(share_root())
        os.chown(path, st.st_uid, st.st_gid)
    except OSError:
        pass


def unique_path(folder, name):
    base, ext = os.path.splitext(name)
    candidate, n = os.path.join(folder, name), 1
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{base} ({n}){ext}")
        n += 1
    return candidate


# ============================================================
# Log (aplikasi "Logging" di web)
# ============================================================
# Dua jenis log:
#   file   : unggah, unduh, hapus, pindah, salin, ganti nama, thumbnail, …
#            disimpan juga ke DATA_DIR/file-log.jsonl supaya tetap ada setelah restart
#   system : pesan / peringatan / error dari web ini + log layanan nas-monitor (journalctl)
LOG_KEEP = {"file": 3000, "system": 1500}
_logs = {k: deque(maxlen=n) for k, n in LOG_KEEP.items()}
_log_lock = threading.Lock()
_log_seq = 0
_log_alert = 0          # id peringatan/error sistem terakhir (untuk lencana di taskbar)
LOG_FILE = os.path.join(DATA_DIR, "file-log.jsonl")


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


def rel(full):
    r = os.path.relpath(full, share_root())
    return "" if r == "." else r


def log_event(kind, level, act, msg, path=None, t=None, src="web"):
    """Catat satu kejadian. level: info | warning | error."""
    global _log_seq, _log_alert
    ip = request.remote_addr if has_request_context() else None
    with _log_lock:
        _log_seq += 1
        e = {"id": _log_seq, "t": round(t or time.time(), 3), "level": level, "act": act, "msg": msg}
        if path is not None:
            e["path"] = path
        if ip:
            e["ip"] = ip
        if src != "web":
            e["src"] = src
        q = _logs[kind]
        last = q[-1] if q else None
        # pesan sistem yang sama berulang-ulang digabung: "… (×5)"
        if kind == "system" and last and last["msg"] == msg and last["level"] == level \
                and last.get("src") == e.get("src") and e["t"] - last["t"] < 600:
            q.pop()
            e["n"] = last.get("n", 1) + 1
            e["replaces"] = last["id"]
        q.append(e)
        if kind == "system" and level in ("warning", "error"):
            _log_alert = _log_seq
    if kind == "file":
        _log_persist(e)
    elif src == "web" and e.get("n", 1) == 1:
        print(f"[{level.upper()}] {msg}", file=sys.stderr if level != "info" else sys.stdout, flush=True)
    return e


def file_log(act, msg, path=None, level="info"):
    return log_event("file", level, act, msg, path)


def sys_log(level, msg, act="pesan"):
    return log_event("system", level, act, msg)


def _log_persist(e):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        rec = {k: v for k, v in e.items() if k != "id"}
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:      # rapikan: simpan yang terbaru saja
            with _log_lock:
                rows = [{k: v for k, v in x.items() if k != "id"} for x in _logs["file"]]
            tmp = LOG_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            os.replace(tmp, LOG_FILE)
    except OSError:
        pass


def log_load():
    """Muat log file dari sesi sebelumnya."""
    global _log_seq
    try:
        with open(LOG_FILE, encoding="utf-8") as f:
            lines = deque(f, maxlen=LOG_KEEP["file"])
    except OSError:
        return
    with _log_lock:
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            _log_seq += 1
            e["id"] = _log_seq
            _logs["file"].append(e)


class _FlaskLogHandler(logging.Handler):
    """Error Flask/Werkzeug (mis. traceback saat sebuah API gagal) ikut masuk log sistem."""
    def emit(self, record):
        try:
            msg = record.getMessage().strip()
            if "development server" in msg or "Press CTRL+C" in msg:
                return                                   # pesan bawaan Flask saat mulai, bukan masalah
            if record.exc_info and record.exc_info[1] is not None:
                msg += f" — {type(record.exc_info[1]).__name__}: {record.exc_info[1]}"
            log_event("system", "error" if record.levelno >= logging.ERROR else "warning", "web", msg)
        except Exception:
            pass


_JOURNAL_LEVEL = re.compile(r"\b(error|gagal|traceback|exception|fatal)\b|\b(warn\w*|peringatan|lemah|low)\b", re.I)


_DHT_STREAK = re.compile(r"^\[DHT\].*gagal beruntun: (\d+)", re.I)
DHT_STREAK_MIN = 3        # gagal baca DHT11 sesekali itu wajar (sensor dibaca ulang); catat bila beruntun sekian kali


def journal_noise(j, msg, pr):
    """Saring pesan rutin yang hanya memenuhi log:
    - catatan sudo/PAM tiap kali nas-monitor menjalankan `sudo smbstatus` (±3 detik sekali),
    - gagal baca DHT11 sekali-dua kali (langsung dicoba lagi oleh nas-monitor)."""
    if j.get("SYSLOG_IDENTIFIER") == "sudo" and pr >= 5:
        return True
    if "pam_unix(sudo:session)" in msg:
        return True
    m = _DHT_STREAK.search(msg)
    return bool(m) and int(m.group(1)) < DHT_STREAK_MIN


def journal_worker():
    """Ikuti log layanan nas-monitor lewat journalctl (stdout nas_monitor.py)."""
    if not shutil.which("journalctl"):
        return
    cmd = ["journalctl", "-u", MONITOR_UNIT, "-f", "-n", "150", "-o", "json", "--no-pager"]
    first = True
    while True:
        try:
            p = subprocess.Popen(cmd + ([] if first else ["--since", "-1min"]),
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            first = False
            for line in p.stdout:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                msg = j.get("MESSAGE")
                if isinstance(msg, list):                  # pesan biner
                    msg = bytes(msg).decode("utf-8", "replace")
                if not msg:
                    continue
                pr = int(j.get("PRIORITY", 6))
                if journal_noise(j, msg, pr):
                    continue
                level = "error" if pr <= 3 else "warning" if pr == 4 else "info"
                if level == "info":
                    m = _JOURNAL_LEVEL.search(msg)
                    if m:
                        level = "error" if m.group(1) else "warning"
                log_event("system", level, "monitor", msg.strip(),
                          t=int(j.get("__REALTIME_TIMESTAMP", time.time() * 1e6)) / 1e6, src=MONITOR_UNIT)
            p.wait()
        except Exception as e:
            sys_log("warning", f"Tidak bisa membaca log {MONITOR_UNIT}: {e}")
        time.sleep(30)


@app.get("/api/logs")
def api_logs():
    kind = "system" if request.args.get("kind") == "system" else "file"
    try:
        after = int(request.args.get("after") or 0)
    except ValueError:
        after = 0
    with _log_lock:
        rows = [e for e in _logs[kind] if e["id"] > after]
        last = _log_seq
    if not after:
        rows = rows[-800:]
    return jsonify({"entries": rows, "last": last})


@app.post("/api/logs/clear")
def api_logs_clear():
    if demo_on():
        return jsonify({"error": "Dinonaktifkan dalam mode demo"}), 403
    kind = "system" if (request.get_json(silent=True) or {}).get("kind") == "system" else "file"
    with _log_lock:
        _logs[kind].clear()
    if kind == "file":
        try:
            open(LOG_FILE, "w").close()
        except OSError:
            pass
    sys_log("info", f"Log {'sistem' if kind == 'system' else 'file'} dikosongkan oleh {request.remote_addr}")
    return jsonify({"ok": True})


# ============================================================
# Status
# ============================================================
def read_monitor():
    try:
        with open(STATUS_FILE) as f:
            data = json.load(f)
        data["fresh"] = time.time() - data.get("ts", 0) <= STATUS_STALE
        return data
    except (OSError, ValueError):
        return {"fresh": False}


def cpu_temp():
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def hotspot_clients():
    st = wifi_stations()
    if st is not None:
        return len(st)
    try:
        out = subprocess.run(["ip", "neigh", "show", "dev", HOTSPOT_IFACE],
                             capture_output=True, text=True, timeout=3).stdout
        return sum(1 for l in out.splitlines()
                   if any(s in l for s in ("REACHABLE", "STALE", "DELAY", "PROBE")))
    except Exception:
        return None


@app.get("/api/status")
def api_status():
    mon = read_monitor()
    batt = mon.get("battery") or {}
    root = share_root()
    disk = None
    if os.path.isdir(root):
        du = shutil.disk_usage(root)
        disk = {"total": du.total, "used": du.used, "free": du.free, "path": root}
        best = None
        for part in psutil.disk_partitions(all=False):
            mp = os.path.realpath(part.mountpoint)
            if (root == mp or root.startswith(mp.rstrip("/") + "/")) and (best is None or len(mp) > len(best.mountpoint)):
                best = part
        if best:
            disk.update(device=best.device, fstype=best.fstype, mount=best.mountpoint)
        disk["trash"] = sum(m.get("size") or 0 for m in trash_items())
    vm = psutil.virtual_memory()

    L = limits()
    warnings = []
    if not mon["fresh"]:
        warnings.append("nas_monitor tidak berjalan — data sensor & baterai tidak diperbarui")
    t, h = mon.get("temp"), mon.get("hum")
    if t is not None and t >= L["temp"]:
        warnings.append(f"Suhu tinggi: {t:.1f} °C (batas {L['temp']:g} °C)")
    if h is not None and h >= L["hum"][1]:
        warnings.append(f"Kelembapan tinggi: {h:.0f}% (batas {L['hum'][1]:g}%)")
    if h is not None and h <= L["hum"][0]:
        warnings.append(f"Kelembapan rendah: {h:.0f}% (batas {L['hum'][0]:g}%)")
    pct, ma = batt.get("pct"), batt.get("ma")
    if pct is not None and ma is not None and ma <= 0 and pct <= L["batt"]:
        warnings.append(f"Baterai lemah: {pct}% — segera isi daya")
    cells = [c for c in (batt.get("cells") or []) if c]
    if len(cells) > 1 and max(cells) - min(cells) > L["cell"]:
        warnings.append(f"Sel baterai tidak seimbang: selisih {max(cells) - min(cells)} mV "
                        f"(sel {cells.index(min(cells)) + 1} paling rendah, {min(cells) / 1000:.2f} V) — periksa/ganti sel itu")
    if disk is None:
        warnings.append("Folder share tidak ditemukan — SSD belum ter-mount?")
    ssd = read_smart() or {}
    # Suhu SSD tidak dipantau: SSD/adaptor USB ini melaporkan nilai tetap (selalu 40 °C) lewat SMART.
    if ssd.get("passed") is False:
        warnings.append("SMART melaporkan SSD bermasalah — segera cadangkan data")
    if _test_warn["until"] > time.time():          # peringatan simulasi dari tab Pengujian
        warnings.append(_test_warn["text"])

    return jsonify({
        "time": datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
        "monitor_ok": mon["fresh"],
        "battery": batt,
        "temp": t, "hum": h,
        "ip": mon.get("ip"),
        "nas_activity": mon.get("nas_activity"),
        "speed_bps": mon.get("speed_bps"),
        "hotspot_clients": hotspot_clients(),
        "cpu_percent": psutil.cpu_percent(interval=None),
        "cpu_temp": cpu_temp(),
        "ram": {"total": vm.total, "used": vm.total - vm.available},
        "uptime": int(time.time() - psutil.boot_time()),
        "disk": disk,
        "ssd": ssd,
        "limits": L,
        "warnings": warnings,
        "uplink": uplink(),
        "ifaces": {"hotspot": iface_ip(HOTSPOT_IFACE), "lte": iface_ip(LTE_IFACE),
                   "eth": iface_ip(ETH_IFACE), "tailscale": iface_ip("tailscale0")},
        "demo": demo_on(),
        "log": {"last": _log_seq, "alert": _log_alert},
    })


# ============================================================
# File manager
# ============================================================
@app.get("/api/files")
def api_files():
    folder = resolve(request.args.get("path"))
    if not os.path.isdir(folder):
        abort(404)
    show_hidden = request.args.get("hidden") == "1" and not demo_on()   # mode demo: item tersembunyi tidak pernah ditampilkan
    entries = []
    with os.scandir(folder) as it:
        for e in it:
            if e.name.startswith(".upload-"):
                continue                      # file sementara upload yang belum selesai
            if e.name.startswith(".") and not show_hidden:
                continue                      # file/folder tersembunyi, mis. .thumbs
            if e.name == TRASH_DIR and folder == share_root():
                continue                      # tempat sampah punya aplikasi sendiri
            try:
                st = e.stat()
                is_dir = e.is_dir()
            except OSError:
                continue
            entries.append({"name": e.name, "dir": is_dir,
                            "size": None if is_dir else st.st_size,
                            "mtime": int(st.st_mtime)})
    entries.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return jsonify({"entries": entries, "thumbs": thumb_caps()})


@app.get("/download")
def download():
    full = resolve(request.args.get("path"))
    if not os.path.isfile(full):
        abort(404)
    inline = request.args.get("inline") == "1"
    if not inline and request.headers.get("Range", "bytes=0-").startswith("bytes=0-"):
        file_log("download", f"Diunduh: {os.path.basename(full)} ({human(os.path.getsize(full))})", rel(full))
    resp = send_file(full, as_attachment=not inline, download_name=os.path.basename(full))
    resp.headers["X-Content-Type-Options"] = "nosniff"
    mime = mimetypes.guess_type(full)[0] or ""
    if inline and ("html" in mime or "xml" in mime or "svg" in mime or "javascript" in mime):
        # File yang bisa berisi skrip dibuka dalam "sandbox", supaya file HTML/SVG
        # yang diunggah orang lain tidak bisa bertindak dengan hak akses Anda.
        resp.headers["Content-Security-Policy"] = "sandbox"
    return resp


def sub_folder(folder, sub, create=False):
    """Subfolder relatif (mis. "Album/CD 1") di dalam folder, untuk unggah folder.
    Setiap bagian nama divalidasi; bila create=True folder dibuat (pemiliknya disamakan dengan share)."""
    parts = [p for p in (sub or "").replace("\\", "/").split("/") if p]
    if not all(valid_name(p) for p in parts):
        abort(400, "nama folder tidak valid")
    full = resolve("/".join([rel(folder), *parts]).strip("/"))
    if create and not os.path.isdir(full):
        if os.path.exists(full):
            abort(409, "Ada file dengan nama yang sama dengan folder: " + parts[-1])
        ensure_dir(full)
    return full


@app.put("/api/upload")
def api_upload():
    folder = resolve(request.args.get("path"))
    name = request.args.get("name", "")
    if not os.path.isdir(folder) or not valid_name(name):
        abort(400, "nama file tidak valid")
    if request.args.get("sub"):                   # unggah folder: file masuk ke subfolder yang sama strukturnya
        folder = sub_folder(folder, request.args.get("sub"), create=True)
    size = request.content_length
    if size is not None and size > shutil.disk_usage(folder).free:
        return jsonify({"error": "Ruang SSD tidak cukup"}), 507

    dest = unique_path(folder, name)
    tmp = os.path.join(folder, f".upload-{os.getpid()}-{time.time_ns()}.part")
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = request.stream.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        if size is not None and os.path.getsize(tmp) != size:
            raise IOError("upload terputus")
        os.replace(tmp, dest)
        match_owner(dest)
        file_log("upload", f"Diunggah: {os.path.basename(dest)} ({human(os.path.getsize(dest))})", rel(dest))
        thumb_async(dest)
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        file_log("upload", f"Gagal mengunggah {name}: {e}", rel(folder), level="error")
        return jsonify({"error": f"Gagal mengunggah: {e}"}), 500
    return jsonify({"saved_as": os.path.basename(dest)})


@app.post("/api/mkdir")
def api_mkdir():
    body = request.get_json(silent=True) or {}
    folder = resolve(body.get("path"))
    name = (body.get("name") or "").strip()
    if not os.path.isdir(folder) or not valid_name(name):
        return jsonify({"error": "Nama folder tidak valid"}), 400
    if body.get("parents"):                       # unggah folder: buat folder kosong bertingkat (sudah ada = tidak apa-apa)
        target = sub_folder(folder, body.get("sub"), create=True)
        target = os.path.join(target, name)
        if not os.path.isdir(target):
            if os.path.exists(target):
                return jsonify({"error": "Nama sudah dipakai oleh file"}), 409
            ensure_dir(target)
        return jsonify({"ok": True, "name": name})
    target = os.path.join(folder, name)
    if os.path.exists(target):
        if not body.get("unique"):
            return jsonify({"error": "Nama sudah dipakai"}), 409
        n = 2                                      # unggah folder bernama sama: "Foto (2)", "Foto (3)", …
        while os.path.exists(os.path.join(folder, f"{name} ({n})")):
            n += 1
        name = f"{name} ({n})"
        target = os.path.join(folder, name)
    os.mkdir(target)
    match_owner(target)
    file_log("mkdir", f"Folder dibuat: {name}", rel(target))
    return jsonify({"ok": True, "name": name})


def body_paths(body):
    paths = body.get("paths")
    if paths is None:
        paths = [body.get("path")]
    if not isinstance(paths, list) or not paths:
        abort(400, "daftar item kosong")
    return paths


@app.post("/api/delete")
def api_delete():
    """Hapus item. Bawaan: dipindah ke tempat sampah. {"permanent": true} = hapus langsung
    (tidak diizinkan saat mode demo)."""
    body = request.get_json(silent=True) or {}
    permanent = bool(body.get("permanent")) and not demo_on()
    errors, trashed = [], 0
    for p in body_paths(body):
        full = resolve(p)
        name = os.path.basename(full)
        if full == share_root():
            errors.append("Folder utama tidak boleh dihapus")
            continue
        if keep_locked(full):
            errors.append(f"{name}: berada di folder abadi (mode demo)")
            continue
        try:
            is_dir = os.path.isdir(full) and not os.path.islink(full)
            if not os.path.lexists(full):
                errors.append(f"{name}: tidak ditemukan")
                continue
            if permanent:
                _rm(full)
                file_log("delete", f"Dihapus permanen: {'folder ' if is_dir else ''}{name}", rel(full))
            else:
                trash_put(full)
                trashed += 1
                file_log("delete", f"Dipindah ke tempat sampah: {'folder ' if is_dir else ''}{name}", rel(full))
            thumbs_remove(full, is_dir)
        except OSError as e:
            errors.append(f"{name}: {e.strerror or e}")
            file_log("delete", f"Gagal menghapus {name}: {e.strerror or e}", rel(full), level="error")
    return jsonify({"ok": not errors, "errors": errors, "trashed": trashed})


@app.post("/api/rename")
def api_rename():
    body = request.get_json(silent=True) or {}
    full = resolve(body.get("path"))
    name = (body.get("name") or "").strip()
    if full == share_root() or not os.path.lexists(full):
        return jsonify({"error": "Item tidak bisa diganti nama"}), 400
    if keep_locked(full):
        return jsonify({"error": "Item ini berada di folder abadi dan tidak bisa diganti nama selama mode demo"}), 403
    if not valid_name(name):
        return jsonify({"error": "Nama tidak valid"}), 400
    target = os.path.join(os.path.dirname(full), name)
    if target == full:
        return jsonify({"ok": True})
    if os.path.lexists(target):
        return jsonify({"error": "Nama sudah dipakai"}), 409
    os.rename(full, target)
    thumbs_move(full, target)
    file_log("rename", f"Diganti nama: {os.path.basename(full)} → {name}", rel(target))
    return jsonify({"ok": True})


def tree_size(full):
    """(total byte, jumlah file, jumlah folder) di dalam sebuah folder."""
    size = files = dirs = 0
    for dp, dn, fn in os.walk(full):
        dirs += len(dn)
        for n in fn:
            try:
                size += os.lstat(os.path.join(dp, n)).st_size
                files += 1
            except OSError:
                pass
    return size, files, dirs


def copy_any(src, dst):
    """Salin file/folder. Metadata disalin bila bisa — di SSD berformat
    NTFS/exFAT sebagian metadata tidak didukung, jadi kegagalannya diabaikan."""
    if os.path.isdir(src) and not os.path.islink(src):
        os.mkdir(dst)
        with os.scandir(src) as it:
            for e in it:
                copy_any(e.path, os.path.join(dst, e.name))
    else:
        shutil.copyfile(src, dst, follow_symlinks=False)
    try:
        shutil.copystat(src, dst, follow_symlinks=False)
    except OSError:
        pass
    match_owner(dst)


@app.post("/api/paste")
def api_paste():
    body = request.get_json(silent=True) or {}
    mode = body.get("mode")
    if mode not in ("copy", "cut"):
        abort(400, "mode tidak valid")
    dest = resolve(body.get("dest"))
    if not os.path.isdir(dest):
        return jsonify({"error": "Folder tujuan tidak ditemukan"}), 404

    sources = [resolve(p) for p in body_paths(body)]
    if mode == "copy":
        need = sum(tree_size(s)[0] if os.path.isdir(s) else os.path.getsize(s)
                   for s in sources if os.path.exists(s))
        if need > shutil.disk_usage(dest).free:
            return jsonify({"error": "Ruang SSD tidak cukup untuk menyalin"}), 507

    done, errors = 0, []
    for src in sources:
        name = os.path.basename(src)
        if src == share_root() or not os.path.lexists(src):
            errors.append(f"{name or 'Share'}: tidak bisa diproses")
            continue
        if os.path.isdir(src) and (dest == src or dest.startswith(src + os.sep)):
            errors.append(f"{name}: folder tidak bisa ditempel ke dalam dirinya sendiri")
            continue
        if mode == "cut" and keep_locked(src):
            errors.append(f"{name}: berada di folder abadi, tidak bisa dipindah selama mode demo")
            continue
        try:
            if mode == "cut":
                if os.path.dirname(src) == dest:
                    done += 1          # dipindah ke folder yang sama = tidak ada perubahan
                    continue
                dst = unique_path(dest, name)
                shutil.move(src, dst)
                thumbs_move(src, dst)
                file_log("move", f"Dipindah: /{rel(src)} → /{rel(dst)}", rel(dst))
            else:
                dst = unique_path(dest, name)
                copy_any(src, dst)
                thumbs_copy(src, dst)
                file_log("copy", f"Disalin: /{rel(src)} → /{rel(dst)}", rel(dst))
            done += 1
        except OSError as e:
            errors.append(f"{name}: {e.strerror or e}")
            file_log(mode == "cut" and "move" or "copy", f"Gagal {'memindah' if mode == 'cut' else 'menyalin'} {name}: {e.strerror or e}",
                     rel(src), level="error")
    return jsonify({"done": done, "errors": errors})


@app.get("/api/props")
def api_props():
    import grp
    import pwd
    import stat as st_mod

    root = share_root()
    fulls = [resolve(p) for p in (request.args.getlist("path") or [""])]
    for f in fulls:
        if not os.path.lexists(f):
            abort(404)

    if len(fulls) > 1:
        size = files = dirs = 0
        for f in fulls:
            if os.path.isdir(f) and not os.path.islink(f):
                s, fi, d = tree_size(f)
                size, files, dirs = size + s, files + fi, dirs + d + 1
            else:
                size, files = size + os.lstat(f).st_size, files + 1
        rel = os.path.relpath(os.path.dirname(fulls[0]), root)
        return jsonify({"multi": True, "count": len(fulls), "size": size,
                        "files": files, "dirs": dirs,
                        "location": "/" + ("" if rel == "." else rel)})

    full = fulls[0]
    st = os.lstat(full)
    is_dir = os.path.isdir(full) and not os.path.islink(full)
    rel_parent = os.path.relpath(os.path.dirname(full), root) if full != root else ""
    try:
        owner = pwd.getpwuid(st.st_uid).pw_name
    except KeyError:
        owner = str(st.st_uid)
    try:
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        group = str(st.st_gid)
    info = {
        "multi": False,
        "name": os.path.basename(full) if full != root else "Share",
        "dir": is_dir,
        "location": "/" + ("" if rel_parent in (".", "") else rel_parent),
        "mtime": int(st.st_mtime), "atime": int(st.st_atime), "ctime": int(st.st_ctime),
        "mode": st_mod.filemode(st.st_mode), "owner": owner, "group": group,
    }
    if is_dir:
        s, fi, d = tree_size(full)
        info.update(size=s, files=fi, dirs=d)
    else:
        info.update(size=st.st_size)
    return jsonify(info)


# ============================================================
# Thumbnail gambar & video
# ============================================================
# Thumbnail file <share>/A/B/foto.jpg disimpan di <share>/.thumbs/A/B/foto.jpg.jpg,
# jadi folder .thumbs adalah "cermin" struktur folder share. Saat file dihapus,
# diganti nama, dipindah, atau disalin lewat web, thumbnail-nya ikut diproses.
# File yang berubah lewat Samba tetap aman: thumbnail dianggap basi bila lebih tua
# dari file aslinya, dan thumbnail yatim dibersihkan berkala (thumb_gc).
_thumb_sem = threading.Semaphore(2)   # paling banyak 2 thumbnail dibuat bersamaan (hemat CPU Pi)
_thumb_fail = {}                      # (path, mtime) yang gagal dibuat, supaya tidak dicoba terus
_caps = None


def thumb_caps():
    """Jenis thumbnail yang bisa dibuat: gambar butuh Pillow, video butuh ffmpeg."""
    global _caps
    if _caps is None:
        try:
            from PIL import Image  # noqa: F401
            img = True
        except Exception:
            img = False
        # audio: cover art bawaan file. MP3/FLAC/M4A dibaca langsung (tanpa pustaka tambahan),
        # format lain (OGG/Opus, dll.) lewat ffmpeg bila terpasang.
        _caps = {"img": img, "video": shutil.which("ffmpeg") is not None, "audio": True}
    return _caps


def ensure_dir(path):
    """Seperti os.makedirs, tapi setiap folder baru diberi pemilik yang sama dengan share."""
    if os.path.isdir(path):
        return
    ensure_dir(os.path.dirname(path))
    try:
        os.mkdir(path)
        match_owner(path)
    except FileExistsError:
        pass


def thumb_twin(full, is_dir):
    """Lokasi pasangan thumbnail untuk sebuah file (…/nama.jpg) atau folder (folder cermin).
    None untuk folder utama dan untuk apa pun yang ada di dalam .thumbs."""
    root = share_root()
    rel = os.path.relpath(full, root)
    if rel == "." or rel.split(os.sep)[0] == THUMB_DIR or rel.startswith(".."):
        return None
    base = os.path.join(root, THUMB_DIR, rel)
    return base if is_dir else base + ".jpg"


def thumbable(full):
    ext = os.path.splitext(full)[1].lower()
    caps = thumb_caps()
    return (ext in THUMB_IMG_EXT and caps["img"]) or (ext in THUMB_VID_EXT and caps["video"]) or ext in AUDIO_EXT


def _thumb_fresh(twin, mtime):
    try:
        return os.stat(twin).st_mtime >= mtime
    except OSError:
        return False


def make_thumb(full):
    """Buat (atau pakai ulang) thumbnail JPEG kecil. True jika thumbnail tersedia."""
    twin = thumb_twin(full, False)
    if not twin or not thumbable(full):
        return False
    try:
        mtime = os.stat(full).st_mtime
    except OSError:
        return False
    if _thumb_fresh(twin, mtime):
        return True
    if (full, mtime) in _thumb_fail:
        return False
    ext = os.path.splitext(full)[1].lower()
    with _thumb_sem:
        if _thumb_fresh(twin, mtime):          # sudah dibuat permintaan lain selagi menunggu
            return True
        ensure_dir(os.path.dirname(twin))
        tmp = f"{twin}.{os.getpid()}-{threading.get_ident()}.tmp.jpg"
        try:
            if ext in AUDIO_EXT:
                art = audio_art(full)
                if not art:
                    raise LookupError("tanpa cover art")
                save_art_thumb(art[0], tmp)
            elif ext in THUMB_IMG_EXT:
                from PIL import Image, ImageOps
                with Image.open(full) as src:
                    src.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))   # JPEG: decode ukuran kecil, jauh lebih cepat
                    im = ImageOps.exif_transpose(src)                     # ikuti rotasi dari kamera HP
                    im.thumbnail((THUMB_SIZE, THUMB_SIZE))
                    if im.mode in ("RGBA", "LA", "P"):
                        im = im.convert("RGBA")
                        bg = Image.new("RGB", im.size, (33, 21, 42))
                        bg.paste(im, mask=im.getchannel("A"))
                        im = bg
                    else:
                        im = im.convert("RGB")
                    im.save(tmp, "JPEG", quality=80)
            else:
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", str(VIDEO_THUMB_AT),
                                "-i", full, "-frames:v", "1", "-vf",
                                f"scale={THUMB_SIZE}:{THUMB_SIZE}:force_original_aspect_ratio=decrease",
                                "-q:v", "5", tmp], capture_output=True, timeout=90)
            if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, twin)
                match_owner(twin)
                if ext not in AUDIO_EXT:                # cover lagu dibuat sangat banyak sekaligus: tidak dicatat satu per satu
                    file_log("thumb", f"Thumbnail dibuat: {os.path.basename(full)}", rel(full))
                return True
        except LookupError:
            pass                                    # file audio tanpa cover art: bukan kesalahan
        except Exception as e:
            file_log("thumb", f"Gagal membuat thumbnail {os.path.basename(full)}: {e}", rel(full), level="warning")
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    if len(_thumb_fail) > 5000:
        _thumb_fail.clear()
    _thumb_fail[(full, mtime)] = True
    return False


def thumb_async(full):
    """Buat thumbnail di latar belakang (dipanggil setelah upload selesai)."""
    if thumbable(full):
        threading.Thread(target=make_thumb, args=(full,), daemon=True).start()


def _rm(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.lexists(path):
        os.remove(path)


def thumbs_remove(full, is_dir):
    twin = thumb_twin(full, is_dir)
    try:
        if twin:
            _rm(twin)
    except OSError:
        pass


def thumbs_move(src, dst):
    """Setelah src diganti nama / dipindah menjadi dst, pindahkan thumbnail-nya juga."""
    is_dir = os.path.isdir(dst) and not os.path.islink(dst)
    a, b = thumb_twin(src, is_dir), thumb_twin(dst, is_dir)
    try:
        if not a or not os.path.lexists(a):
            return
        if not b:
            _rm(a)
            return
        _rm(b)
        ensure_dir(os.path.dirname(b))
        shutil.move(a, b)
    except OSError:
        pass


def thumbs_copy(src, dst):
    is_dir = os.path.isdir(dst) and not os.path.islink(dst)
    a, b = thumb_twin(src, is_dir), thumb_twin(dst, is_dir)
    try:
        if a and b and os.path.lexists(a):
            _rm(b)
            ensure_dir(os.path.dirname(b))
            copy_any(a, b)
    except OSError:
        pass


def thumb_gc():
    """Hapus thumbnail yatim (file aslinya sudah tidak ada, mis. dihapus lewat Samba)."""
    root = share_root()
    tdir = os.path.join(root, THUMB_DIR)
    removed = 0
    if not os.path.isdir(tdir):
        return 0
    for dp, dn, fn in os.walk(tdir, topdown=False):
        rel = os.path.relpath(dp, tdir)
        src_dir = root if rel == "." else os.path.join(root, rel)
        for f in fn:
            p = os.path.join(dp, f)
            try:
                if f.endswith(".tmp.jpg"):
                    if time.time() - os.path.getmtime(p) > 3600:
                        os.remove(p)
                    continue
                if f.endswith(".jpg") and not os.path.isfile(os.path.join(src_dir, f[:-4])):
                    os.remove(p)
                    removed += 1
            except OSError:
                pass
        if dp != tdir:
            try:
                os.rmdir(dp)              # hanya berhasil bila folder sudah kosong
            except OSError:
                pass
    return removed


def maintenance_worker():
    time.sleep(60)
    while True:
        try:
            n = thumb_gc()
            if n:
                file_log("thumb", f"{n} thumbnail yatim dihapus (file aslinya sudah tidak ada)")
        except Exception as e:
            sys_log("warning", f"Pembersihan thumbnail gagal: {e}")
        try:
            trash_purge()
        except Exception as e:
            sys_log("warning", f"Pembersihan tempat sampah gagal: {e}")
        time.sleep(3 * 3600)


# ------------------------------------------------------------
# Cover art lagu (gambar yang tersimpan di dalam file audio)
#   MP3  : tag ID3v2, frame APIC (v2.3/v2.4) atau PIC (v2.2)
#   FLAC : blok metadata PICTURE
#   M4A  : atom moov/udta/meta/ilst/covr
#   lain : ffmpeg (aliran video "attached picture"), bila terpasang
# Hasil: (bytes gambar, mime) atau None. Gambar sampul depan (tipe 3) didahulukan.
# ------------------------------------------------------------
ART_MAX = 16 * 1024 * 1024
_art_cache = {}                       # (path, mtime) -> (bytes, mime) | None, untuk /api/cover


def _img_mime(b, fallback="image/jpeg"):
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[:3] == b"GIF":
        return "image/gif"
    return fallback


def _id3_art(f):
    f.seek(0)
    h = f.read(10)
    if len(h) < 10 or h[:3] != b"ID3":
        return None
    ver, flags = h[3], h[5]
    size = (h[6] & 127) << 21 | (h[7] & 127) << 14 | (h[8] & 127) << 7 | (h[9] & 127)
    tag = f.read(min(size, ART_MAX))
    if flags & 0x80 and ver < 4:                 # unsynchronisation seluruh tag (v2.2/2.3)
        tag = tag.replace(b"\xff\x00", b"\xff")
    i = 0
    if flags & 0x40 and ver >= 3:                # extended header
        n = int.from_bytes(tag[:4], "big")
        i = ((n & 0x7f000000) >> 3 | (n & 0x7f0000) >> 2 | (n & 0x7f00) >> 1 | (n & 0x7f)) if ver == 4 else n + 4
    best = None
    while i + (6 if ver == 2 else 10) <= len(tag):
        if ver == 2:
            fid, fsz, i = tag[i:i + 3], int.from_bytes(tag[i + 3:i + 6], "big"), i + 6
        else:
            fid, raw = tag[i:i + 4], tag[i + 4:i + 8]
            fsz = (raw[0] & 127) << 21 | (raw[1] & 127) << 14 | (raw[2] & 127) << 7 | (raw[3] & 127) if ver == 4 \
                else int.from_bytes(raw, "big")
            fflags, i = tag[i + 9], i + 10
        if not fid.strip(b"\x00") or fsz <= 0:
            break
        body, i = tag[i:i + fsz], i + fsz
        if fid not in (b"APIC", b"PIC"):
            continue
        if ver == 4 and fflags & 0x02:           # unsynchronisation per frame (v2.4)
            body = body.replace(b"\xff\x00", b"\xff")
        if ver == 4 and fflags & 0x01:           # data length indicator
            body = body[4:]
        enc = body[0] if body else 0
        if fid == b"PIC":
            mime, j = {b"PNG": "image/png"}.get(body[1:4].upper(), "image/jpeg"), 4
        else:
            j = body.find(b"\x00", 1)
            if j < 0:
                continue
            mime, j = body[1:j].decode("latin-1", "replace").lower() or "image/jpeg", j + 1
        ptype, j = body[j] if j < len(body) else 0, j + 1
        if enc in (1, 2):                        # deskripsi UTF-16: diakhiri dua byte nol pada posisi genap
            k = j
            while k + 1 < len(body) and body[k:k + 2] != b"\x00\x00":
                k += 2
            j = k + 2
        else:
            k = body.find(b"\x00", j)
            j = (k if k >= 0 else j) + 1
        data = body[j:]
        if data:
            item = (data, _img_mime(data, mime if "/" in mime else "image/" + mime))
            if ptype == 3:
                return item
            best = best or item
    return best


def _flac_art(f):
    f.seek(0)
    if f.read(4) != b"fLaC":
        return None
    best = None
    while True:
        h = f.read(4)
        if len(h) < 4:
            break
        last, btype, n = h[0] & 0x80, h[0] & 0x7f, int.from_bytes(h[1:4], "big")
        if btype == 6 and n <= ART_MAX:
            b = f.read(n)
            ptype = int.from_bytes(b[0:4], "big")
            ml = int.from_bytes(b[4:8], "big"); mime = b[8:8 + ml].decode("latin-1", "replace"); j = 8 + ml
            dl = int.from_bytes(b[j:j + 4], "big"); j += 4 + dl + 16
            n2 = int.from_bytes(b[j:j + 4], "big"); data = b[j + 4:j + 4 + n2]
            if data:
                item = (data, _img_mime(data, mime or "image/jpeg"))
                if ptype == 3:
                    return item
                best = best or item
        else:
            f.seek(n, 1)
        if last:
            break
    return best


def _mp4_art(f):
    f.seek(0, 2)
    end = f.tell()

    def atoms(start, stop):
        pos = start
        while pos + 8 <= stop:
            f.seek(pos)
            h = f.read(8)
            size, name, hdr = int.from_bytes(h[:4], "big"), h[4:8], 8
            if size == 1:
                size, hdr = int.from_bytes(f.read(8), "big"), 16
            elif size == 0:
                size = stop - pos
            if size < hdr:
                return
            yield name, pos + hdr, pos + size
            pos += size

    def find(path, start, stop):
        for name, a, b in atoms(start, stop):
            if name == path[0]:
                if name == b"meta":
                    a += 4                       # 'meta' adalah full box (versi + flag)
                return (a, b) if len(path) == 1 else find(path[1:], a, b)
        return None

    f.seek(4)
    if f.read(4) != b"ftyp":
        return None
    box = find([b"moov", b"udta", b"meta", b"ilst", b"covr"], 0, end)
    if not box:
        return None
    for name, a, b in atoms(*box):
        if name == b"data" and b - a > 8 and b - a <= ART_MAX + 8:
            f.seek(a)
            kind = int.from_bytes(f.read(4), "big") & 0xffffff
            f.read(4)
            data = f.read(b - a - 8)
            return data, {14: "image/png", 27: "image/bmp"}.get(kind, _img_mime(data))
    return None


def _ffmpeg_art(full):
    if not shutil.which("ffmpeg"):
        return None
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", full, "-an", "-map", "0:v:0", "-frames:v", "1",
                            "-c:v", "mjpeg", "-q:v", "3", "-f", "image2pipe", "-"], capture_output=True, timeout=30)
        return (r.stdout, "image/jpeg") if r.returncode == 0 and r.stdout else None
    except Exception:
        return None


def audio_art(full):
    try:
        mtime = os.stat(full).st_mtime
    except OSError:
        return None
    key = (full, mtime)
    if key in _art_cache:
        return _art_cache[key]
    art = None
    try:
        with open(full, "rb") as f:
            head = f.read(12)
            if head[:3] == b"ID3":
                art = _id3_art(f)
            elif head[:4] == b"fLaC":
                art = _flac_art(f)
            elif head[4:8] == b"ftyp":
                art = _mp4_art(f)
    except (OSError, ValueError, IndexError):
        art = None
    if not art and not full.lower().endswith((".mp3", ".flac", ".m4a")):
        art = _ffmpeg_art(full)
    if len(_art_cache) > 200:
        _art_cache.clear()
    _art_cache[key] = art
    return art


def save_art_thumb(data, out):
    """Simpan cover art sebagai thumbnail JPEG. Tanpa Pillow: JPEG disalin apa adanya."""
    if thumb_caps()["img"]:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            im.draft("RGB", (THUMB_SIZE * 2, THUMB_SIZE * 2))
            im = im.convert("RGB")
            im.thumbnail((THUMB_SIZE, THUMB_SIZE))
            im.save(out, "JPEG", quality=82)
    elif data[:3] == b"\xff\xd8\xff":
        with open(out, "wb") as f:
            f.write(data)
    else:
        raise LookupError("Pillow belum terpasang untuk mengubah cover art non-JPEG")


@app.get("/api/cover")
def api_cover():
    """Cover art ukuran asli dari file audio (untuk tampilan besar di aplikasi Musik)."""
    full = resolve(request.args.get("path"))
    if not os.path.isfile(full) or not full.lower().endswith(AUDIO_EXT):
        abort(404, "bukan file audio")
    art = audio_art(full)
    if not art:
        abort(404, "file ini tidak memiliki cover art")
    return Response(art[0], mimetype=art[1], headers={"Cache-Control": "private, max-age=2592000"})


@app.get("/api/thumb")
def api_thumb():
    full = resolve(request.args.get("path"))
    if not os.path.isfile(full) or not make_thumb(full):
        abort(404, "thumbnail tidak tersedia")
    # Browser menyertakan ?v=<mtime>, jadi aman disimpan lama di cache.
    return send_file(thumb_twin(full, False), mimetype="image/jpeg", max_age=30 * 86400)


# ============================================================
# Tempat sampah & folder abadi (mode demo)
# ============================================================
_trash_lock = threading.Lock()


def trash_root():
    return os.path.join(share_root(), TRASH_DIR)


def keep_locked(full):
    """True bila mode demo aktif dan `full` berada di dalam (atau berisi) folder abadi."""
    if not demo_on():
        return False
    root = share_root()
    for k in load_settings().get("demoKeep") or []:
        kf = os.path.realpath(os.path.join(root, k))
        if full == kf or full.startswith(kf + os.sep) or kf.startswith(full + os.sep):
            return True
    return False


def trash_put(full):
    """Pindahkan file/folder ke tempat sampah (tetap di SSD yang sama, jadi cepat)."""
    is_dir = os.path.isdir(full) and not os.path.islink(full)
    size = tree_size(full)[0] if is_dir else os.lstat(full).st_size
    tid = f"{int(time.time())}-{secrets.token_hex(3)}"
    box = os.path.join(trash_root(), tid)
    ensure_dir(box)
    shutil.move(full, os.path.join(box, os.path.basename(full)))
    meta = {"path": rel(full), "name": os.path.basename(full), "dir": is_dir,
            "size": size, "deleted": time.time()}
    with open(box + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    match_owner(box + ".json")


def trash_items():
    out, tr = [], trash_root()
    if not os.path.isdir(tr):
        return out
    for n in os.listdir(tr):
        if not n.endswith(".json"):
            continue
        tid = n[:-5]
        try:
            with open(os.path.join(tr, n), encoding="utf-8") as f:
                m = json.load(f)
        except (OSError, ValueError):
            continue
        if not os.path.lexists(os.path.join(tr, tid, m.get("name", ""))):
            continue
        m["id"] = tid
        m["left"] = max(0, TRASH_DAYS - (time.time() - m.get("deleted", 0)) / 86400)
        out.append(m)
    out.sort(key=lambda m: -m.get("deleted", 0))
    return out


def trash_drop(tid):
    tr = trash_root()
    if not re.fullmatch(r"\d+-[0-9a-f]{6}", tid or ""):
        raise OSError("id tidak valid")
    _rm(os.path.join(tr, tid))
    try:
        os.remove(os.path.join(tr, tid + ".json"))
    except FileNotFoundError:
        pass


def trash_purge():
    """Hapus permanen item yang sudah lebih dari TRASH_DAYS hari di tempat sampah,
    serta sisa folder tanpa catatan."""
    n = 0
    with _trash_lock:
        for m in trash_items():
            if m["left"] <= 0:
                try:
                    trash_drop(m["id"])
                    n += 1
                except OSError:
                    pass
        tr = trash_root()
        if os.path.isdir(tr):
            known = {f[:-5] for f in os.listdir(tr) if f.endswith(".json")}
            for d in os.listdir(tr):
                p = os.path.join(tr, d)
                if os.path.isdir(p) and d not in known and time.time() - os.path.getmtime(p) > 3600:
                    _rm(p)
    if n:
        file_log("trash", f"{n} item lama (> {TRASH_DAYS} hari) dihapus otomatis dari tempat sampah")
    return n


def trash_guard():
    if demo_on():
        abort(403, "Tempat sampah tidak tersedia dalam mode demo")


@app.get("/api/trash")
def api_trash():
    trash_guard()
    items = trash_items()
    return jsonify({"items": items, "days": TRASH_DAYS, "size": sum(m.get("size") or 0 for m in items)})


@app.post("/api/trash/restore")
def api_trash_restore():
    trash_guard()
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    errors, done = [], 0
    with _trash_lock:
        items = {m["id"]: m for m in trash_items()}
        for tid in ids:
            m = items.get(tid)
            if not m:
                errors.append(f"{tid}: tidak ditemukan")
                continue
            try:
                parts = [x for x in m["path"].split("/") if x not in ("", ".", "..")]
                folder = os.path.realpath(os.path.join(share_root(), *parts[:-1]))
                if folder != share_root() and not folder.startswith(share_root() + os.sep):
                    raise OSError("lokasi asal tidak valid")
                ensure_dir(folder)
                dst = unique_path(folder, m["name"])
                shutil.move(os.path.join(trash_root(), tid, m["name"]), dst)
                trash_drop(tid)
                done += 1
                file_log("restore", f"Dipulihkan dari tempat sampah: {m['name']}"
                         + (f" (sebagai {os.path.basename(dst)})" if os.path.basename(dst) != m["name"] else ""), rel(dst))
            except OSError as e:
                errors.append(f"{m['name']}: {e.strerror or e}")
    return jsonify({"done": done, "errors": errors})


@app.post("/api/trash/delete")
def api_trash_delete():
    trash_guard()
    body = request.get_json(silent=True) or {}
    errors, done = [], 0
    with _trash_lock:
        items = {m["id"]: m for m in trash_items()}
        ids = list(items) if body.get("all") else (body.get("ids") or [])
        for tid in ids:
            m = items.get(tid)
            if not m:
                continue
            try:
                trash_drop(tid)
                done += 1
            except OSError as e:
                errors.append(f"{m['name']}: {e.strerror or e}")
    if body.get("all"):
        file_log("trash", f"Tempat sampah dikosongkan ({done} item)")
    elif done:
        file_log("trash", f"{done} item dihapus permanen dari tempat sampah: "
                 + ", ".join(items[i]["name"] for i in ids[:5] if i in items))
    return jsonify({"done": done, "errors": errors})


# ============================================================
# Daftar musik (aplikasi Musik)
# ============================================================
_media_cache = {"ts": 0.0, "data": None}


@app.get("/api/media")
def api_media():
    """Semua file audio di share (dikelompokkan per folder di browser). Di-cache 30 detik."""
    if request.args.get("refresh") != "1" and time.time() - _media_cache["ts"] < 30 and _media_cache["data"]:
        return jsonify(_media_cache["data"])
    root, out, deadline, limited = share_root(), [], time.time() + 10, False
    for dp, dn, fn in os.walk(root):
        dn[:] = sorted(d for d in dn if not d.startswith("."))
        for name in sorted(fn):
            if name.startswith(".") or not name.lower().endswith(AUDIO_EXT):
                continue
            full = os.path.join(dp, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            out.append({"name": name, "p": os.path.relpath(full, root), "size": st.st_size, "mtime": int(st.st_mtime)})
        if len(out) >= 5000 or time.time() > deadline:
            limited = True
            break
    data = {"tracks": out, "limited": limited}
    _media_cache.update(ts=time.time(), data=data)
    return jsonify(data)


# ============================================================
# SSD: suhu & kesehatan lewat SMART (smartctl)
# ============================================================
_smart = {"ts": 0.0, "data": None}
_smart_lock = threading.Lock()
_smart_type = None            # opsi "-d" smartctl yang terbukti berhasil
SMART_TYPES = [None, "sat", "sntjmicron", "sntrealtek", "sntasmedia"]   # NVMe di enclosure USB


def share_device():
    """Disk (bukan partisi) tempat folder share berada, mis. /dev/sda."""
    root, best = share_root(), None
    for p in psutil.disk_partitions(all=False):
        mp = os.path.realpath(p.mountpoint)
        if (root == mp or root.startswith(mp.rstrip("/") + "/")) and \
                (best is None or len(mp) > len(best[0])):
            best = (mp, p.device)
    if not best:
        return None
    dev = os.path.realpath(best[1])
    sys_path = os.path.realpath(f"/sys/class/block/{os.path.basename(dev)}")
    if os.path.exists(os.path.join(sys_path, "partition")):
        return "/dev/" + os.path.basename(os.path.dirname(sys_path))
    return dev


def read_smart(force=False):
    global _smart_type
    with _smart_lock:
        if not force and time.time() - _smart["ts"] < 60:
            return _smart["data"]
        dev = share_device()
        info = {"ok": False, "device": dev}
        if not dev:
            info["error"] = "SSD tidak ditemukan"
        elif not shutil.which("smartctl"):
            info["error"] = "smartctl belum terpasang (sudo apt install smartmontools)"
        else:
            tried = [_smart_type] if _smart_type is not None else SMART_TYPES
            for t in tried:
                cmd = ["smartctl", "-j", "-a", dev] + (["-d", t] if t else [])
                try:
                    j = json.loads(subprocess.run(cmd, capture_output=True, text=True,
                                                  timeout=20).stdout or "{}")
                except Exception:
                    j = {}
                temp = (j.get("temperature") or {}).get("current")
                if temp is None:
                    continue
                _smart_type = t
                nv = j.get("nvme_smart_health_information_log") or {}
                info = {
                    "ok": True, "device": dev, "model": j.get("model_name"), "temp": temp,
                    "passed": (j.get("smart_status") or {}).get("passed"),
                    "hours": (j.get("power_on_time") or {}).get("hours"),
                    "wear": nv.get("percentage_used"),
                    "written_tb": round(nv["data_units_written"] * 512000 / 1e12, 2)
                    if "data_units_written" in nv else None,
                    "read_tb": round(nv["data_units_read"] * 512000 / 1e12, 2)
                    if "data_units_read" in nv else None,
                    "serial": j.get("serial_number"), "firmware": j.get("firmware_version"),
                    "capacity": (j.get("user_capacity") or {}).get("bytes")
                    or j.get("nvme_total_capacity"),
                    "cycles": j.get("power_cycle_count") or nv.get("power_cycles"),
                    "unsafe": nv.get("unsafe_shutdowns"),
                    "spare": nv.get("available_spare"),
                    "media_errors": nv.get("media_errors"),
                    "type": t or "auto",
                }
                break
            else:
                _smart_type = None
                info["error"] = "Enclosure SSD tidak meneruskan data SMART"
        _smart.update(ts=time.time(), data=info)
        return info


# ============================================================
# Riwayat sensor (SQLite, dicatat tiap HISTORY_INTERVAL detik)
# ============================================================
RANGES = {"1m": 60, "10m": 600, "1h": 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
_recent = deque(maxlen=3600 // FAST_INTERVAL + 20)     # (ts, temp, hum, ssd, cpu, batt, batt_ma)


def sample_now():
    mon = read_monitor()
    fresh = mon["fresh"]
    b = (mon.get("battery") or {}) if fresh else {}
    sm = read_smart() or {}
    return (int(time.time()), mon.get("temp") if fresh else None, mon.get("hum") if fresh else None,
            sm.get("temp"), cpu_temp(), b.get("pct"), b.get("ma"))


def fast_worker():
    while True:
        try:
            _recent.append(sample_now())
        except Exception as e:
            sys_log("error", f"Pencatatan riwayat rinci gagal: {e}")
        time.sleep(FAST_INTERVAL)


def recent_rows(since):
    return [r for r in list(_recent) if r[0] >= since]


def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    c = sqlite3.connect(os.path.join(DATA_DIR, "history.db"), timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS h (ts INTEGER PRIMARY KEY, temp REAL, hum REAL,"
              " ssd REAL, cpu REAL, batt REAL, batt_ma REAL)")
    return c


def history_worker():
    last_prune = 0.0
    while True:
        try:
            row = sample_now()
            with closing(db()) as c, c:
                c.execute("INSERT OR REPLACE INTO h VALUES (?,?,?,?,?,?,?)", row)
                if time.time() - last_prune > 3600:
                    c.execute("DELETE FROM h WHERE ts < ?",
                              (int(time.time()) - HISTORY_KEEP_DAYS * 86400,))
                    last_prune = time.time()
        except Exception as e:
            sys_log("error", f"Pencatatan riwayat gagal: {e}")
        time.sleep(HISTORY_INTERVAL)


@app.get("/api/history")
def api_history():
    span = RANGES.get(request.args.get("range"), RANGES["24h"])
    since = int(time.time()) - span
    rnd = lambda v: None if v is None else round(v, 1)
    fast = recent_rows(since) if span <= 3600 else []
    if len(fast) >= 2:                                    # rentang pendek: data rinci dari RAM
        bucket = FAST_INTERVAL if span <= 600 else 15
        groups = {}
        for r in fast:
            groups.setdefault(r[0] // bucket * bucket, []).append(r)
        rows = []
        for t in sorted(groups):
            g = groups[t]
            avg = [(lambda xs: sum(xs) / len(xs) if xs else None)([x[k] for x in g if x[k] is not None])
                   for k in range(1, 6)]
            rows.append([t] + [rnd(v) for v in avg])
        return jsonify({"since": since, "now": int(time.time()), "bucket": bucket, "rows": rows})
    bucket = max(HISTORY_INTERVAL, span // 288)          # ±288 titik per grafik
    with closing(db()) as c:
        rows = c.execute(
            "SELECT (ts/?)*? AS t, AVG(temp), AVG(hum), AVG(ssd), AVG(cpu), AVG(batt) "
            "FROM h WHERE ts >= ? GROUP BY t ORDER BY t", (bucket, bucket, since)).fetchall()
    return jsonify({"since": since, "now": int(time.time()), "bucket": bucket,
                    "rows": [[r[0]] + [rnd(v) for v in r[1:]] for r in rows]})


@app.get("/api/history.csv")
def api_history_csv():
    key = request.args.get("range") if request.args.get("range") in RANGES else "24h"
    since = int(time.time()) - RANGES[key]
    rows = recent_rows(since) if RANGES[key] <= 3600 else []
    if len(rows) < 2:
        with closing(db()) as c:
            rows = c.execute("SELECT * FROM h WHERE ts >= ? ORDER BY ts", (since,)).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["waktu", "suhu_udara_c", "kelembapan_pct", "suhu_ssd_c", "suhu_cpu_c",
                "baterai_pct", "arus_baterai_ma"])
    for r in rows:
        w.writerow([datetime.fromtimestamp(r[0]).strftime("%Y-%m-%d %H:%M:%S")] +
                   ["" if v is None else v for v in r[1:]])
    return Response(out.getvalue(), mimetype="text/csv", headers={
        "Content-Disposition": f'attachment; filename="riwayat-nas-{key}.csv"'})


# ============================================================
# Kontrol: daya & layanan
# ============================================================
SERVICES = [
    {"id": "samba",   "label": "Samba (berbagi file)",     "units": ["smbd", "nmbd"]},
    {"id": "monitor", "label": "Monitor OLED & sensor",    "units": ["nas-monitor"]},
    {"id": "lte",     "label": "Koneksi internet LTE",     "iface": LTE_IFACE},
]


def run(cmd, timeout=40):
    if DRY_RUN:
        sys_log("info", "Uji coba (NAS_DRY_RUN): perintah tidak dijalankan: " + " ".join(cmd))
        return True, ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except Exception as e:
        return False, str(e)


def iface_ip(name):
    for a in psutil.net_if_addrs().get(name, []):
        if a.family == socket.AF_INET:
            return a.address
    return None


@app.get("/api/services")
def api_services():
    out = []
    for s in SERVICES:
        item = {"id": s["id"], "label": s["label"]}
        if "units" in s:
            states = []
            for u in s["units"]:
                try:
                    states.append(subprocess.run(["systemctl", "is-active", u], capture_output=True,
                                                 text=True, timeout=5).stdout.strip() or "unknown")
                except Exception:
                    states.append("unknown")
            item["ok"] = all(x == "active" for x in states)
            item["state"] = "berjalan" if item["ok"] else ", ".join(
                f"{u}: {st}" for u, st in zip(s["units"], states))
        else:
            ip = iface_ip(s["iface"])
            item["ok"] = ip is not None
            item["state"] = f"terhubung ({ip})" if ip else f"terputus ({s['iface']})"
        out.append(item)
    return jsonify({"services": out})


@app.post("/api/service")
def api_service():
    if demo_on():
        return jsonify({"error": "Dinonaktifkan dalam mode demo"}), 403
    sid = (request.get_json(silent=True) or {}).get("id")
    s = next((x for x in SERVICES if x["id"] == sid), None)
    if not s:
        abort(400, "layanan tidak dikenal")
    if "units" in s:
        ok, msg = run(["systemctl", "restart", *s["units"]])
    else:
        run(["nmcli", "device", "disconnect", s["iface"]], timeout=20)
        time.sleep(2)
        ok, msg = run(["nmcli", "device", "connect", s["iface"]], timeout=60)
    if not ok:
        log_event("system", "error", "service", f"Gagal memulai ulang {s['label']}: {msg or 'gagal'}")
        return jsonify({"error": msg or "gagal"}), 500
    log_event("system", "info", "service", f"{s['label']} dimulai ulang lewat web")
    return jsonify({"ok": True})


@app.post("/api/power")
def api_power():
    if demo_on():
        return jsonify({"error": "Dinonaktifkan dalam mode demo"}), 403
    action = (request.get_json(silent=True) or {}).get("action")
    cmd = {"shutdown": ["systemctl", "poweroff"], "reboot": ["systemctl", "reboot"]}.get(action)
    if not cmd:
        abort(400, "aksi tidak dikenal")
    log_event("system", "warning", "power", f"NAS {'dimatikan' if action == 'shutdown' else 'dimulai ulang'} lewat web dari {request.remote_addr}")
    try:
        with open(POWER_REASON_FILE, "w") as f:
            f.write(f"WEB {int(time.time())}")
    except OSError:
        pass
    threading.Timer(1.5, run, args=(cmd,)).start()      # beri waktu respons sampai ke browser
    return jsonify({"ok": True})


# ============================================================
# Jaringan: modem LTE (perintah AT) & perangkat di hotspot
# ============================================================
_at_lock = threading.Lock()
_lte = {"ts": 0.0, "data": None}


def at_command(cmd, timeout=2.0):
    """Kirim satu perintah AT ke modem SIM7600 lewat port serial (tanpa pyserial)."""
    fd = os.open(LTE_AT_PORT, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        a = termios.tcgetattr(fd)
        a[0] = 0
        a[1] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[3] = 0
        a[4] = a[5] = termios.B115200
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)
        os.write(fd, (cmd + "\r").encode())
        buf, end = b"", time.time() + timeout
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                buf += os.read(fd, 4096)
            if b"\nOK" in buf or b"ERROR" in buf:
                break
        return buf.decode(errors="replace")
    finally:
        os.close(fd)


def lte_info():
    with _at_lock:
        if time.time() - _lte["ts"] < 20 and _lte["data"]:
            return _lte["data"]
        info = {"iface": LTE_IFACE, "ip": iface_ip(LTE_IFACE)}
        io_ = psutil.net_io_counters(pernic=True).get(LTE_IFACE)
        if io_:
            info.update(rx=io_.bytes_recv, tx=io_.bytes_sent)
        if not os.path.exists(LTE_AT_PORT):
            info["error"] = f"Port AT {LTE_AT_PORT} tidak ditemukan"
        else:
            try:
                m = re.search(r"\+CSQ:\s*(\d+),", at_command("AT+CSQ"))
                if m and int(m.group(1)) <= 31:
                    rssi = int(m.group(1))
                    info["dbm"] = -113 + 2 * rssi
                    info["bars"] = 4 if rssi >= 20 else 3 if rssi >= 15 else 2 if rssi >= 10 else 1 if rssi >= 2 else 0
                m = re.search(r'\+COPS:\s*\d+,\d+,"([^"]*)"(?:,(\d+))?', at_command("AT+COPS?"))
                if m:
                    info["operator"] = m.group(1)
                    act = {"0": "2G", "2": "3G", "3": "2G", "4": "3G", "5": "3G", "6": "3G", "7": "4G LTE"}
                    info["tech"] = act.get(m.group(2) or "", None)
                cpsi = at_command("AT+CPSI?")
                m = re.search(r"\+CPSI:\s*([^,\r\n]+),([^,\r\n]+)", cpsi)
                if m:
                    info["mode"], info["online"] = m.group(1).strip(), m.group(2).strip()
                m = re.search(r"(EUTRAN-BAND\d+|WCDMA[ -]?\w+|GSM ?\d+)", cpsi)
                if m:
                    info["band"] = m.group(1).replace("EUTRAN-", "")
            except Exception as e:
                info["error"] = f"Gagal membaca modem: {e}"
        _lte.update(ts=time.time(), data=info)
        return info


def wifi_stations():
    """Perangkat yang tersambung ke hotspot menurut driver Wi-Fi (iw)."""
    try:
        out = subprocess.run(["iw", "dev", HOTSPOT_IFACE, "station", "dump"],
                             capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return None
    st, cur = {}, None
    for line in out.splitlines():
        m = re.match(r"Station ([0-9a-f:]{17})", line.strip(), re.I)
        if m:
            cur = st.setdefault(m.group(1).lower(), {})
            continue
        if cur is None or ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        num = re.match(r"-?\d+", v)
        if num and k in ("signal", "connected time", "rx bytes", "tx bytes", "inactive time"):
            cur[k.replace(" ", "_")] = int(num.group(0))
    return st


def hotspot_clients_detail():
    leases = {}
    for path in glob.glob("/var/lib/NetworkManager/dnsmasq-*.leases"):
        try:
            for line in open(path):
                p = line.split()
                if len(p) >= 4:
                    leases[p[1].lower()] = {"ip": p[2], "name": None if p[3] == "*" else p[3]}
        except OSError:
            pass
    neigh = {}
    try:
        out = subprocess.run(["ip", "neigh", "show", "dev", HOTSPOT_IFACE],
                             capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            m = re.match(r"(\S+) lladdr ([0-9a-f:]{17}) (\w+)", line, re.I)
            if m and m.group(3) in ("REACHABLE", "STALE", "DELAY", "PROBE"):
                neigh[m.group(2).lower()] = m.group(1)
    except Exception:
        pass
    stations = wifi_stations()
    macs = set(stations) if stations is not None else set(neigh)
    clients = []
    for mac in sorted(macs):
        s = (stations or {}).get(mac, {})
        lease = leases.get(mac, {})
        clients.append({"mac": mac, "ip": neigh.get(mac) or lease.get("ip"), "name": lease.get("name"),
                        "signal": s.get("signal"), "connected": s.get("connected_time"),
                        "rx": s.get("rx_bytes"), "tx": s.get("tx_bytes")})
    return clients


def default_route():
    """(antarmuka, metrik, gateway) dari rute default yang dipakai kernel untuk ke internet.
    Bila kabel Ethernet dan modem LTE sama-sama punya rute default, metrik terkecil menang."""
    best = None
    try:
        with open("/proc/net/route") as f:
            next(f)
            for line in f:
                p = line.split()
                if len(p) >= 8 and p[1] == "00000000" and p[7] == "00000000" and int(p[3], 16) & 1:
                    metric = int(p[6])
                    gw = socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
                    if best is None or metric < best[1]:
                        best = (p[0], metric, gw)
    except (OSError, ValueError, StopIteration):
        pass
    return best


def iface_kind(name):
    if name == LTE_IFACE or name.startswith(("wwan", "ppp")):
        return "lte"
    if name == ETH_IFACE or name.startswith(("eth", "en")):
        return "ethernet"
    if name.startswith("wl"):
        return "wifi"
    return "other"


def uplink():
    r = default_route()
    if not r:
        return {"iface": None, "kind": None}
    return {"iface": r[0], "kind": iface_kind(r[0]), "gateway": r[2], "ip": iface_ip(r[0])}


def sys_net(iface, attr):
    try:
        with open(f"/sys/class/net/{iface}/{attr}") as f:
            return f.read().strip()
    except OSError:                    # mis. "carrier" tidak bisa dibaca saat antarmuka mati
        return None


def eth_info():
    info = {"iface": ETH_IFACE, "present": os.path.isdir(f"/sys/class/net/{ETH_IFACE}")}
    if info["present"]:
        speed = sys_net(ETH_IFACE, "speed")
        info.update(carrier=sys_net(ETH_IFACE, "carrier") == "1", mac=sys_net(ETH_IFACE, "address"),
                    speed=int(speed) if speed and speed.lstrip("-").isdigit() and int(speed) > 0 else None,
                    ip=iface_ip(ETH_IFACE))
        io_ = psutil.net_io_counters(pernic=True).get(ETH_IFACE)
        if io_:
            info.update(rx=io_.bytes_recv, tx=io_.bytes_sent)
    return info


@app.get("/api/network")
def api_network():
    return jsonify({"uplink": uplink(), "eth": eth_info(), "lte": lte_info(),
                    "hotspot": {"iface": HOTSPOT_IFACE, "ip": iface_ip(HOTSPOT_IFACE),
                                "clients": hotspot_clients_detail()}, "you": request.remote_addr})


# ============================================================
# Wi-Fi: klien hotspot (putuskan, blokir, beri nama)
#   Blokir = semua paket dari alamat MAC itu yang masuk lewat antarmuka hotspot dibuang
#   (nftables, atau iptables bila nft tidak ada). Perangkat masih bisa menempel ke Wi-Fi,
#   tetapi tidak mendapat IP (DHCP) dan tidak bisa mengakses NAS maupun internet.
#   Daftar disimpan di DATA_DIR/wifi.json dan dipasang ulang saat nas-web mulai.
# ============================================================
WIFI_FILE = os.path.join(DATA_DIR, "wifi.json")
_wifi_lock = threading.Lock()
MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def wifi_load():
    try:
        with open(WIFI_FILE) as f:
            j = json.load(f)
    except (OSError, ValueError):
        j = {}
    j.setdefault("names", {}); j.setdefault("blocked", {})
    return j


def wifi_save(j):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = WIFI_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(j, f)
    os.replace(tmp, WIFI_FILE)


def wifi_backend():
    return "nft" if shutil.which("nft") else "iptables" if shutil.which("iptables") else None


def wifi_apply_blocks(delay=0):
    """Susun ulang aturan blokir dari wifi.json. Hasil: (berhasil, pesan)."""
    if delay:
        time.sleep(delay)
    macs = sorted(wifi_load()["blocked"])
    be = wifi_backend()
    if not be:
        if macs:
            sys_log("error", "Blokir Wi-Fi tidak bisa dipasang: nft/iptables tidak ditemukan", "wifi")
        return False, "nftables/iptables tidak ditemukan"
    if be == "nft":
        rule = (f'  chain input {{ type filter hook input priority -5; policy accept; '
                f'iifname "{HOTSPOT_IFACE}" ether saddr {{ {", ".join(macs)} }} drop; }}\n'
                f'  chain forward {{ type filter hook forward priority -5; policy accept; '
                f'iifname "{HOTSPOT_IFACE}" ether saddr {{ {", ".join(macs)} }} drop; }}\n') if macs else ""
        script = ("add table inet naspi_wifi\ndelete table inet naspi_wifi\n"
                  + (f"table inet naspi_wifi {{\n{rule}}}\n" if macs else ""))
        if DRY_RUN:
            sys_log("info", "Uji coba (NAS_DRY_RUN): aturan nft tidak dipasang (" + str(len(macs)) + " MAC)")
            return True, ""
        try:
            r = subprocess.run(["nft", "-f", "-"], input=script, capture_output=True, text=True, timeout=10)
            ok, msg = r.returncode == 0, (r.stderr or "").strip()
        except Exception as e:
            ok, msg = False, str(e)
    else:
        ok, msg = run(["iptables", "-N", "NASPI_WIFI"])            # gagal bila sudah ada: tidak apa-apa
        ok, msg = run(["iptables", "-F", "NASPI_WIFI"])
        for chain in ("INPUT", "FORWARD"):
            if not run(["iptables", "-C", chain, "-i", HOTSPOT_IFACE, "-j", "NASPI_WIFI"])[0]:
                run(["iptables", "-I", chain, "1", "-i", HOTSPOT_IFACE, "-j", "NASPI_WIFI"])
        for m in macs:
            ok2, msg2 = run(["iptables", "-A", "NASPI_WIFI", "-m", "mac", "--mac-source", m, "-j", "DROP"])
            ok, msg = (ok and ok2), (msg2 or msg)
    if not ok:
        sys_log("error", f"Gagal memasang blokir Wi-Fi ({be}): {msg}", "wifi")
    return ok, msg


def wifi_kick(mac):
    return run(["iw", "dev", HOTSPOT_IFACE, "station", "del", mac], timeout=5)


@app.get("/api/wifi")
def api_wifi():
    if demo_on():
        return jsonify({"error": "Tidak tersedia selama mode demo"}), 403
    j = wifi_load()
    clients = hotspot_clients_detail()
    for c in clients:
        c["alias"] = j["names"].get(c["mac"])
        c["blocked"] = c["mac"] in j["blocked"]
    online = {c["mac"] for c in clients}
    blocked = [{"mac": m, "alias": j["names"].get(m), "since": v.get("since"), "name": v.get("name"),
                "online": m in online} for m, v in sorted(j["blocked"].items())]
    return jsonify({"iface": HOTSPOT_IFACE, "ip": iface_ip(HOTSPOT_IFACE), "hotspot": hotspot_info(),
                    "clients": clients, "blocked": blocked, "backend": wifi_backend(), "you": request.remote_addr})


@app.post("/api/wifi")
def api_wifi_do():
    if demo_on():
        return jsonify({"error": "Tidak tersedia selama mode demo"}), 403
    b = request.get_json(silent=True) or {}
    action, mac = b.get("action"), str(b.get("mac") or "").lower().strip()
    if not MAC_RE.match(mac):
        abort(400, "alamat MAC tidak valid")
    me = {c["mac"]: c for c in hotspot_clients_detail()}.get(mac, {})
    label = b.get("label") or me.get("name") or mac
    if action in ("block", "kick") and me.get("ip") and me.get("ip") == request.remote_addr:
        return jsonify({"error": "Ini perangkat yang sedang Anda pakai. Pakai perangkat lain untuk memutus/memblokirnya."}), 409
    with _wifi_lock:
        j = wifi_load()
        if action == "rename":
            name = str(b.get("name") or "").strip()[:40]
            if name:
                j["names"][mac] = name
            else:
                j["names"].pop(mac, None)
            wifi_save(j)
            return jsonify({"ok": True})
        if action == "kick":
            ok, msg = wifi_kick(mac)
            log_event("system", "info" if ok else "warning", "wifi", f"Perangkat Wi-Fi diputus: {label} ({mac})" + ("" if ok else f" — gagal: {msg}"))
            return jsonify({"ok": ok, "error": None if ok else (msg or "gagal memutus")}), 200 if ok else 500
        if action == "block":
            j["blocked"][mac] = {"since": int(time.time()), "name": me.get("name") or j["blocked"].get(mac, {}).get("name")}
        elif action == "unblock":
            j["blocked"].pop(mac, None)
        else:
            abort(400, "aksi tidak dikenal")
        wifi_save(j)
    ok, msg = wifi_apply_blocks()
    if action == "block":
        wifi_kick(mac)                                  # putuskan juga supaya koneksinya yang sedang berjalan langsung berhenti
    log_event("system", "info" if ok else "error", "wifi",
              f"Perangkat Wi-Fi {'diblokir' if action == 'block' else 'dibuka blokirnya'}: {label} ({mac})" + ("" if ok else f" — aturan gagal dipasang: {msg}"))
    return jsonify({"ok": ok, "error": None if ok else msg}), 200 if ok else 500


# ============================================================
# Pengujian: uji fungsi NAS dari tab Pengujian (tidak tersedia saat mode demo)
# Setiap uji -> {"ok": True/False/None (peringatan), "items": [[label, nilai], ...]}
# ============================================================
_test_warn = {"text": "", "until": 0.0}


def _t_monitor():
    m = read_monitor()
    b = m.get("battery") or {}
    age = time.time() - m.get("ts", 0) if m.get("ts") else None
    items = [["File status", STATUS_FILE], ["Diperbarui", f"{age:.0f} detik lalu" if age is not None else "tidak ada"],
             ["Suhu udara", f"{m['temp']:.1f} °C" if m.get("temp") is not None else "tidak terbaca"],
             ["Kelembapan", f"{m['hum']:.0f}%" if m.get("hum") is not None else "tidak terbaca"],
             ["Baterai", f"{b['pct']}% · {b.get('ma', 0):+.0f} mA" if b.get("pct") is not None else "tidak terbaca"]]
    if not m["fresh"]:
        return False, items + [["Hasil", "nas_monitor tidak berjalan atau tidak menulis file status"]]
    ok = None if m.get("temp") is None or b.get("pct") is None else True
    return ok, items


def _t_smart():
    d = read_smart(force=True) or {}
    if not d.get("ok"):
        return False, [["Perangkat", d.get("device") or "–"], ["Hasil", d.get("error") or "SMART tidak terbaca"]]
    return (d.get("passed") is not False), [["Perangkat", d.get("device")], ["Model", d.get("model") or "–"],
                                            ["Uji SMART", "LULUS" if d.get("passed") else "GAGAL" if d.get("passed") is False else "–"],
                                            ["Keausan", f"{d['wear']}%" if d.get("wear") is not None else "–"],
                                            ["Jam menyala", f"{d['hours']} jam" if d.get("hours") is not None else "–"]]


def _t_disk():
    """Tulis lalu baca 64 MB di folder share (file sementara tersembunyi, langsung dihapus)."""
    size, block = 64 * 1024 * 1024, os.urandom(1024 * 1024)
    path = os.path.join(share_root(), f".naspi-uji-{os.getpid()}.tmp")
    try:
        t0 = time.time()
        with open(path, "wb") as f:
            for _ in range(size // len(block)):
                f.write(block)
            f.flush(); os.fsync(f.fileno())
        tw = time.time() - t0
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)   # buang dari cache RAM supaya yang diukur benar-benar SSD
        except (AttributeError, OSError):
            pass
        t0 = time.time()
        while os.read(fd, 4 * 1024 * 1024):
            pass
        tr = time.time() - t0
        os.close(fd)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    du = shutil.disk_usage(share_root())
    return True, [["Ukuran uji", "64 MB"], ["Kecepatan tulis", f"{size / tw / 1e6:.1f} MB/s"],
                  ["Kecepatan baca", f"{size / tr / 1e6:.1f} MB/s"], ["Ruang bebas", f"{du.free / 1e9:.1f} GB"]]


def _ping(iface, host="1.1.1.1"):
    try:
        r = subprocess.run(["ping", "-c", "3", "-W", "2", "-I", iface, host], capture_output=True, text=True, timeout=12)
        loss = re.search(r"(\d+)% packet loss", r.stdout)
        avg = re.search(r"= [\d.]+/([\d.]+)/", r.stdout)
        return (loss and loss.group(1) != "100"), (f"{100 - int(loss.group(1))}% balasan" if loss else "gagal") + (f" · rata-rata {float(avg.group(1)):.0f} ms" if avg else "")
    except Exception as e:
        return False, str(e)


def _t_internet():
    items, ok_any = [], False
    up = uplink()
    kind = {"ethernet": "Ethernet", "lte": "Modem LTE", "wifi": "Wi-Fi"}.get(up.get("kind"), up.get("kind") or "tidak ada")
    items.append(["Jalur internet aktif", kind + (f" ({up['iface']})" if up.get("iface") else "")])
    for iface, label in ((ETH_IFACE, "Ethernet"), (LTE_IFACE, "LTE")):
        ip = iface_ip(iface)
        if not ip:
            items.append([f"{label} ({iface})", "tidak tersambung"])
            continue
        ok, txt = _ping(iface)
        ok_any = ok_any or ok
        items.append([f"Ping {label} ({iface})", txt])
    t0 = time.time()
    try:
        socket.getaddrinfo("www.google.com", 443, proto=socket.IPPROTO_TCP)
        items.append(["DNS", f"berhasil · {(time.time() - t0) * 1000:.0f} ms"])
        dns = True
    except OSError as e:
        items.append(["DNS", f"gagal: {e}"])
        dns = False
    return (ok_any and dns), items


def _t_tailscale():
    if not shutil.which("tailscale"):
        return False, [["Hasil", "tailscale belum terpasang"]]
    try:
        r = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=8)
        j = json.loads(r.stdout or "{}")
    except Exception as e:
        return False, [["Hasil", str(e)]]
    me = j.get("Self") or {}
    peers = list((j.get("Peer") or {}).values())
    on = [p for p in peers if p.get("Online")]
    st = j.get("BackendState")
    return st == "Running", [["Status", st or "–"], ["Nama perangkat", (me.get("DNSName") or "").rstrip(".") or "–"],
                             ["Alamat", ", ".join(me.get("TailscaleIPs") or []) or "–"],
                             ["Perangkat lain online", f"{len(on)} dari {len(peers)}" + (": " + ", ".join(p.get("HostName", "?") for p in on[:5]) if on else "")]]


def _t_services():
    units = ["nas-web", "nas-monitor", "smbd", "nmbd", "NetworkManager", "tailscaled"]
    items, ok = [], True
    for u in units:
        try:
            st = subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True, timeout=5).stdout.strip() or "?"
        except Exception:
            st = "?"
        items.append([u, st])
        if st != "active" and u != "nmbd":
            ok = False
    return ok, items


def _t_hotspot():
    h = hotspot_info()
    c = hotspot_clients_detail()
    if not h.get("con"):
        return False, [["Hasil", "profil hotspot tidak ditemukan"]]
    return bool(h.get("active")), [["Profil", h["con"]], ["SSID", h.get("ssid") or "–"], ["Status", "aktif" if h.get("active") else "tidak aktif"],
                                   ["IP hotspot", iface_ip(HOTSPOT_IFACE) or "–"], ["Perangkat tersambung", str(len(c))]]


SELFTESTS = {"monitor": _t_monitor, "smart": _t_smart, "disk": _t_disk, "internet": _t_internet,
             "tailscale": _t_tailscale, "services": _t_services, "hotspot": _t_hotspot}


@app.post("/api/selftest")
def api_selftest():
    if demo_on():
        return jsonify({"error": "Tidak tersedia selama mode demo"}), 403
    b = request.get_json(silent=True) or {}
    name = b.get("test")
    if name == "warning":                           # peringatan simulasi: muncul di Status & taskbar selama 60 detik
        secs = 60
        _test_warn.update(text="Peringatan uji coba dari tab Pengujian (bukan masalah sungguhan)", until=time.time() + secs)
        log_event("system", "info", "test", "Pengujian: peringatan simulasi dinyalakan selama 60 detik")
        return jsonify({"ok": True, "items": [["Hasil", f"Peringatan simulasi aktif {secs} detik"]], "ms": 0})
    if name == "warning_off":
        _test_warn["until"] = 0
        return jsonify({"ok": True, "items": [["Hasil", "Peringatan simulasi dihentikan"]], "ms": 0})
    fn = SELFTESTS.get(name)
    if not fn:
        abort(400, "uji tidak dikenal")
    t0 = time.time()
    try:
        ok, items = fn()
    except Exception as e:
        ok, items = False, [["Error", str(e)]]
    ms = round((time.time() - t0) * 1000)
    log_event("system", "info" if ok else "warning", "test",
              f"Pengujian {name}: " + ("lulus" if ok else "perlu dicek" if ok is None else "gagal") + f" ({ms} ms)")
    return jsonify({"ok": ok, "items": items, "ms": ms})



@app.get("/api/nettest")
def api_nettest():
    """Uji cepat koneksi internet: DNS + sambungan TCP ke server DNS publik."""
    out = {"dns_ms": None, "tcp_ms": None, "ok": False}
    t0 = time.time()
    try:
        socket.getaddrinfo("www.google.com", 443, proto=socket.IPPROTO_TCP)
        out["dns_ms"] = round((time.time() - t0) * 1000)
    except OSError as e:
        out["dns_error"] = str(e)
    for host in ("1.1.1.1", "8.8.8.8"):
        t0 = time.time()
        try:
            with socket.create_connection((host, 53), timeout=3):
                out.update(tcp_ms=round((time.time() - t0) * 1000), host=host, ok=True)
                break
        except OSError as e:
            out["tcp_error"] = str(e)
    out["uplink"] = uplink()
    return jsonify(out)


# ============================================================
# File: editor teks, pencarian, unduh ZIP
# ============================================================
def file_version(full):
    """Penanda versi file (waktu ubah + ukuran) untuk mendeteksi bentrok saat menyimpan."""
    st = os.stat(full)
    return f"{st.st_mtime_ns}-{st.st_size}"


@app.get("/api/text")
def api_text():
    full = resolve(request.args.get("path"))
    if not os.path.isfile(full):
        abort(404)
    with open(full, "rb") as f:
        data = f.read(TEXT_MAX + 1)
    truncated = len(data) > TEXT_MAX
    data = data[:TEXT_MAX]
    lossy = False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        if truncated and e.start >= len(data) - 3:     # terpotong di tengah karakter multi-byte
            text = data[:e.start].decode("utf-8", errors="replace")
        else:
            text = data.decode("utf-8", errors="replace")
            lossy = True                                # bukan UTF-8: menyimpan bisa merusak isi
    bom = text.startswith("\ufeff")
    return jsonify({"text": text[1:] if bom else text, "bom": bom, "truncated": truncated,
                    "lossy": lossy, "binary": b"\0" in data[:8192],
                    "size": os.path.getsize(full), "version": file_version(full)})


@app.put("/api/text")
def api_text_save():
    """Simpan file teks. ?new=1 = buat file baru (gagal bila nama sudah ada).
    Header X-NAS-Version = versi saat file dibuka; bila file sudah diubah orang lain
    sejak itu, penyimpanan ditolak (409) kecuali ?force=1."""
    full = resolve(request.args.get("path"))
    folder, name = os.path.dirname(full), os.path.basename(full)
    if full == share_root() or not valid_name(name) or not os.path.isdir(folder):
        return jsonify({"error": "Nama atau lokasi file tidak valid"}), 400
    exists = os.path.lexists(full)
    if exists and not os.path.isfile(full):
        return jsonify({"error": "Sudah ada folder dengan nama itu"}), 409
    if exists and keep_locked(full):
        return jsonify({"error": "File ini berada di folder abadi dan tidak bisa diubah selama mode demo"}), 403
    if request.args.get("new") == "1" and exists:
        return jsonify({"error": "Nama sudah dipakai", "exists": True}), 409
    base = request.headers.get("X-NAS-Version")
    if exists and base and request.args.get("force") != "1" and file_version(full) != base:
        return jsonify({"error": "File ini sudah diubah di tempat lain sejak dibuka.", "conflict": True}), 409
    if (request.content_length or 0) > TEXT_MAX * 2:
        return jsonify({"error": "Teks terlalu besar"}), 413
    tmp = os.path.join(folder, f".upload-{os.getpid()}-{time.time_ns()}.part")
    try:
        with open(tmp, "wb") as f:
            f.write(request.get_data())
            f.flush()
            os.fsync(f.fileno())
        if exists:
            try:
                shutil.copymode(full, tmp)
            except OSError:
                pass
        os.replace(tmp, full)
        match_owner(full)
        file_log("save", f"{'Disimpan' if exists else 'File teks dibuat'}: {name} ({human(os.path.getsize(full))})", rel(full))
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        file_log("save", f"Gagal menyimpan {name}: {e.strerror or e}", rel(full), level="error")
        return jsonify({"error": f"Gagal menyimpan: {e.strerror or e}"}), 500
    return jsonify({"ok": True, "version": file_version(full), "size": os.path.getsize(full)})


@app.get("/api/search")
def api_search():
    base = resolve(request.args.get("path"))
    q = (request.args.get("q") or "").strip().lower()
    show_hidden = request.args.get("hidden") == "1" and not demo_on()   # mode demo: item tersembunyi tidak pernah ditampilkan
    if not q or not os.path.isdir(base):
        return jsonify({"entries": [], "limited": False})
    root, out, deadline = share_root(), [], time.time() + 6
    for dp, dn, fn in os.walk(base):
        dn[:] = [d for d in dn if (show_hidden or not d.startswith("."))
                 and not (d == TRASH_DIR and dp == root)]
        for name, is_dir in [(d, True) for d in dn] + [(f, False) for f in fn]:
            if q not in name.lower() or name.startswith(".upload-") or \
                    (name.startswith(".") and not show_hidden):
                continue
            full = os.path.join(dp, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            out.append({"name": name, "dir": is_dir, "size": None if is_dir else st.st_size,
                        "mtime": int(st.st_mtime), "p": os.path.relpath(full, root)})
            if len(out) >= SEARCH_LIMIT:
                return jsonify({"entries": out, "limited": True})
        if time.time() > deadline:
            return jsonify({"entries": out, "limited": True})
    return jsonify({"entries": out, "limited": False})


class _ZipStream(io.RawIOBase):
    """Penampung tulis untuk zipfile; isinya diambil sedikit-sedikit untuk dikirim."""
    def __init__(self):
        self.buf = bytearray()

    def writable(self):
        return True

    def write(self, b):
        self.buf += b
        return len(b)

    def pop(self):
        data = bytes(self.buf)
        self.buf.clear()
        return data


@app.get("/download-zip")
def download_zip():
    fulls = [resolve(p) for p in request.args.getlist("path")]
    if not fulls or any(not os.path.lexists(f) for f in fulls):
        abort(404)
    root = share_root()
    if any(f == root for f in fulls):
        abort(400, "folder utama tidak bisa diunduh sekaligus")
    base = os.path.dirname(fulls[0])

    def walk():
        for f in fulls:
            if os.path.isdir(f) and not os.path.islink(f):
                for dp, dn, fn in os.walk(f):
                    yield dp, True
                    for n in fn:
                        yield os.path.join(dp, n), False
            else:
                yield f, False

    def generate():
        s = _ZipStream()
        with zipfile.ZipFile(s, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for full, is_dir in walk():
                arc = os.path.relpath(full, base)
                try:
                    if is_dir:
                        z.writestr(zipfile.ZipInfo.from_file(full, arc + "/"), b"")
                    else:
                        zi = zipfile.ZipInfo.from_file(full, arc)
                        with open(full, "rb") as src, z.open(zi, "w", force_zip64=True) as dst:
                            while chunk := src.read(CHUNK):
                                dst.write(chunk)
                                yield s.pop()
                except OSError:
                    continue
                yield s.pop()
        yield s.pop()

    name = (os.path.basename(fulls[0]) if len(fulls) == 1 else "unduhan-nas") + ".zip"
    file_log("download", f"Diunduh sebagai ZIP: {', '.join(os.path.basename(f) for f in fulls[:5])}"
             + (f" dan {len(fulls) - 5} lainnya" if len(fulls) > 5 else ""), rel(base))
    return Response(stream_with_context(generate()), mimetype="application/zip", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ============================================================
# Pengaturan tampilan (disimpan di NAS, berlaku untuk semua perangkat)
# ============================================================
SETTINGS_DEFAULT = {"theme": "fajar", "wallpaper": None, "wpFit": "cover", "wpPos": "center", "wpDim": 0.15,
                    "wpAnim": True, "demo": False, "demoKeep": []}
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif")


def load_settings():
    try:
        with open(os.path.join(DATA_DIR, "settings.json")) as f:
            return {**SETTINGS_DEFAULT, **json.load(f)}
    except (OSError, ValueError):
        return dict(SETTINGS_DEFAULT)


def demo_on():
    """Mode demo: tombol mematikan NAS & restart layanan disembunyikan dan ditolak server."""
    return DEMO_FORCED or bool(load_settings().get("demo"))


def settings_out(cur):
    return {**cur, "demo": DEMO_FORCED or bool(cur.get("demo")), "demoForced": DEMO_FORCED}


@app.get("/api/settings")
def api_settings():
    return jsonify(settings_out(load_settings()))


@app.post("/api/settings")
def api_settings_save():
    body = request.get_json(silent=True) or {}
    cur = load_settings()
    if isinstance(body.get("theme"), str) and re.fullmatch(r"[a-z0-9_-]{1,32}", body["theme"]):
        cur["theme"] = body["theme"]
    if "wallpaper" in body:
        wp = body["wallpaper"]
        if wp is None:
            cur["wallpaper"] = None
        elif isinstance(wp, str) and wp.lower().endswith(IMAGE_EXT) and os.path.isfile(resolve(wp)):
            cur["wallpaper"] = wp
        else:
            return jsonify({"error": "Wallpaper harus berupa file gambar di NAS"}), 400
    if body.get("wpFit") in ("cover", "contain", "center"):
        cur["wpFit"] = body["wpFit"]
    if body.get("wpPos") in ("center", "top", "bottom", "left", "right"):
        cur["wpPos"] = body["wpPos"]
    if isinstance(body.get("wpDim"), (int, float)):
        cur["wpDim"] = max(0.0, min(0.8, float(body["wpDim"])))
    if isinstance(body.get("wpAnim"), bool):
        cur["wpAnim"] = body["wpAnim"]
    if "demoKeep" in body:
        if demo_on():
            return jsonify({"error": "Folder abadi hanya bisa diubah saat mode demo mati"}), 403
        keep = []
        for k in body["demoKeep"] if isinstance(body["demoKeep"], list) else []:
            if isinstance(k, str) and os.path.isdir(resolve(k)) and resolve(k) != share_root():
                keep.append(rel(resolve(k)))
        cur["demoKeep"] = sorted(set(keep))
        log_event("system", "info", "settings", "Folder abadi: " + (", ".join("/" + k for k in cur["demoKeep"]) or "(kosong)"))
    if "demo" in body:
        if body["demo"]:
            if not cur.get("demo"):
                log_event("system", "info", "settings", f"Mode demo diaktifkan dari {request.remote_addr}")
            cur["demo"] = True
        else:
            if DEMO_FORCED:
                return jsonify({"error": "Mode demo dikunci lewat NAS_DEMO=1 di file layanan."}), 403
            # Mematikan mode demo butuh password admin (DEMO_PASS), BUKAN password login,
            # karena pengunjung yang ikut login tidak boleh bisa mematikannya.
            err = admin_check(body.get("password"), "mematikan mode demo")
            if err:
                return err
            if cur.get("demo"):
                log_event("system", "info", "settings", f"Mode demo dimatikan dari {request.remote_addr}")
            cur["demo"] = False
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = os.path.join(DATA_DIR, "settings.json.tmp")
    with open(tmp, "w") as f:
        json.dump(cur, f)
    os.replace(tmp, os.path.join(DATA_DIR, "settings.json"))
    return jsonify(settings_out(cur))


# ============================================================
# Administrasi: hotspot, password, ambang peringatan
# Semua perubahan wajib membawa password admin (= password untuk mematikan mode demo).
# ============================================================
ADMIN_FILE = os.path.join(DATA_DIR, "admin.json")
WEB_STARTED = time.time()           # kapan proses nas-web ini mulai (untuk tombol "Mulai ulang antarmuka web")
_admin_lock = threading.Lock()
_pw_cache = {}                      # hasil verifikasi hash (Basic Auth dicek di setiap permintaan)
_admin_fail = {}                    # ip -> [jumlah gagal, waktu gagal pertama]
LIMIT_DEFAULT = {"temp": TEMP_WARN, "hum": [HUM_LOW_WARN, HUM_HIGH_WARN],
                 "cpu_temp": CPU_TEMP_WARN, "batt": BATT_WARN, "cell": CELL_SPREAD_WARN}
# kunci: (label, satuan, min, maks) untuk validasi
LIMIT_RANGE = {"temp": (20, 60), "hum_lo": (0, 60), "hum_hi": (40, 100),
               "cpu_temp": (50, 85), "batt": (5, 50), "cell": (50, 1000)}


def load_admin():
    try:
        with open(ADMIN_FILE) as f:
            j = json.load(f)
            return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


def save_admin(a):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = ADMIN_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # berisi hash password: hanya root
    with os.fdopen(fd, "w") as f:
        json.dump(a, f)
    os.replace(tmp, ADMIN_FILE)


def hash_pw(pw):
    salt = secrets.token_hex(16)
    return {"salt": salt, "hash": hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()}


def pw_match(pw, rec, fallback):
    """Cocokkan password dengan hash tersimpan (rec) atau, bila belum pernah diganti, nilai bawaan."""
    if not (isinstance(rec, dict) and rec.get("salt") and rec.get("hash")):
        return bool(fallback) and hmac.compare_digest(pw.encode(), fallback.encode())
    key = (rec["hash"], hashlib.sha256(pw.encode()).hexdigest())
    if key not in _pw_cache:
        if len(_pw_cache) > 64:
            _pw_cache.clear()
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(rec["salt"]), 200_000).hex()
        _pw_cache[key] = hmac.compare_digest(calc, rec["hash"])
    return _pw_cache[key]


def web_pass_ok(pw):
    return pw_match(pw, load_admin().get("web"), WEB_PASS)


def admin_check(pw, what):
    """None bila password admin benar; bila salah: respons 403 (dan jeda setelah 5 kali salah)."""
    ip = request.remote_addr or "?"
    n, t0 = _admin_fail.get(ip, (0, 0))
    if n >= 5 and time.time() - t0 < 120:
        return jsonify({"error": "Terlalu banyak percobaan salah. Coba lagi 2 menit lagi."}), 429
    if pw_match(str(pw or ""), load_admin().get("admin"), DEMO_PASS):
        _admin_fail.pop(ip, None)
        return None
    _admin_fail[ip] = (1, time.time()) if n == 0 or time.time() - t0 >= 120 else (n + 1, t0)
    log_event("system", "warning", "admin", f"Password admin salah saat {what} dari {ip}")
    return jsonify({"error": "Password admin salah"}), 403


def limits():
    """Ambang peringatan yang berlaku: bawaan di atas, ditimpa nilai dari setelan administrasi."""
    L = json.loads(json.dumps(LIMIT_DEFAULT))
    for k, v in (load_admin().get("limits") or {}).items():
        if k == "hum" and isinstance(v, list) and len(v) == 2:
            L["hum"] = v
        elif k in L and isinstance(v, (int, float)):
            L[k] = v
    return L


def nm_read(args, timeout=10):
    """Baca dari nmcli (tetap dijalankan walau NAS_DRY_RUN)."""
    try:
        r = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def nm_fields(line):
    return [x.replace("\\:", ":").replace("\\\\", "\\") for x in re.split(r"(?<!\\):", line)]


def hotspot_con():
    """Nama profil NetworkManager untuk hotspot: dari NAS_HOTSPOT_CON, atau profil Wi-Fi mode AP
    (yang aktif di HOTSPOT_IFACE didahulukan)."""
    if HOTSPOT_CON:
        return HOTSPOT_CON
    out = nm_read(["-t", "-f", "NAME,TYPE,DEVICE", "connection", "show"]) or ""
    found = []
    for line in out.splitlines():
        f = nm_fields(line)
        if len(f) >= 3 and f[1] == "802-11-wireless":
            mode = (nm_read(["-t", "-g", "802-11-wireless.mode", "connection", "show", f[0]]) or "").strip()
            if mode == "ap":
                found.append((f[2] != HOTSPOT_IFACE, f[0]))
    return sorted(found)[0][1] if found else None


def hotspot_info():
    con = hotspot_con()
    if not con:
        return {"con": None}
    g = (nm_read(["-t", "-g", "802-11-wireless.ssid,802-11-wireless.band,802-11-wireless-security.key-mgmt",
                  "connection", "show", con]) or "").splitlines()
    g += [""] * (3 - len(g))
    # status aktif ditanyakan terpisah: profil yang sedang mati tidak punya bagian GENERAL
    active = (nm_read(["-t", "-g", "GENERAL.STATE", "connection", "show", con]) or "").strip() == "activated"
    return {"con": con, "ssid": g[0], "band": {"a": "5 GHz", "bg": "2,4 GHz"}.get(g[1], "otomatis"),
            "secured": g[2] not in ("", "none"), "active": active, "iface": HOTSPOT_IFACE}


def apply_hotspot(con, ssid, psk, old):
    """Dijalankan di thread terpisah setelah respons terkirim: perangkat di hotspot (mungkin termasuk
    browser pengguna) akan terputus. Bila profil baru gagal dinyalakan, setelan lama dipulihkan."""
    time.sleep(1.5)
    opts = ["802-11-wireless.ssid", ssid]
    if psk:
        opts += ["802-11-wireless-security.key-mgmt", "wpa-psk", "802-11-wireless-security.psk", psk]
    ok, msg = run(["nmcli", "connection", "modify", con, *opts])
    if ok:
        ok, msg = run(["nmcli", "connection", "up", con], timeout=60)
    if ok:
        log_event("system", "info", "admin", f"Hotspot diperbarui: SSID \"{ssid}\"" + (", password diganti" if psk else ""))
        return
    log_event("system", "error", "admin", f"Gagal menerapkan hotspot baru ({msg or 'gagal'}); setelan lama dipulihkan")
    back = ["802-11-wireless.ssid", old["ssid"]]
    if old.get("psk"):
        back += ["802-11-wireless-security.psk", old["psk"]]
    run(["nmcli", "connection", "modify", con, *back])
    run(["nmcli", "connection", "up", con], timeout=60)


@app.get("/api/admin")
def api_admin():
    if demo_on():
        return jsonify({"error": "Setelan administrasi tidak tersedia selama mode demo"}), 403
    a = load_admin()
    return jsonify({"hotspot": hotspot_info(), "limits": limits(), "limitDefault": LIMIT_DEFAULT, "webStarted": int(WEB_STARTED),
                    "webUser": WEB_USER, "webPassChanged": bool(a.get("web")), "adminPassChanged": bool(a.get("admin"))})


@app.post("/api/admin")
def api_admin_save():
    if demo_on():
        return jsonify({"error": "Setelan administrasi tidak tersedia selama mode demo"}), 403
    body = request.get_json(silent=True) or {}
    action = body.get("action")
    what = {"hotspot": "mengubah hotspot", "webpass": "mengganti password login", "adminpass": "mengganti password admin",
            "limits": "mengubah ambang peringatan", "check": "membuka setelan administrasi",
            "restartweb": "memulai ulang antarmuka web"}.get(action)
    if not what:
        abort(400, "aksi tidak dikenal")
    err = admin_check(body.get("password"), what)
    if err:
        return err
    if action == "check":
        return jsonify({"ok": True})

    if action == "restartweb":
        # sama dengan "sudo systemctl restart nas-web". Dijalankan sesudah respons terkirim; --no-block supaya
        # perintahnya tidak ikut tertahan saat systemd menghentikan proses ini.
        log_event("system", "info", "admin", f"Antarmuka web dimulai ulang dari {request.remote_addr}")
        def later():
            time.sleep(1)
            run(["systemctl", "restart", "--no-block", "nas-web"])
        threading.Thread(target=later, daemon=True).start()
        return jsonify({"ok": True, "started": int(WEB_STARTED)})

    if action == "hotspot":
        con = hotspot_con()
        if not con:
            return jsonify({"error": "Profil hotspot NetworkManager tidak ditemukan (atur NAS_HOTSPOT_CON)"}), 404
        ssid = str(body.get("ssid") or "").strip()
        psk = str(body.get("psk") or "")
        if not 1 <= len(ssid.encode()) <= 32:
            return jsonify({"error": "SSID harus 1–32 byte"}), 400
        if psk and not (8 <= len(psk) <= 63 and all(32 <= ord(c) < 127 for c in psk)):
            return jsonify({"error": "Password hotspot harus 8–63 karakter ASCII (huruf, angka, simbol)"}), 400
        cur = hotspot_info()
        if ssid == cur.get("ssid") and not psk:
            return jsonify({"ok": True, "changed": False})
        old = {"ssid": cur.get("ssid") or ssid,
               "psk": (nm_read(["-s", "-t", "-g", "802-11-wireless-security.psk", "connection", "show", con]) or "").strip()}
        threading.Thread(target=apply_hotspot, args=(con, ssid, psk, old), daemon=True).start()
        return jsonify({"ok": True, "changed": True, "ssid": ssid})

    if action in ("webpass", "adminpass"):
        new = str(body.get("new") or "")
        if len(new) < 6 or len(new) > 128:
            return jsonify({"error": "Password baru minimal 6 karakter"}), 400
        with _admin_lock:
            a = load_admin()
            a["web" if action == "webpass" else "admin"] = hash_pw(new)
            save_admin(a)
        _pw_cache.clear()
        log_event("system", "info", "admin", ("Password login web" if action == "webpass" else "Password admin") + f" diganti dari {request.remote_addr}")
        return jsonify({"ok": True})

    # action == "limits"
    src = body.get("limits") or {}
    if src == "default":
        with _admin_lock:
            a = load_admin(); a.pop("limits", None); save_admin(a)
        log_event("system", "info", "admin", "Ambang peringatan dikembalikan ke bawaan")
        return jsonify({"ok": True, "limits": limits()})
    try:
        hum = src.get("hum") or []
        v = {"temp": float(src["temp"]), "hum_lo": float(hum[0]), "hum_hi": float(hum[1]),
             "cpu_temp": float(src["cpu_temp"]), "batt": int(src["batt"]), "cell": int(src["cell"])}
    except (KeyError, IndexError, TypeError, ValueError):
        return jsonify({"error": "Nilai ambang tidak lengkap atau bukan angka"}), 400
    for k, (lo, hi) in LIMIT_RANGE.items():
        if not lo <= v[k] <= hi:
            return jsonify({"error": f"Nilai {k} harus di antara {lo} dan {hi}"}), 400
    if v["hum_lo"] >= v["hum_hi"]:
        return jsonify({"error": "Batas bawah kelembapan harus lebih kecil dari batas atas"}), 400
    new = {"temp": v["temp"], "hum": [v["hum_lo"], v["hum_hi"]], "cpu_temp": v["cpu_temp"],
           "batt": v["batt"], "cell": v["cell"]}
    with _admin_lock:
        a = load_admin(); a["limits"] = new; save_admin(a)
    log_event("system", "info", "admin", "Ambang peringatan diubah: " + ", ".join(f"{k}={new[k]}" for k in new))
    return jsonify({"ok": True, "limits": limits()})


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(500)
def json_error(e):
    return jsonify({"error": getattr(e, "description", str(e))}), e.code


# ============================================================
# Halaman (HTML + CSS + JS dalam satu string)
# ============================================================
PAGE = r"""<!DOCTYPE html>
<html lang="id"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#2a2340">
<title>NasPI</title>
<link rel="icon" type="image/png" sizes="32x32" href="/fav-icon-32.png"><link rel="icon" type="image/svg+xml" sizes="any" href="/fav-icon.svg"><link rel="apple-touch-icon" href="/fav-icon.png">
<style>@font-face{font-family:'Main';font-display:swap;src:url(/font/main.ttf)}:root{--ink:#1d1729;--white:#fff7fb;--p:#bfb3cf;--amber:#F7B2C1;--coral:#F49AC2;--rose:#E86A92;--peach:#FBD3C4;--gold:#F6D49A;--dusk:#9DB8F2;--mauve:#C3A6F0;--mint:#A8E6CF;--on:var(--amber);--window-bg:#2a2340;--window-bg-2:#211b33;--taskbar-bg:rgba(24,13,30,.88);--tb:52px;--wa:var(--amber);--r:8px;--r-sm:5px;--h:32px;--line:rgba(var(--tint),.08);--line2:rgba(var(--tint),.15);--hover:rgba(var(--tint),.07);--press:rgba(var(--tint),.12);--sel:color-mix(in srgb,var(--wa) 20%,transparent);--sel-line:color-mix(in srgb,var(--wa) 60%,transparent);--panel:var(--window-bg-2);--field:var(--window-bg);--pop:color-mix(in srgb,var(--window-bg-2) 96%,transparent);--pop-line:color-mix(in srgb,var(--amber) 28%,transparent);--shadow:0 14px 36px rgba(10,4,14,.5);--ease:cubic-bezier(.2,.8,.2,1);--tint:255,255,255;--label:.72rem}*{box-sizing:border-box}[hidden]{display:none!important}html,body{height:100%;margin:0;overflow:hidden;color:var(--white);background:linear-gradient(var(--window-bg-2),var(--coral));font:15px/1.45 'Main','Ubuntu',verdana,sans-serif}p{margin:0}a{color:inherit}body{user-select:none;-webkit-user-select:none}img,svg,canvas{-webkit-user-drag:none;user-drag:none}input,textarea,[contenteditable],.etext,.lmsg,.lmeta,.kv>span:nth-child(even),.ptable td,.tbl td,.mbody .pre,code,#warn li,.pvempty small,.selectable{user-select:text;-webkit-user-select:text}code{font:.85em ui-monospace,Menlo,Consolas,monospace;background:var(--press);padding:1px 4px;border-radius:3px}.muted{color:var(--p)}.off{opacity:.35;pointer-events:none}#wall,#wallfade{position:fixed;inset:0;z-index:0;pointer-events:none}#wallimg{position:fixed;inset:0;width:100%;height:100%;z-index:0;pointer-events:none;object-fit:cover;object-position:center}#wallimg.fit-contain{object-fit:contain}#wallimg.fit-center{object-fit:none}#walldim{position:fixed;inset:0;z-index:0;pointer-events:none}html.theme-fade,html.theme-fade *,html.theme-fade *::before,html.theme-fade *::after{transition:background-color .6s ease,color .6s ease,border-color .6s ease,fill .6s ease,stroke .6s ease,box-shadow .6s ease,outline-color .6s ease!important}.card h2,.sec h3,.sect,.plist h4,#appmenu h4,.ctx .mh,.shead{font-size:var(--label);letter-spacing:.08em;text-transform:uppercase;font-weight:600;color:var(--p);margin:0}#taskbar{position:fixed;bottom:0;left:0;right:0;height:var(--tb);background:var(--taskbar-bg);display:flex;z-index:9000;backdrop-filter:blur(10px);border-top:1px solid color-mix(in srgb,var(--amber) 25%,transparent)}#launcher{width:var(--tb);height:var(--tb);flex:none;display:grid;place-items:center;cursor:pointer;background:linear-gradient(160deg,var(--amber),var(--rose));transition:filter .15s}#launcher:hover{filter:brightness(1.12)}#appbtn{width:var(--tb);height:var(--tb);flex:none;display:grid;place-items:center;cursor:pointer;font-size:20px;color:var(--white);background:rgba(var(--tint),.05);border-right:1px solid var(--line);transition:background .15s}#appbtn:hover,#appbtn.on{background:var(--press)}#tasks{flex:1;display:flex;gap:4px;align-items:stretch;padding:0 8px;overflow:hidden}.task{position:relative;display:inline-flex;align-items:center;gap:8px;padding:0 14px;color:var(--white);cursor:pointer;white-space:nowrap;font-size:.9rem;background:rgba(var(--tint),.04);transition:background .15s}.task:hover{background:var(--hover)}.task::after{content:"";position:absolute;left:50%;bottom:0;width:18px;height:3px;transform:translateX(-50%);background:var(--wa);transition:width .2s var(--ease)}.task.on{background:var(--press)}.task.on::after{width:100%}.task.min{opacity:.6}.task.min::after{width:6px}.task .badge{background:var(--rose);color:var(--ink);border-radius:9px;padding:0 6px;font-size:.75rem;font-weight:600}#tray{min-width:130px;padding:0 14px;display:flex;flex-direction:column;align-items:flex-end;justify-content:center;line-height:1.25;border-left:1px solid var(--line)}#tray_clock{font-size:.95rem}#tray_info{font-size:.75rem;color:var(--peach)}#tray_info .ico{width:auto;margin:0 2px 0 6px}#deskbtn{width:30px;flex:none;border:0;border-left:1px solid var(--line);background:transparent;color:var(--p);cursor:pointer;display:grid;place-items:center;font-size:14px;padding:0;transition:background .15s,color .15s}#deskbtn:hover{background:var(--hover);color:var(--white)}#deskbtn:active{background:var(--press)}#desktop{position:fixed;top:0;left:0;right:0;bottom:var(--tb);padding:14px;z-index:1;pointer-events:none;display:grid;grid-auto-flow:column;grid-template-rows:repeat(auto-fill,100px);grid-auto-columns:auto;gap:4px 6px;align-content:start;justify-content:start;overflow:hidden}#desktop.side-right{direction:rtl}#desktop>*{direction:ltr;pointer-events:auto}#desktop .dbreak{grid-row:1/-1;width:0;pointer-events:none}#desktop.flow-row{grid-auto-flow:row;grid-template-rows:none;grid-template-columns:repeat(auto-fill,88px);grid-auto-rows:100px;align-content:start}#desktop.flow-row .dbreak{grid-row:auto;grid-column:1/-1;width:auto;height:0}.shortcut{width:88px;height:100px;display:flex;flex-direction:column;align-items:center;justify-content:flex-start;gap:4px;cursor:pointer;padding:6px 2px;border-radius:var(--r);transition:background .15s}.shortcut:hover{background:rgba(var(--tint),.1)}.shortcut .sic{width:64px;height:64px;flex:none;display:grid;place-items:center;font-size:44px;transition:scale .15s var(--ease);filter:drop-shadow(0 3px 4px rgba(0,0,0,.4))}.shortcut:hover .sic{scale:1.06}.shortcut:active .sic{scale:.96}.shortcut>span{font-size:.82rem;line-height:1.2;text-align:center;text-shadow:0 1px 3px rgba(0,0,0,.7);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}.window{position:fixed;display:flex;flex-direction:column;border:1px solid color-mix(in srgb,var(--wa) 55%,transparent);border-radius:0;overflow:hidden;backdrop-filter:blur(10px);box-shadow:0 14px 36px rgba(15,5,20,.45);z-index:10;transition:box-shadow .2s,border-color .2s}.window.active{border-color:var(--wa);box-shadow:0 0 0 1px var(--wa),0 18px 44px rgba(15,5,20,.55)}.window:not(.active) .window-header{filter:saturate(.55) brightness(.85)}.window.hidden{display:none}.window.geo{transition:left .24s var(--ease),top .24s var(--ease),width .24s var(--ease),height .24s var(--ease),box-shadow .2s,scale .2s var(--ease),rotate .2s var(--ease)}.snap-preview{position:fixed;pointer-events:none;opacity:0;border:2px solid var(--wa);background:color-mix(in srgb,var(--wa) 18%,transparent);backdrop-filter:blur(6px);transition:opacity .15s,left .2s var(--ease),top .2s var(--ease),width .2s var(--ease),height .2s var(--ease)}.snap-preview.on{opacity:1}@media (prefers-reduced-motion:reduce){.snap-preview{transition:opacity .1s}}.window.lifted{--lift:0;transition:border-color .2s;scale:calc(1 + .014 * var(--lift));rotate:var(--tilt,0deg);will-change:transform,left,top;box-shadow:0 0 0 1px var(--wa),0 calc(18px + 14px * var(--lift)) calc(44px + 22px * var(--lift)) rgba(10,4,14,calc(.55 + .15 * var(--lift)))}.window-header{height:32px;flex:none;background:var(--wa);color:var(--ink);display:flex;align-items:center;gap:10px;padding:0 0 0 12px;cursor:grab;user-select:none;touch-action:none;font-weight:600;transition:filter .2s}.window.lifted .window-header{cursor:grabbing}body.mobile .window.full .window-header{cursor:default}.wicon{font-size:16px;line-height:1}.wtitle{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:.9rem}.window-buttons{display:flex;height:100%}.wbtn{width:40px;height:100%;display:grid;place-items:center;cursor:pointer;color:var(--ink);transition:background .12s}.wbtn:hover{background:rgba(28,18,34,.15)}.wbtn.close:hover{background:var(--rose);color:var(--white)}.wbtn.split{display:none}.window-body{flex:1;min-height:0;overflow:auto;background:color-mix(in srgb,var(--window-bg) 93%,transparent);scrollbar-width:thin;scrollbar-color:var(--wa) transparent}.window-body.noscroll{overflow:hidden}.window[data-edge="n"],.window[data-edge="s"],.window[data-edge="n"] *,.window[data-edge="s"] *{cursor:ns-resize!important}.window[data-edge="e"],.window[data-edge="w"],.window[data-edge="e"] *,.window[data-edge="w"] *{cursor:ew-resize!important}.window[data-edge="ne"],.window[data-edge="sw"],.window[data-edge="ne"] *,.window[data-edge="sw"] *{cursor:nesw-resize!important}.window[data-edge="nw"],.window[data-edge="se"],.window[data-edge="nw"] *,.window[data-edge="se"] *{cursor:nwse-resize!important}body.dragging,body.dragging *{user-select:none!important}.btn{background:var(--wa);color:var(--ink);border:1px solid transparent;border-radius:var(--r-sm);height:var(--h);padding:0 11px;font:inherit;font-size:.9rem;cursor:pointer;white-space:nowrap;display:inline-flex;align-items:center;gap:6px;transition:filter .12s,background .12s,border-color .12s,color .12s,transform .08s}.btn:hover:not(:disabled){filter:brightness(1.1)}.btn:active:not(:disabled){transform:translateY(1px)}.btn.soft{background:rgba(var(--tint),.06);color:var(--white);border-color:var(--line2)}.btn.soft:hover:not(:disabled){background:var(--press);filter:none}.btn.danger{background:var(--rose);color:var(--ink)}.btn:disabled{opacity:.35;cursor:default}.btn .ico{width:auto}.btn.soft.on,.btn.soft.on:hover:not(:disabled){background:color-mix(in srgb,var(--on) 22%,transparent);color:var(--white);border-color:var(--on);box-shadow:inset 0 -2px 0 var(--on)}.seg{display:inline-flex;gap:2px}.inp,.inp2,.search,.sortsel{height:var(--h);border:1px solid var(--line2);border-radius:var(--r-sm);background:var(--field);color:var(--white);font:inherit;font-size:.88rem;padding:0 10px;outline:none;transition:border-color .12s,box-shadow .12s}.inp:focus,.inp2:focus,.search:focus,.sortsel:focus{border-color:var(--wa);box-shadow:0 0 0 3px color-mix(in srgb,var(--wa) 20%,transparent)}.inp{width:100%;height:34px;margin-top:10px;background:var(--window-bg-2)}.inp2{flex:1;min-width:140px}.search{width:170px;flex:0 1 170px;min-width:90px;font-size:.85rem}.sortsel{padding:0 6px;font-size:.85rem}button.more{background:transparent;border:0;color:var(--p);font-size:18px;line-height:1;padding:2px 8px;border-radius:var(--r-sm);cursor:pointer;transition:background .12s,color .12s}button.more:hover{background:var(--press);color:var(--white)}.card,.sec,.chartbox,.dial{background:var(--panel);border-radius:var(--r);border:1px solid var(--line)}.card{border-top:3px solid var(--c);padding:12px 14px}.card h2{margin:0 0 4px;color:var(--c)}.sec{padding:12px 14px;margin-bottom:10px}.sec h3{margin:0 0 8px;color:var(--wa)}.big{font-size:1.55rem;font-weight:600;line-height:1.25}.sub{color:var(--p);font-size:.85rem}.sub.ok{color:var(--mint)}.bar{height:8px;background:var(--line);border-radius:4px;overflow:hidden;margin-top:8px}.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--amber),var(--rose))}.empty{padding:40px;text-align:center;color:var(--p)}.note{font-size:.8rem;color:var(--p);margin-top:8px;line-height:1.5}.kv{display:grid;grid-template-columns:auto 1fr;gap:4px 16px;font-size:.88rem}.kv>span:nth-child(odd){color:var(--p)}.kv>span:nth-child(even){min-width:0;word-break:break-word}.tag{font-size:.7rem;background:var(--press);color:var(--white);border-radius:8px;padding:1px 7px;margin-left:6px;letter-spacing:0;text-transform:none;font-weight:500;vertical-align:1px}.tag.on,td .tag{background:var(--wa);color:var(--ink)}.sec h3 .tag{font-size:.66rem}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}.dot.ok{background:var(--mint)}.dot.bad{background:var(--rose)}.st-ok{color:var(--mint)}.st-warn{color:var(--amber)}.st-bad{color:var(--rose)}.powerrow{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}.item,.ptrk,.arow,.trow{border-radius:var(--r-sm);transition:background .12s,box-shadow .12s}.item:hover,.ptrk:hover,.arow:hover,.trow:hover{background:var(--hover)}.item.sel,.ptrk.cur,.arow.on,.trow.sel{background:var(--sel);box-shadow:inset 0 0 0 1px var(--sel-line)}.lrow:hover,.urow:hover{background:rgba(var(--tint),.035)}.fbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 10px;background:var(--panel);border-bottom:1px solid var(--line)}.info{font-size:.8rem;color:var(--p);padding:5px 12px;display:flex;gap:16px;flex-wrap:wrap;align-items:center;min-height:28px;border-bottom:1px solid var(--line)}.info b{color:var(--white);font-weight:600}details.more{margin-top:10px;border-top:1px solid var(--line);padding-top:6px}details.more>summary{list-style:none;cursor:pointer;font-size:.78rem;color:var(--p);display:flex;align-items:center;gap:6px;padding:4px 0;user-select:none;border-radius:var(--r-sm)}details.more>summary::-webkit-details-marker{display:none}details.more>summary::before{content:"";width:6px;height:6px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;rotate:-45deg;transition:rotate .2s var(--ease);margin:0 3px 0 2px}details.more[open]>summary::before{rotate:45deg}details.more>summary:hover{color:var(--white)}details.more[open]>:not(summary){animation:fadein .22s var(--ease)}details.more .kv{margin-top:6px;font-size:.82rem}@keyframes fadein{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}.app-status{padding:14px;min-height:100%;display:flex;flex-direction:column}#warn{display:none;margin-bottom:12px;padding:10px 14px;border-left:4px solid var(--rose);background:color-mix(in srgb,var(--rose) 18%,transparent);border-radius:var(--r-sm);color:var(--white)}#warn ul{margin:4px 0 0;padding-left:18px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}.sgrid{display:flex;gap:10px;align-items:flex-start;margin-bottom:10px}.mcol{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:10px}.sect{margin:14px 2px 8px}.batrow{display:flex;align-items:center;gap:14px;margin-top:4px}.batsvg{width:118px;flex:none}.batsvg .body{fill:none;stroke:var(--white);stroke-width:3;opacity:.85}.batsvg .cap{fill:var(--white);opacity:.85}.batsvg .lvl{transition:width .8s ease,fill .4s}.batsvg .bolt{fill:var(--ink);stroke:var(--white);stroke-width:1.2;display:none}.batsvg.chg .bolt{display:block}.batsvg.chg .lvl{animation:chg 2s ease-in-out infinite}@keyframes chg{50%{opacity:.6}}.cells{display:flex;gap:8px;margin:8px 0 4px}.cell{flex:1;text-align:center;font-size:.7rem;color:var(--p);font-variant-numeric:tabular-nums}.cell .cb{height:30px;border-radius:3px;background:var(--line);position:relative;overflow:hidden;margin-bottom:3px}.cell .cb i{position:absolute;left:0;right:0;bottom:0;background:var(--c);transition:height .8s}.cell.weak{color:var(--rose);font-weight:600}.cell.weak .cb{box-shadow:0 0 0 2px var(--rose)}.donutrow{display:flex;align-items:center;gap:14px;margin-top:4px}.donut{width:76px;height:76px;flex:none}.donut .tr{fill:none;stroke:var(--line);stroke-width:9}.donut .vl{fill:none;stroke:var(--c);stroke-width:9;stroke-linecap:round;transition:stroke-dasharray .8s}.donut text{fill:var(--white);font-size:15px;font-weight:600;text-anchor:middle;font-family:inherit}.dials{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}.dial{padding:10px 8px;text-align:center}.dial svg{width:100%;max-width:170px;display:block;margin:0 auto;overflow:visible}.dial .trk{fill:none;stroke:var(--line);stroke-width:10;stroke-linecap:round}.dial .val{fill:none;stroke-width:10;stroke-linecap:round;transition:stroke-dasharray .7s ease,stroke .4s}.dial .zone{fill:none;stroke:var(--rose);stroke-width:3;opacity:.7}.dial .tick{stroke:rgba(var(--tint),.25);stroke-width:1.5}.dial .mark{stroke:var(--rose);stroke-width:2.5;stroke-linecap:round}.dial .mk{fill:var(--rose);font-size:8.5px;font-weight:600;font-family:inherit}.dial .needle{stroke:var(--white);stroke-width:3;stroke-linecap:round;transform-box:view-box;transform-origin:70px 70px;transition:transform .7s cubic-bezier(.3,1.4,.5,1)}.dial .hub{fill:var(--white)}.dial .hub2{fill:var(--panel)}.dial .num{fill:var(--white);font-size:19px;font-weight:700;text-anchor:middle;font-family:inherit}.dial .unit{fill:var(--p);font-size:10px;font-weight:400}.dial .lim{fill:var(--p);font-size:8.5px;font-family:inherit}.dial .dl{font-size:.82rem;margin-top:-2px}.dial .ds{font-size:.72rem;color:var(--p)}.dial .ds b{font-weight:600}.foot{font-size:.75rem;color:var(--p);margin-top:auto;padding-top:12px;text-align:right}.app-files{height:100%;display:flex;flex-direction:column;container-type:inline-size}.crumbs{flex:1;min-width:110px;color:var(--p);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.crumbs a{color:var(--white);cursor:pointer;text-decoration:none}.crumbs a:hover{color:var(--wa)}.f-upinfo{margin-left:auto;color:var(--peach);cursor:pointer;text-decoration:none}.f-upinfo:hover{text-decoration:underline}.f-upinfo.bad{color:var(--rose)}.selclr{color:var(--wa);cursor:pointer;text-decoration:none;margin-left:6px}.viewwrap,.app-files .info{user-select:none;-webkit-user-select:none}.viewwrap{flex:1;min-height:0;overflow:auto;position:relative;scrollbar-width:thin;scrollbar-color:var(--wa) transparent;outline:3px dashed transparent;outline-offset:-6px;transition:outline-color .15s}.viewwrap.over{outline-color:var(--wa)}.fview{min-height:100%;padding:6px}.item{display:flex;align-items:center;gap:8px;padding:6px 8px;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;cursor:default}.item.over{outline:2px dashed var(--wa);outline-offset:-2px;background:color-mix(in srgb,var(--wa) 16%,transparent)}.item.hid .nm{opacity:.6;font-style:italic}.item.cut{opacity:.4}.item .chk{margin:0;accent-color:var(--wa);opacity:.35;transition:opacity .12s}.item:hover .chk,.item.sel .chk{opacity:1}.item .ic{font-size:20px;width:26px;text-align:center;position:relative;display:inline-grid;place-items:center}.item .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.item .sz,.item .ty,.item .mt{display:none;color:var(--p);font-size:.8rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.item .loc{display:none}.keepb{position:absolute;right:-5px;bottom:-4px;font-size:10px;width:15px;height:15px;border-radius:50%;display:grid;place-items:center;background:var(--gold);color:var(--ink);box-shadow:0 0 0 2px var(--window-bg)}.v-icons .keepb{right:6px;bottom:2px;width:20px;height:20px;font-size:12px}.lasso{position:absolute;z-index:5;display:none;pointer-events:none;border:1px solid var(--wa);background:color-mix(in srgb,var(--wa) 16%,transparent);border-radius:3px}.dhead{display:none;padding:6px 14px;font-size:.75rem;color:var(--p);border-bottom:1px solid var(--line)}.dhead .sk{cursor:pointer}.dhead .sk:hover{color:var(--white)}.dhead .sk.on{color:var(--on)}.drow,.v-details .item{grid-template-columns:20px 26px minmax(0,1fr) 84px 120px 140px 34px;gap:8px;align-items:center}.v-details .dhead{display:grid}.v-details .item{display:grid;border-radius:0;border-bottom:1px solid rgba(var(--tint),.05)}.v-details .item .sz,.v-details .item .ty,.v-details .item .mt{display:block}.v-details .item .sz{text-align:right}.v-list .fview{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:2px;align-content:start}.v-icons .fview{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:6px;align-content:start;padding:10px}.v-icons .item{flex-direction:column;position:relative;padding:14px 6px 8px;text-align:center;gap:4px;border-radius:var(--r)}.v-icons .item .ic{font-size:44px;width:88px;height:66px;line-height:1.1}.v-icons .item .nm{white-space:normal;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;word-break:break-word;font-size:.8rem;width:100%}.v-icons .item .chk{position:absolute;top:6px;left:6px}.v-icons .item .more{position:absolute;top:2px;right:0}.searchbar{display:none;align-items:center;gap:10px;padding:6px 12px;background:color-mix(in srgb,var(--wa) 14%,transparent);font-size:.85rem}.searching .searchbar{display:flex}.searching.v-details .item .ty{display:none}.searching.v-details .item .loc{display:block;color:var(--p);font-size:.8rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.item .ic .th{position:absolute;left:50%;top:50%;translate:-50% -50%;opacity:0;width:26px;height:26px;object-fit:cover;border-radius:4px;background:rgba(var(--tint),.06);transition:opacity .2s}.item .ic.has-th .th{opacity:1}.item .ic.has-th>.ico{visibility:hidden}.item .thplay{display:none;position:absolute;right:-2px;bottom:-2px;font-size:9px;width:14px;height:14px;border-radius:50%;place-items:center;background:rgba(10,4,14,.8);color:#fff}.item .ic.has-th .thplay{display:grid}.v-icons .item .ic .th{width:88px;height:66px;border-radius:5px;box-shadow:0 2px 6px rgba(0,0,0,.35)}.v-icons .item .thplay{right:4px;bottom:4px;width:22px;height:22px;font-size:12px}body.dragfiles .window:not(.active) .viewwrap{outline:1px dashed color-mix(in srgb,var(--wa) 50%,transparent);outline-offset:-4px}@container (max-width:900px){.f-cut .lbl,.f-copy .lbl,.f-paste .lbl,.f-ren .lbl,.f-del .lbl,.f-prop .lbl{display:none}}@container (max-width:600px){.drow,.v-details .item{grid-template-columns:20px 26px minmax(0,1fr) 72px 34px}.v-details .item .ty,.v-details .item .mt,.dhead .ty,.dhead .mt{display:none}.lbl{display:none}}@container (max-width:420px){.app-files .fbar{gap:4px;padding:6px 8px}.app-files .fbar .btn{padding:0 9px}}@media (pointer:coarse){.item{padding:9px 8px}.app-files:not(.selecting) .item .chk{display:none}.v-details.app-files:not(.selecting) .item{grid-template-columns:0 26px minmax(0,1fr) 72px 34px}}.ctx{position:fixed;z-index:15000;display:none;min-width:210px;max-width:min(340px,96vw);padding:4px;background:var(--pop);border:1px solid var(--pop-line);border-radius:var(--r);box-shadow:var(--shadow);backdrop-filter:blur(10px);animation:pop .14s var(--ease)}@keyframes pop{from{opacity:0;transform:scale(.94)}to{opacity:1;transform:none}}.ctx button{display:flex;justify-content:space-between;align-items:center;gap:24px;width:100%;background:transparent;border:0;color:var(--white);font:inherit;font-size:.88rem;text-align:left;padding:7px 12px;border-radius:var(--r-sm);cursor:pointer;transition:background .1s}.ctx button:hover:not(:disabled){background:var(--sel)}.ctx button:disabled{opacity:.35;cursor:default}.ctx button.danger{color:var(--rose)}.ctx kbd{font:.75rem 'Main',sans-serif;color:var(--p)}.ctx hr{border:0;border-top:1px solid var(--line);margin:4px 2px}.ctx button .ml{display:inline-flex;gap:10px;align-items:center;min-width:0}.ctx button .ml .ico{color:var(--p)}.ctx button.danger .ml .ico{color:var(--rose)}.ctx .mh{padding:6px 12px 2px}.ctx.sheet{left:6px!important;right:6px;bottom:calc(var(--tb) + 6px);top:auto!important;max-width:none;max-height:72vh;overflow:auto;padding:6px 6px 8px;border-radius:14px;box-shadow:0 0 0 100vmax rgba(8,3,12,.45),var(--shadow);animation:sheetup .24s var(--ease)}.ctx.sheet::before{content:"";display:block;width:38px;height:4px;border-radius:2px;background:var(--line2);margin:2px auto 6px}.ctx.sheet .shead{padding:2px 12px 8px;margin-bottom:4px;border-bottom:1px solid var(--line);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;text-transform:none;letter-spacing:0;font-size:.82rem}.ctx.sheet button{padding:12px 14px;font-size:.95rem}@keyframes sheetup{from{transform:translateY(40px);opacity:0}to{transform:none;opacity:1}}.overlay{position:fixed;inset:0;z-index:20000;background:rgba(20,8,24,.55);display:grid;place-items:center;padding:12px;animation:fade .16s ease}@keyframes fade{from{opacity:0}}.window.modal{position:relative;width:min(440px,94vw);max-height:86vh;animation:modalin .2s var(--ease)}.window.modal.wide{width:min(560px,94vw)}@keyframes modalin{from{opacity:0;transform:translateY(10px) scale(.97)}}.mbody{padding:16px 18px}.mbody .pre{white-space:pre-wrap;color:var(--peach);line-height:1.5}.mfoot{display:flex;justify-content:flex-end;gap:8px;padding:0 18px 16px}.ptable{width:100%;border-collapse:collapse;font-size:.88rem}.ptable td{padding:6px 0;vertical-align:top;border-bottom:1px solid var(--line)}.ptable td:first-child{color:var(--p);width:38%;padding-right:10px;white-space:nowrap}.ptable td:last-child{word-break:break-all}.chooser{max-height:52vh;overflow:auto;margin-top:8px;border:1px solid var(--line);border-radius:var(--r-sm)}.chooser .item{cursor:pointer}.chooser .crumbs{font-size:.85rem}body.mobile #desktop{grid-auto-flow:row;grid-template-rows:none;grid-template-columns:repeat(auto-fill,minmax(82px,1fr));grid-auto-rows:100px;direction:ltr;justify-items:center;padding:16px 10px;overflow:auto}body.mobile #desktop .dbreak{display:none}body.mobile .window:not(.modal){top:8px!important;left:8px!important;right:8px;bottom:calc(var(--tb) + 8px);width:auto!important;height:auto!important}body.mobile .window.pane-l:not(.modal){right:calc(50% + 4px)}body.mobile .window.pane-r:not(.modal){left:calc(50% + 4px)!important}body.mobile .window:not(.modal) .window-header{cursor:default}body.mobile .window:not(.active) .window-header{filter:saturate(.55) brightness(.85)}body.mobile .wbtn.max{display:none}body.mobile .wbtn{width:44px}body.fold .wbtn.split{display:grid}body.fold.split .wbtn.split{background:rgba(28,18,34,.14)}body.mobile #tray{min-width:0;padding:0 10px}body.mobile #tasks{padding:0 4px;gap:4px}body.mobile .task{flex:0 1 50%;min-width:0;padding:0 12px;justify-content:flex-start;font-size:.9rem;gap:8px}body.mobile .task .tlabel{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}body.mobile .task:not(.on){opacity:.7}body.mobile .task::after{width:0}body.mobile .task.on::after{width:100%}@media (max-width:380px){#tray_clock{display:none}}.ico{display:inline-flex;align-items:center;justify-content:center;width:1.2em;line-height:1;flex:none}.ico .bi{display:none}body.bi-ok .ico .bi{display:inline-block}body.bi-ok .ico .em{display:none}body.bi-ok .k-folder{color:var(--gold)}body.bi-ok .k-image{color:var(--coral)}body.bi-ok .k-video{color:var(--rose)}body.bi-ok .k-audio{color:var(--mauve)}body.bi-ok .k-pdf{color:var(--rose)}body.bi-ok .k-doc{color:var(--dusk)}body.bi-ok .k-sheet{color:var(--mint)}body.bi-ok .k-slides{color:var(--amber)}body.bi-ok .k-archive{color:var(--peach)}body.bi-ok .k-code{color:var(--mint)}body.bi-ok .k-disk,body.bi-ok .k-file{color:var(--p)}body.bi-ok .shortcut .sic,body.bi-ok .atile .sic{border-radius:14px;background:var(--wa);color:var(--ink);filter:none;box-shadow:0 6px 14px rgba(0,0,0,.35),inset 0 -3px 0 rgba(0,0,0,.12)}body.bi-ok .shortcut .sic{width:58px;height:58px;margin:3px;font-size:28px}body.bi-ok .atile .sic{width:48px;height:48px;border-radius:12px;font-size:22px}body.bi-ok .wicon{font-size:15px}#appmenu{position:fixed;z-index:14000;bottom:calc(var(--tb) + 8px);left:calc(var(--tb) + 4px);width:min(380px,calc(100vw - 16px));max-height:calc(100vh - var(--tb) - 24px);overflow:auto;padding:10px;background:var(--pop);border:1px solid var(--pop-line);border-radius:var(--r);box-shadow:var(--shadow);backdrop-filter:blur(10px);transform-origin:0 100%;animation:menuup .2s var(--ease)}@keyframes menuup{from{opacity:0;transform:translateY(12px) scale(.97)}to{opacity:1;transform:none}}body.mobile #appmenu{left:8px;right:8px;width:auto}#appmenu h4{margin:4px 6px 8px}.agrid{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-bottom:6px}.atile{background:transparent;border:0;border-radius:var(--r);padding:10px 4px 8px;color:var(--white);font:inherit;font-size:.8rem;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:6px;transition:background .12s}.atile:hover{background:var(--hover)}.atile.on{background:var(--sel)}.atile .sic{width:48px;height:48px;display:grid;place-items:center;font-size:32px;transition:scale .15s var(--ease)}.atile:hover .sic{scale:1.06}.alist{display:flex;flex-direction:column;gap:2px}.arow{display:flex;align-items:center;gap:10px;padding:7px 8px;cursor:pointer;font-size:.86rem}.arow .tt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.arow .eq i{animation:eq .9s ease-in-out infinite}.arow .eq i:nth-child(2){animation-delay:-.3s}.arow .eq i:nth-child(3){animation-delay:-.6s}.app-pad{padding:14px}.hbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:12px}.hbar .sp{flex:1}.chartbox{padding:12px 14px 6px;margin-bottom:10px}.chartbox h3{margin:0;font-size:.9rem}.chartbox .stat{font-size:.78rem;color:var(--p);margin:2px 0 6px}.legend{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:.78rem;color:var(--p);margin-bottom:4px}.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}.legend b{color:var(--white);font-weight:600}.chart{position:relative;height:190px}.chart svg{display:block;width:100%;height:100%;overflow:visible}.chart text{fill:var(--p);font-size:10.5px;font-family:inherit}.tip{position:absolute;pointer-events:none;background:var(--pop);border:1px solid var(--line2);border-radius:var(--r-sm);padding:6px 9px;font-size:.78rem;white-space:nowrap;display:none;z-index:2;box-shadow:var(--shadow)}.tip .tt{color:var(--p);margin-bottom:2px}.tip i{display:inline-block;width:10px;height:3px;margin-right:6px;vertical-align:middle;border-radius:2px}.nodata{height:190px;display:grid;place-items:center;color:var(--p);font-size:.85rem;text-align:center}.signal{display:inline-flex;align-items:flex-end;gap:2px;height:16px;margin-right:8px;vertical-align:-2px}.signal i{width:4px;background:rgba(var(--tint),.18);border-radius:1px}.signal i.on{background:var(--mint)}.tbl{width:100%;border-collapse:collapse;font-size:.84rem}.tbl th{text-align:left;font-weight:500;color:var(--p);font-size:.75rem;padding:4px 8px 6px 0;border-bottom:1px solid var(--line)}.tbl td{padding:7px 8px 7px 0;border-bottom:1px solid rgba(var(--tint),.05);white-space:nowrap}.tbl td.wrap{white-space:normal;word-break:break-all}.svc{display:flex;align-items:center;gap:10px;padding:9px 0;border-bottom:1px solid var(--line)}.svc:last-child{border:0}.svc .nm2{flex:1;min-width:0}.svc .st{font-size:.78rem;color:var(--p)}.svc.adm .admic,.svc .admic,.tcard .admic{font-size:1.15rem;color:var(--wa);width:22px;text-align:center;flex:none}.app-ctl{min-height:100%}.ctl-tabs{position:sticky;top:0;z-index:3;display:flex;flex-wrap:wrap;padding:8px 10px;background:var(--panel);border-bottom:1px solid var(--line);backdrop-filter:blur(8px)}.wcl .wact{display:flex;gap:4px;flex:none}.wcl .wact .btn{padding:0 9px}.wcl.isblk .nm2>div:first-child{opacity:.7}.btn.soft.blk{color:var(--rose)}.btn.soft.blk:hover{background:color-mix(in srgb,var(--rose) 18%,transparent)}.testbar{display:flex;align-items:center;gap:12px;margin-bottom:8px}.testbar .note{margin:0}.tcard{border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:8px;background:rgba(var(--tint),.03)}.tcard .thead{display:flex;align-items:center;gap:10px}.tcard .nm2{flex:1;min-width:0}.tcard .st{font-size:.78rem;color:var(--p)}.tcard .tbody{margin-top:8px;padding-top:8px;border-top:1px dashed var(--line2)}.tcard .tms{font-size:.72rem;color:var(--p);margin-top:4px;text-align:right}.tres{font-size:.68rem;font-weight:700;letter-spacing:.06em;border-radius:6px;padding:1px 7px;margin-left:8px;vertical-align:1px}.tres.ok{background:color-mix(in srgb,var(--mint) 22%,transparent);color:var(--mint)}.tres.bad{background:color-mix(in srgb,var(--rose) 22%,transparent);color:var(--rose)}.tres.warn{background:color-mix(in srgb,var(--amber) 22%,transparent);color:var(--amber)}.uiform .pre{margin:0 0 12px}.fgrid{display:grid;grid-template-columns:1fr 1fr;gap:10px 12px}.fl{grid-column:1 / -1;display:flex;flex-direction:column;font-size:.82rem;color:var(--p)}.fl.half{grid-column:auto}.fl .inp{margin-top:4px}.fl small{margin-top:3px;font-size:.72rem;color:var(--p);opacity:.8}.fsep{grid-column:1 / -1;font-size:var(--label);letter-spacing:.08em;text-transform:uppercase;color:var(--wa);margin-top:4px}.fextra{margin-top:10px}.ferr{margin:12px 0 0;padding:8px 10px;border-left:3px solid var(--rose);background:color-mix(in srgb,var(--rose) 14%,transparent);color:var(--white);font-size:.84rem}@media (max-width:520px){.fl.half{grid-column:1 / -1}}.uplink{display:flex;align-items:center;gap:14px}.upic{width:46px;height:46px;flex:none;border-radius:12px;display:grid;place-items:center;font-size:24px;background:color-mix(in srgb,var(--wa) 20%,transparent);color:var(--wa)}.uplink .sub{word-break:break-word}body.demo .nodemo{display:none!important}.onlydemo{display:none}body.demo .onlydemo{display:block}.demorow{display:flex;gap:14px;align-items:center;justify-content:space-between;flex-wrap:wrap}.demorow>div{flex:1;min-width:220px}.demotag{background:var(--gold);color:var(--ink);font-weight:700;font-size:.62rem;letter-spacing:.06em;padding:0 5px;border-radius:3px;margin-right:4px}.keepbox{margin-top:12px;padding:10px 12px;border:1px dashed var(--line2);border-radius:var(--r)}.keephead{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:8px}.keephead b{display:inline-flex;align-items:center;gap:6px}.keephead b .ico{color:var(--gold)}.chips{display:flex;flex-wrap:wrap;gap:6px;font-size:.85rem}.chip{display:inline-flex;align-items:center;gap:6px;height:28px;padding:0 4px 0 10px;border-radius:14px;background:rgba(var(--tint),.06);border:1px solid var(--line2);max-width:100%}.chip a{cursor:pointer;text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.chip a:hover{color:var(--wa)}.chipx{width:22px;height:22px;border-radius:50%;border:0;background:transparent;color:var(--p);display:grid;place-items:center;cursor:pointer;font-size:11px}.chipx:hover{background:var(--rose);color:var(--ink)}.themes{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}body.dragscrolling,body.dragscrolling *{cursor:grabbing!important;user-select:none!important}#app-theme .chkrow{display:flex;align-items:center;gap:8px;margin:6px 0}.themes .tgroup{grid-column:1 / -1;font-size:var(--label);letter-spacing:.08em;text-transform:uppercase;color:var(--p);margin-top:4px}.themes .tgroup:not(:first-child){margin-top:10px}.theme{background:var(--panel);border:2px solid transparent;border-radius:var(--r);padding:0;cursor:pointer;color:var(--white);font:inherit;text-align:left;overflow:hidden;transition:border-color .15s,transform .15s var(--ease)}.theme:hover{border-color:var(--line2);transform:translateY(-2px)}.theme.on{border-color:var(--on)}.theme .sky{height:62px;position:relative}.theme .sw{display:flex;gap:4px;padding:8px 10px 2px}.theme .sw i{width:14px;height:14px;border-radius:50%}.theme .tn{padding:2px 10px 9px;font-size:.85rem;display:flex;justify-content:space-between}.wpbox{display:flex;gap:14px;align-items:center;flex-wrap:wrap}.wpthumb{position:relative;overflow:hidden;width:160px;height:96px;border-radius:var(--r);background:var(--window-bg) center/cover no-repeat;border:1px solid var(--line2);flex:none;display:grid;place-items:center;color:var(--p);font-size:.75rem;text-align:center}.wpthumb.img::after{content:"";position:absolute;inset:0;background:var(--dimc);opacity:var(--dim)}.chkrow{display:inline-flex;align-items:center;gap:8px;cursor:pointer}.chkrow input{accent-color:var(--wa);width:16px;height:16px;margin:0}.wpopts{display:grid;grid-template-columns:auto 1fr;gap:8px 12px;align-items:center;margin-top:12px;max-width:420px;font-size:.85rem}.wpopts .slider{flex:none;width:100%}.powerscreen{position:fixed;inset:0;z-index:30000;display:grid;place-items:center;text-align:center;padding:24px;background:rgba(18,8,24,.92);backdrop-filter:blur(8px);animation:fade .3s ease}.powerscreen .big{font-size:3rem}.powerscreen p{color:var(--peach);max-width:420px;margin:10px auto 0;line-height:1.5}.app-preview{height:100%;display:flex;flex-direction:column;container-type:inline-size;position:relative}.app-preview.dropping::after{content:"Lepas untuk membuka";position:absolute;inset:8px;display:grid;place-items:center;border:3px dashed var(--wa);border-radius:var(--r);background:color-mix(in srgb,var(--window-bg) 80%,transparent);font-weight:600;z-index:10;pointer-events:none}.pvbar{display:flex;gap:6px;align-items:center;padding:8px 10px;background:var(--panel);border-bottom:1px solid var(--line)}.pvname{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:.88rem}.pvname small{color:var(--p);margin-left:8px}.app-preview.blank .pv-dup,.app-preview.blank .pv-tab,.app-preview.blank .pv-dl,.app-preview.blank .pv-prev,.app-preview.blank .pv-next{display:none}.pvstage{flex:1;min-height:0;position:relative;overflow:auto;display:flex;align-items:center;justify-content:center;background:rgba(10,4,14,.6);container-type:inline-size}.pvstage.media{overflow:hidden}.pvstage:fullscreen{background:#000}.pvstage iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:#fff}.pvempty{text-align:center;color:var(--p);padding:20px;max-width:420px}.pvempty .big{font-size:56px;margin-bottom:8px}.pvempty small{display:block;margin-top:4px;font-size:.8rem}.zoomwrap{position:absolute;inset:0;overflow:hidden;touch-action:none}.zoomwrap.zoomed{cursor:grab}.zoomwrap.panning{cursor:grabbing}.zoomwrap img,.zoomwrap video{position:absolute;left:0;top:0;width:100%;height:100%;object-fit:contain;transform-origin:0 0;will-change:transform;user-select:none;-webkit-user-select:none;-webkit-user-drag:none}.zoombar{position:absolute;top:10px;right:10px;z-index:3;display:flex;gap:2px;padding:3px;border-radius:var(--r);background:rgba(20,10,26,.78);backdrop-filter:blur(6px);transition:opacity .25s}.zoombar button{background:transparent;border:0;color:var(--white);height:28px;min-width:32px;padding:0 6px;border-radius:6px;cursor:pointer;font:inherit;font-size:.8rem;display:grid;place-items:center}.zoombar button:hover{background:var(--press)}.mctl{display:flex;align-items:center;gap:6px;padding:10px 14px;color:var(--white);z-index:3}.media .mctl.over{position:absolute;left:0;right:0;bottom:0;padding:26px 14px 12px;background:linear-gradient(transparent,rgba(10,4,14,.88));transition:opacity .25s}.pvstage.idle .mctl.over,.pvstage.idle .zoombar{opacity:0;pointer-events:none}.pvstage.idle{cursor:none}.mbtn{position:relative;flex:none;background:transparent;border:0;color:var(--white);width:34px;height:34px;border-radius:50%;display:grid;place-items:center;cursor:pointer;font:inherit;font-size:17px;transition:background .15s,color .15s,opacity .15s}.mbtn:hover{background:var(--press)}.mbtn.play{width:42px;height:42px;font-size:20px;background:linear-gradient(145deg,var(--amber),var(--rose));color:var(--ink);box-shadow:0 4px 12px rgba(242,102,139,.35)}.mbtn.play:hover{filter:brightness(1.1)}.mbtn.tg:not(.on){opacity:.55}.mbtn.on{color:var(--on);background:color-mix(in srgb,var(--on) 20%,transparent);opacity:1}.mbtn.on::after{content:"";position:absolute;bottom:2px;left:50%;width:4px;height:4px;margin-left:-2px;border-radius:50%;background:var(--on)}.mbtn.speed{width:auto;min-width:38px;padding:0 8px;border-radius:14px;font-size:.78rem;font-weight:600}.mtime{flex:none;font-size:.78rem;color:var(--peach);font-variant-numeric:tabular-nums;white-space:nowrap;margin:0 4px}.slider{position:relative;flex:1;min-width:60px;height:22px;display:flex;align-items:center;cursor:pointer;touch-action:none}.slider .trk{position:absolute;left:0;right:0;height:5px;border-radius:3px;background:rgba(var(--tint),.18);overflow:hidden;transition:height .12s}.slider:hover .trk,.slider.drag .trk{height:7px}.slider .buf{position:absolute;left:0;top:0;bottom:0;width:0;background:rgba(var(--tint),.22)}.slider .fill{position:absolute;left:0;top:0;bottom:0;width:0;background:linear-gradient(90deg,var(--amber),var(--rose))}.slider .thumb{position:absolute;left:0;width:14px;height:14px;border-radius:50%;background:var(--white);transform:translateX(-50%) scale(.85);box-shadow:0 1px 5px rgba(0,0,0,.5);transition:transform .12s}.slider:hover .thumb,.slider.drag .thumb{transform:translateX(-50%) scale(1.15)}.slider .tipx{position:absolute;bottom:22px;transform:translateX(-50%);background:var(--pop);border:1px solid var(--line2);padding:2px 7px;border-radius:4px;font-size:.72rem;white-space:nowrap;display:none;pointer-events:none}.slider:hover .tipx,.slider.drag .tipx{display:block}.slider.vol{flex:0 0 80px;min-width:0}@media (pointer:coarse){.slider.vol{display:none}.slider{height:30px}.slider .thumb{transform:translateX(-50%) scale(1.1)}}@container (max-width:560px){.mctl .opt{display:none}.mtime{font-size:.72rem}}.mctl.aud{flex-direction:column;align-items:stretch;gap:2px;padding:12px 16px 10px;background:rgba(var(--tint),.05);border:1px solid var(--line);border-radius:16px}.aud .r1{display:flex;align-items:center;gap:10px}.aud .r2{display:grid;grid-template-columns:1fr auto 1fr;align-items:center}.aud .mid{display:flex;align-items:center;gap:6px}.aud .lft{display:flex;gap:4px}.aud .rgt{display:flex;align-items:center;gap:4px;justify-content:flex-end}.plist{background:rgba(var(--tint),.04);border:1px solid var(--line);border-radius:12px;padding:6px}.plist h4{margin:6px 8px 8px;display:flex;justify-content:space-between;gap:10px}.plist h4 span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ptrk{display:flex;align-items:center;gap:10px;padding:7px 10px;cursor:pointer;font-size:.86rem}.ptrk .tn{width:22px;text-align:right;color:var(--p);font-size:.75rem;font-variant-numeric:tabular-nums;flex:none}.ptrk .tt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ptrk .tt small{color:var(--p);margin-left:8px;font-size:.75rem}.ptrk.cur .tn{color:var(--on)}.eq{display:inline-flex;align-items:flex-end;gap:2px;height:12px}.eq i{width:3px;background:var(--on);border-radius:1px;height:30%}.playing .ptrk.cur .eq i{animation:eq .9s ease-in-out infinite}.playing .ptrk.cur .eq i:nth-child(2){animation-delay:-.3s}.playing .ptrk.cur .eq i:nth-child(3){animation-delay:-.6s}.ptrk .eq{visibility:hidden}.ptrk.cur .eq{visibility:visible}@keyframes eq{0%,100%{height:25%}50%{height:100%}}.app-music{height:100%;display:flex;flex-direction:column;container-type:inline-size}.mu-tabs{padding:8px 10px;background:var(--panel);border-bottom:1px solid var(--line)}.mu-main,.mu-lib{flex:1;min-height:0}.app-music[data-t="now"] .mu-lib,.app-music[data-t="lib"] .mu-main{display:none}.mu-main{display:flex;flex-direction:column;gap:14px;padding:16px;overflow:auto}.mu-now{display:flex;flex-direction:column;align-items:center;gap:12px;flex:none}.acover{flex:none;width:min(190px,38vw,26vh);aspect-ratio:1;border-radius:22px;display:grid;place-items:center;font-size:min(80px,16vw,11vh);background:linear-gradient(145deg,var(--window-bg-2),var(--rose) 60%,var(--amber));box-shadow:0 18px 40px rgba(0,0,0,.45);transition:transform .5s var(--ease)}.playing .acover{transform:scale(1.04)}.acover{position:relative;overflow:hidden}.acover img.art{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .35s}.acover.has-art img.art{opacity:1}.acover.has-art>.ico{visibility:hidden}.ptrk .pth,.mu-folder .fth{position:relative;flex:none;display:grid;place-items:center;border-radius:5px;overflow:hidden;color:var(--mauve)}.ptrk .pth{width:28px;height:28px;background:rgba(var(--tint),.06);font-size:14px}.mu-folder .fth{width:38px;height:38px;border-radius:7px;background:rgba(var(--tint),.06);font-size:18px}.ptrk .pth img,.mu-folder .fth img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .25s}.ptrk .pth img.ok,.mu-folder .fth img.ok{opacity:1}body.bi-ok .acover .ico{color:#fff}.atitle{font-size:1.05rem;font-weight:600;text-align:center;max-width:92%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.asub{font-size:.78rem;color:var(--p);margin-top:-8px;text-align:center}.aviz{width:min(560px,100%);height:64px;flex:none}.mu-now .mctl{width:min(640px,100%)}#mu_queue{flex:none}@container (max-width:759px){.mu-main{align-items:center}.mu-now{display:contents}.mu-now>*,#mu_queue{flex-shrink:0}#mu_queue{align-self:stretch}.mu-now .mctl{position:sticky;top:0;z-index:2;flex:none;background:linear-gradient(rgba(var(--tint),.05),rgba(var(--tint),.05)),var(--window-bg);box-shadow:0 6px 16px rgba(10,4,14,.25)}.mu-now .mctl::before{content:"";position:absolute;left:-16px;right:-16px;top:-17px;height:17px;background:var(--window-bg)}}.mu-lib{display:flex;flex-direction:column}.mu-lib .fbar .search{flex:1 1 200px;width:auto}.mu-libl{flex:1;min-height:0;overflow:auto;padding:4px 8px 12px}.mu-libl .info{border:0;padding:6px 6px 2px}.mu-folder{display:flex;align-items:center;gap:10px;padding:12px 10px 6px;margin-top:4px;border-top:1px solid var(--line);font-weight:600;position:sticky;top:-4px;background:var(--window-bg);z-index:1}.mu-folder:first-of-type{border-top:0}.mu-folder>.ico{color:var(--mauve)}.mu-folder .tt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.mu-folder .tt small{color:var(--p);font-weight:400;margin-left:8px;font-size:.75rem}.mu-folder .n{font-size:.75rem;color:var(--p);font-weight:400}@container (min-width:760px){.mu-main{flex-direction:row;align-items:stretch}.mu-now{flex:1;justify-content:center;min-width:0}#mu_queue{width:300px;overflow:auto;max-height:100%}}.app-trash{display:flex;flex-direction:column;min-height:100%;container-type:inline-size}.app-trash>.fbar{position:sticky;top:0;z-index:2}#tr_list{padding:4px 6px}.trow{display:grid;grid-template-columns:20px 26px minmax(0,1fr) 120px 92px 72px;gap:10px;align-items:center;padding:7px 8px;cursor:default;font-size:.86rem;user-select:none}.trow .chk{margin:0;accent-color:var(--wa)}.trow .ic{font-size:20px;text-align:center}.trow .nm{min-width:0;display:flex;flex-direction:column}.trow .nm b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.trow .nm small{color:var(--p);font-size:.75rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.trow .nm small a{cursor:pointer;text-decoration:none}.trow .nm small a:hover{color:var(--white);text-decoration:underline}.trow .dt,.trow .sz,.trow .left{font-size:.78rem;color:var(--p);white-space:nowrap;text-align:right}.trow .left.soon{color:var(--amber)}@container (max-width:560px){.trow{grid-template-columns:20px 26px minmax(0,1fr) 70px}.trow .dt,.trow .sz{display:none}}.app-logs{display:flex;flex-direction:column;min-height:100%;container-type:inline-size}.app-logs>.fbar{position:sticky;top:0;z-index:2}#lg_tabs .cnt{font-size:.72rem;opacity:.7;font-variant-numeric:tabular-nums}.dot2{width:8px;height:8px;border-radius:50%;background:var(--rose);display:inline-block;margin-left:2px}#lg_q{width:140px;flex:0 1 140px}#up_box{border-bottom:2px solid color-mix(in srgb,var(--wa) 40%,transparent);background:color-mix(in srgb,var(--wa) 6%,transparent)}.lgsec{display:flex;align-items:center;gap:6px;padding:6px 12px;font-size:.8rem;color:var(--peach)}.lgsec .btn{height:26px;font-size:.78rem}.lglist{flex:1}.lrow{display:grid;grid-template-columns:62px 18px 104px minmax(0,1fr);gap:8px;align-items:baseline;padding:6px 12px;border-bottom:1px solid rgba(var(--tint),.05);font-size:.84rem}.lt{font-size:.74rem;color:var(--p);font-variant-numeric:tabular-nums;white-space:nowrap}.llv{color:var(--p);font-size:.85rem}.lv-warning .llv,.lv-warning .lmsg>span{color:var(--amber)}.lv-error .llv,.lv-error .lmsg>span{color:var(--rose)}.lv-error{background:color-mix(in srgb,var(--rose) 7%,transparent)}.lact{font-size:.74rem;color:var(--p);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.lmsg{min-width:0;word-break:break-word}.lcount{font-size:.75rem;color:var(--peach)}.lmeta{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.73rem;color:var(--p);margin-top:2px}.lmeta a{cursor:pointer;color:var(--p);text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}.lmeta a:hover{color:var(--white);text-decoration:underline}@container (max-width:560px){.lrow{grid-template-columns:52px 16px minmax(0,1fr)}.lact{display:none}#lg_act{display:none}}.urow{display:flex;align-items:center;gap:10px;padding:9px 12px;border-bottom:1px solid var(--line)}.uic{flex:none;width:22px;text-align:center;font-size:17px;color:var(--p)}.urow.run .uic{color:var(--wa)}.urow.ok .uic{color:var(--mint)}.urow.err .uic{color:var(--rose)}.umain{flex:1;min-width:0}.uline{display:flex;gap:10px;align-items:baseline;justify-content:space-between}.unm{font-size:.88rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.upct{font-size:.75rem;color:var(--peach);font-variant-numeric:tabular-nums;flex:none}.ubar{height:4px;border-radius:2px;background:var(--line);margin:5px 0 4px;overflow:hidden}.ubar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--amber),var(--rose));transition:width .3s}.urow.ok .ubar i{background:var(--mint)}.urow.err .ubar i,.urow.cancel .ubar i{background:var(--rose);opacity:.5}.urow.wait .ubar,.urow.ok .ubar{opacity:.5}.ust{font-size:.75rem;color:var(--p);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}.urow.err .ust{color:var(--rose)}.udest{font-size:.75rem;color:var(--p);cursor:pointer;flex:none;max-width:40%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-decoration:none}.udest:hover{color:var(--white);text-decoration:underline}.ubtns{display:flex;flex:none}.ubtns .more{font-size:14px;padding:6px 8px}.ubtns .more.x:hover{background:var(--rose);color:var(--ink)}.app-editor{height:100%;display:flex;flex-direction:column;container-type:inline-size;--efs:14px}.esep{width:1px;height:22px;background:var(--line2);margin:0 2px}.efont{align-items:center}.e-fsize{font-size:.78rem;color:var(--p);min-width:40px;text-align:center;font-variant-numeric:tabular-nums}.efind{background:var(--panel);padding:6px 10px;border-bottom:1px solid var(--line);display:flex;flex-direction:column;gap:6px;animation:fadein .18s var(--ease)}.erow{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.e-count{font-size:.78rem;color:var(--p);min-width:70px;text-align:center;font-variant-numeric:tabular-nums}.e-count.bad{color:var(--rose)}.e-case,.e-re{font-family:ui-monospace,Menlo,Consolas,monospace;min-width:34px;justify-content:center}.ewarn{padding:8px 12px;font-size:.84rem;background:color-mix(in srgb,var(--amber) 16%,transparent);border-bottom:1px solid color-mix(in srgb,var(--amber) 40%,transparent);color:var(--white)}.ebox{flex:1;min-height:0;position:relative;overflow:hidden;background:color-mix(in srgb,var(--window-bg-2) 70%,transparent)}.etext,.ehl-in{font:var(--efs)/1.5 ui-monospace,"Cascadia Mono",Menlo,Consolas,"DejaVu Sans Mono",monospace;padding:12px 14px;tab-size:4;letter-spacing:0;white-space:pre-wrap;overflow-wrap:break-word;word-break:normal;box-sizing:border-box}.etext{position:absolute;inset:0;width:100%;height:100%;margin:0;border:0;outline:none;resize:none;background:transparent;color:var(--white);caret-color:var(--wa);overflow:auto;scrollbar-width:thin;scrollbar-color:var(--wa) transparent}.etext::selection{background:color-mix(in srgb,var(--wa) 45%,transparent)}.etext[readonly]{color:color-mix(in srgb,var(--white) 80%,transparent)}.ehl{position:absolute;inset:0;overflow:hidden;pointer-events:none}.ehl-in{position:relative;color:transparent;min-height:100%}.ehl-in mark{color:transparent;background:color-mix(in srgb,var(--gold) 38%,transparent);border-radius:2px}.ehl-in mark.cur{background:color-mix(in srgb,var(--rose) 70%,transparent);box-shadow:0 0 0 1px var(--rose)}.nowrap .etext,.nowrap .ehl-in{white-space:pre;overflow-wrap:normal}.estat{display:flex;gap:14px;align-items:center;padding:4px 12px;font-size:.75rem;color:var(--p);background:var(--panel);border-top:1px solid var(--line);white-space:nowrap;overflow:hidden}.e-mod.dirty{color:var(--amber)}.e-mod.ok{color:var(--mint)}@container (max-width:520px){.estat .e-info,.estat .e-eol{display:none}.efont .e-fsize{min-width:0;font-size:0}}@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important}}:root.light{--tint:0,0,0;--line:rgba(0,0,0,.09);--line2:rgba(0,0,0,.16);--hover:rgba(0,0,0,.05);--press:rgba(0,0,0,.1);--shadow:0 12px 30px rgba(40,30,50,.18);color-scheme:light}:root:not(.light){color-scheme:dark}.light .window{box-shadow:0 10px 28px rgba(40,30,50,.18)}.light .window.active{box-shadow:0 0 0 1px var(--wa),0 16px 38px rgba(40,30,50,.24)}.light .window.lifted{box-shadow:0 0 0 1px var(--wa),0 calc(16px + 12px * var(--lift)) calc(38px + 20px * var(--lift)) rgba(40,30,50,calc(.24 + .1 * var(--lift)))}.light .window:not(.active) .window-header{filter:saturate(.45) brightness(1.18)}.light .shortcut>span{text-shadow:0 0 3px rgba(255,255,255,.95),0 0 8px rgba(255,255,255,.7)}.light .shortcut .sic{filter:drop-shadow(0 2px 3px rgba(40,30,50,.25))}.light .overlay{background:rgba(40,30,50,.35)}.light .pvstage,.light .powerscreen,.light .media .mctl.over{--white:#fbf8ff;--p:#cfc7d9;--tint:255,255,255}</style></head><body>
<canvas id="wall"></canvas>
<canvas id="wallfade" hidden></canvas>
<img id="wallimg" alt="" hidden><div id="walldim" hidden></div>
<div id="taskbar">
<div id="launcher" title="Menu">
<svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="#1c1222" stroke-width="2" stroke-linecap="round"><path d="M5 15a7 7 0 0 1 14 0"/><path d="M2 15h20M5 19h14M12 4v2M4.9 7.9l1.4 1.4M19.1 7.9l-1.4 1.4"/></svg>
</div>
<div id="appbtn" title="Aplikasi"><i data-ic="apps"></i></div>
<div id="tasks"></div>
<div id="tray"><div id="tray_clock">--:--</div><div id="tray_info"></div></div>
<button id="deskbtn" title="Tampilkan desktop / kembalikan jendela"><i data-ic="desktop"></i></button>
</div>
<div id="desktop"></div>
<div id="app-status" class="app-status">
<div id="warn"><b>Peringatan</b><ul id="warnlist"></ul></div>
<div class="sgrid">
<div class="card" style="--c:var(--gold)"><h2>Baterai UPS</h2>
<div class="batrow">
<svg class="batsvg" id="batsvg" viewBox="0 0 132 60" role="img" aria-label="Baterai">
<rect class="body" x="2" y="4" width="118" height="52" rx="9"/><rect class="cap" x="122" y="19" width="8" height="22" rx="3"/>
<rect class="lvl" id="batlvl" x="9" y="11" width="0" height="38" rx="5"/>
<path class="bolt" d="M66 12 L52 33 H62 L56 50 L74 26 H63 Z"/>
</svg>
<div><div class="big" id="b_pct">–</div><div class="sub" id="b_sub"></div></div>
</div>
<details class="more" data-k="batt"><summary>Rincian baterai</summary><div class="cells" id="b_cells"></div><div class="kv" id="b_kv"></div></details>
</div>
<div class="card" style="--c:var(--rose)"><h2>Penyimpanan</h2>
<div class="donutrow">
<svg class="donut" viewBox="0 0 76 76"><circle class="tr" cx="38" cy="38" r="30"/><circle class="vl" id="d_arc" cx="38" cy="38" r="30" pathLength="100" stroke-dasharray="0 100" transform="rotate(-90 38 38)"/><text id="d_pct" x="38" y="43">–</text></svg>
<div><div class="big" id="d_free">–</div><div class="sub" id="d_sub"></div></div>
</div>
<details class="more" data-k="disk"><summary>Rincian penyimpanan</summary><div class="kv" id="d_kv"></div></details>
</div>
<div class="card" style="--c:var(--dusk)"><h2>Jaringan</h2>
<div class="big" id="n_up">–</div><div class="sub" id="n_sub"></div>
<details class="more" data-k="net"><summary>Rincian jaringan</summary><div class="kv" id="n_kv"></div></details>
</div>
<div class="card" style="--c:var(--peach)"><h2>Kesehatan SSD</h2>
<div class="big" id="ssd_t">–</div><div class="sub" id="ssd_sub"></div>
<details class="more" data-k="ssd"><summary>Rincian SMART</summary><div class="kv" id="ssd_kv"></div></details>
</div>
</div>
<div class="sect">Lingkungan &amp; sistem</div>
<div class="dials" id="dials"></div>
<div class="foot" id="s_foot"></div>
</div>
<div id="app-history" class="app-pad">
<div class="hbar">
<div class="seg" id="hrange"><button class="btn soft" data-r="1m">1 menit</button><button class="btn soft" data-r="10m">10 menit</button><button class="btn soft" data-r="1h">1 jam</button><button class="btn soft on" data-r="24h">24 jam</button><button class="btn soft" data-r="7d">7 hari</button><button class="btn soft" data-r="30d">30 hari</button></div>
<span class="sp"></span><a class="btn soft" id="hcsv" href="/api/history.csv?range=24h" style="text-decoration:none"><i data-ic="download"></i> Unduh CSV</a>
</div>
<div class="chartbox"><h3>Suhu (°C)</h3><div class="stat" id="st_temp"></div><div class="legend" id="lg_temp"></div><div class="chart" id="ch_temp"></div></div>
<div class="chartbox"><h3>Kelembapan udara (%)</h3><div class="stat" id="st_hum"></div><div class="chart" id="ch_hum"></div></div>
<div class="chartbox"><h3>Baterai (%)</h3><div class="stat" id="st_batt"></div><div class="chart" id="ch_batt"></div></div>
<p class="note">Rentang 10 menit dan 1 jam memakai data rinci (tiap 5 detik, hilang saat web dimulai ulang). Rentang lain dicatat setiap 1 menit dan disimpan 35 hari. Titik pada grafik adalah rata-rata per interval.</p>
</div>
<div id="app-network" class="app-pad">
<div class="sec"><h3>Koneksi internet</h3><div id="net_up">Memuat…</div></div>
<div id="net_ifaces"></div>
<div class="sec"><h3>Perangkat di hotspot</h3><div id="clients"></div></div>
</div>
<div id="app-control" class="app-ctl">
<div class="ctl-tabs seg" id="ctl_tabs"><button class="btn soft on" data-t="umum"><i data-ic="control"></i> Umum</button><button class="btn soft nodemo" data-t="admin"><i data-ic="shield"></i> Admin</button><button class="btn soft nodemo" data-t="wifi"><i data-ic="wifi"></i> Wi-Fi</button><button class="btn soft nodemo" data-t="uji"><i data-ic="test"></i> Pengujian</button></div>
<div class="ctl-pane app-pad" data-p="umum">
<div class="sec nodemo"><h3>Daya</h3>
<div class="powerrow"><button class="btn soft" id="b_reboot"><i data-ic="reboot"></i> Mulai ulang NAS</button><button class="btn danger" id="b_shutdown"><i data-ic="power"></i> Matikan NAS</button></div>
<p class="note">Saat dimatikan, UPS memutus daya sekitar 30 detik kemudian. Untuk menyalakan lagi: toggle sakelar UPS atau colok charger.</p>
</div>
<div class="sec"><h3>Layanan</h3><div id="svcs"></div>
<p class="note onlydemo">Tombol mulai ulang layanan disembunyikan selama mode demo.</p></div>
<div class="sec"><h3>Mode demo</h3>
<div class="demorow">
<div><div>Status: <span id="demo_state"></span></div>
<p class="note">Untuk presentasi, di semua perangkat: tombol mematikan / memulai ulang NAS, restart layanan, dan Tempat Sampah disembunyikan (server juga menolaknya); isi folder abadi tidak bisa dihapus, dipindah, atau diganti nama. Mematikan mode demo memerlukan <b>password admin</b> (berbeda dari password login).</p>
<p class="note" id="demo_lock" hidden><i data-ic="lock"></i> Dikunci lewat <code>NAS_DEMO=1</code> di file layanan nas-web.</p></div>
<button class="btn" id="demo_btn"></button>
</div>
<div class="keepbox">
<div class="keephead"><b><i data-ic="keep"></i> Folder abadi</b><button class="btn soft" id="keep_add"><i data-ic="newfolder"></i> Tambah folder…</button></div>
<div class="chips" id="keep_list"></div>
<p class="note" id="keep_note"></p>
</div>
</div>
</div>
<div class="ctl-pane app-pad" data-p="admin" hidden>
<div class="sec"><h3>Administrasi</h3>
<div id="adm_rows"><span class="muted">Memuat…</span></div>
<p class="note"><i data-ic="lock"></i> Setiap perubahan memerlukan <b>password admin</b>, yaitu password yang sama untuk mematikan mode demo (bukan password login).</p>
</div>
</div>
<div class="ctl-pane app-pad" data-p="wifi" hidden>
<div class="sec"><h3>Perangkat di hotspot</h3><div id="wifi_info" class="note" style="margin:0 0 8px"></div><div id="wifi_list"><span class="muted">Memuat…</span></div></div>
<div class="sec"><h3>Diblokir</h3><div id="wifi_blocked"></div>
<p class="note"><i data-ic="lock"></i> Perangkat yang diblokir masih bisa menempel ke Wi-Fi, tetapi tidak mendapat alamat IP dan tidak bisa mengakses NAS maupun internet. Blokir tetap berlaku setelah NAS dinyalakan ulang.</p></div>
</div>
<div class="ctl-pane app-pad" data-p="uji" hidden>
<div class="sec"><h3>Uji fungsi NAS</h3>
<div class="testbar"><button class="btn" id="t_all"><i data-ic="test"></i> Jalankan semua</button><span class="note" id="t_sum"></span></div>
<div id="t_list"></div>
<p class="note">Hasil setiap uji juga dicatat di Log Aktivitas (tab Sistem). Uji penyimpanan menulis lalu membaca file sementara 64 MB di SSD dan langsung menghapusnya.</p></div>
</div>
</div>
<div id="app-theme" class="app-pad">
<div class="sec"><h3>Palet warna</h3><div class="themes" id="themes"></div></div>
<div class="sec"><h3>Wallpaper</h3>
<div class="wpbox"><div class="wpthumb" id="wp_thumb"><span></span></div>
<div><div id="wp_name" style="font-size:.9rem;margin-bottom:8px"></div>
<div class="powerrow" style="margin-top:0"><button class="btn" id="wp_pick"><i data-ic="image"></i> Pilih gambar dari NAS…</button><button class="btn soft" id="wp_default"><i data-ic="reload"></i> Pemandangan bawaan</button></div></div></div>
<div class="wpopts" id="wp_opts"><span>Tampilan</span><select class="sortsel" id="wp_fit"><option value="cover">Penuh (dipotong)</option><option value="contain">Utuh</option><option value="center">Tengah (ukuran asli)</option></select>
<span>Perataan</span><select class="sortsel" id="wp_pos"><option value="center">Tengah</option><option value="top">Atas</option><option value="bottom">Bawah</option><option value="left">Kiri</option><option value="right">Kanan</option></select>
<span>Redupkan</span><div id="wp_dim"></div>
<span>Animasi</span><label class="chkrow"><input type="checkbox" id="wp_anim"> Putar GIF / WebP animasi</label></div>
<p class="note">Tip: klik kanan file gambar di Pengelola File lalu pilih "Jadikan wallpaper". Peredup memakai warna tema yang dipilih. Pengaturan disimpan di NAS dan berlaku untuk semua perangkat.</p>
</div>
<div class="sec"><h3>Mouse &amp; layar sentuh</h3>
<label class="chkrow"><input type="checkbox" id="ptr_drag"> Seret untuk menggulir, dan tekan lama untuk klik kanan (untuk layar sentuh yang terbaca sebagai mouse)</label>
<label class="chkrow"><input type="checkbox" id="ptr_one"> Klik sekali untuk membuka file atau folder</label>
<p class="note">Saat "seret untuk menggulir" aktif, menyeret file di Pengelola File ikut menggulir (memindah file dilakukan lewat Potong lalu Tempel), dan kotak pilihan (lasso) dibuat dengan menahan Shift atau Ctrl sambil menyeret. Saat "klik sekali" aktif, pilih item dengan Ctrl/Shift + klik, lasso, atau klik kanan. Setelan ini hanya berlaku untuk browser ini.</p>
</div>
</div>
<div id="app-music" class="app-music">
<div class="mu-tabs seg"><button class="btn soft on" data-t="now"><i data-ic="music"></i> Diputar</button><button class="btn soft" data-t="lib"><i data-ic="album"></i> Pustaka</button></div>
<div class="mu-main">
<div class="mu-now">
<div class="acover" id="mu_cover"><i data-ic="music"></i></div>
<div class="atitle" id="mu_title">Belum ada lagu</div>
<div class="asub" id="mu_sub">Pilih lagu dari Pustaka, atau buka file audio dari Pengelola File.</div>
<canvas class="aviz" id="mu_viz"></canvas>
<div id="mu_ctl"></div>
</div>
<div class="plist" id="mu_queue"></div>
</div>
<div class="mu-lib">
<div class="fbar"><input class="search" id="mu_q" type="search" placeholder="Cari lagu atau folder…"><button class="btn soft" id="mu_all" title="Putar semua lagu secara acak"><i data-ic="shuffle"></i><span class="lbl"> Acak semua</span></button><button class="btn soft" id="mu_rescan" title="Pindai ulang"><i data-ic="reload"></i></button></div>
<div id="mu_lib" class="mu-libl"></div>
</div>
<audio id="mu_audio" preload="metadata"></audio>
</div>
<div id="app-trash" class="app-trash">
<div class="fbar">
<button class="btn" id="tr_restore"><i data-ic="restore"></i><span class="lbl"> Pulihkan</span></button>
<button class="btn soft" id="tr_delete"><i data-ic="close"></i><span class="lbl"> Hapus permanen</span></button>
<span style="flex:1"></span>
<button class="btn danger" id="tr_empty"><i data-ic="trash"></i><span class="lbl"> Kosongkan</span></button>
</div>
<div class="info"><span id="tr_sum"></span></div>
<div id="tr_list"></div>
<div class="empty" id="tr_empty_msg" hidden>Tempat sampah kosong.</div>
</div>
<div id="app-logs" class="app-logs">
<div class="fbar">
<div class="seg" id="lg_tabs">
<button class="btn soft" data-k="file" title="Unggah, unduh, hapus, pindah, salin, thumbnail, …"><i data-ic="files"></i> File <span class="cnt"></span></button>
<button class="btn soft" data-k="system" title="Pesan, peringatan, dan error dari web &amp; nas-monitor"><i data-ic="control"></i> Sistem <span class="cnt"></span><span class="dot2" hidden></span></button>
</div>
<select class="sortsel" id="lg_level" title="Level"><option value="">Semua level</option><option value="info">Info</option><option value="warning">Peringatan</option><option value="error">Error</option></select>
<select class="sortsel" id="lg_act" title="Jenis aksi"></select>
<input class="search" id="lg_q" type="search" placeholder="Saring…">
<span style="flex:1"></span>
<button class="btn soft" id="lg_export" title="Unduh log yang tampil (.txt)"><i data-ic="download"></i></button>
<button class="btn soft nodemo" id="lg_clear" title="Kosongkan log ini"><i data-ic="trash"></i></button>
</div>
<div id="up_box" hidden>
<div class="lgsec"><i data-ic="upload"></i> <span id="up_sum"></span><span style="flex:1"></span><button class="btn soft" id="up_clear" title="Hapus baris yang sudah selesai/gagal"><i data-ic="close"></i><span class="lbl"> Bersihkan</span></button></div>
<div id="up_list"></div>
</div>
<div id="lg_list" class="lglist"></div>
<div class="empty" id="lg_empty" hidden></div>
</div>
<template id="tpl-files"><div class="app-files">
<div class="fbar">
<button class="btn soft f-up" title="Folder induk (Backspace)"><i data-ic="up"></i></button>
<div class="crumbs f-crumbs"></div>
<input class="search f-q" type="search" placeholder="Cari… (Enter: semua subfolder)">
<select class="sortsel f-sort" title="Urutkan"><option value="name">Nama</option><option value="size">Ukuran</option><option value="type">Jenis</option><option value="mtime">Tanggal</option></select>
<button class="btn soft f-sortdir" title="Arah urutan"></button>
<div class="seg f-views">
<button class="btn soft" data-v="icons" title="Ikon"><i data-ic="v_icons"></i></button><button class="btn soft" data-v="list" title="Daftar"><i data-ic="v_list"></i></button><button class="btn soft" data-v="details" title="Detail"><i data-ic="v_details"></i></button>
</div>
<button class="btn soft f-hidden nodemo"></button>
<button class="btn soft f-newwin" title="Buka jendela baru (Alt+N)"><i data-ic="newwin"></i></button>
</div>
<div class="fbar">
<button class="btn f-mk"><i data-ic="newfolder"></i><span class="lbl">Folder</span></button>
<button class="btn f-upl" title="Unggah file atau folder ke folder ini"><i data-ic="upload"></i><span class="lbl">Unggah</span></button><input type="file" class="f-pick" multiple hidden><input type="file" class="f-pickdir" webkitdirectory multiple hidden>
<button class="btn f-dl"><i data-ic="download"></i><span class="lbl">Unduh</span></button>
<button class="btn soft f-cut" title="Potong (Ctrl+X)"><i data-ic="cut"></i><span class="lbl">Potong</span></button>
<button class="btn soft f-copy" title="Salin (Ctrl+C)"><i data-ic="copy"></i><span class="lbl">Salin</span></button>
<button class="btn soft f-paste" title="Tempel (Ctrl+V)"><i data-ic="paste"></i><span class="lbl">Tempel</span></button>
<button class="btn soft f-ren" title="Ganti nama (F2)"><i data-ic="rename"></i><span class="lbl">Ganti nama</span></button>
<button class="btn soft f-del" title="Hapus (Delete)"><i data-ic="trash"></i><span class="lbl">Hapus</span></button>
<button class="btn soft f-prop" title="Properti"><i data-ic="info"></i><span class="lbl">Properti</span></button>
</div>
<div class="info"><span class="f-selinfo"></span><span class="f-clipinfo"></span><a class="f-upinfo" hidden title="Lihat jendela Unggahan"></a></div>
<div class="searchbar"><span class="f-searchinfo"></span><span style="flex:1"></span><button class="btn soft f-endsearch"><i data-ic="close"></i> Tutup pencarian</button></div>
<div class="drow dhead"><span></span><span></span><span class="sk" data-k="name">Nama</span><span class="sz sk" data-k="size" style="text-align:right">Ukuran</span><span class="ty sk" data-k="type">Jenis</span><span class="mt sk" data-k="mtime">Diubah</span><span></span></div>
<div class="viewwrap">
<div class="fview"></div>
<div class="empty fempty" hidden></div>
</div>
</div></template>
<template id="tpl-preview"><div class="app-preview">
<div class="pvbar">
<button class="btn soft pv-prev" title="Sebelumnya (←)"><i data-ic="prev"></i></button><button class="btn soft pv-next" title="Berikutnya (→)"><i data-ic="next"></i></button>
<div class="pvname"></div>
<button class="btn soft pv-open" title="Buka file lain dari NAS"><i data-ic="openfolder"></i><span class="lbl"> Buka…</span></button>
<button class="btn soft pv-wall" title="Jadikan wallpaper" hidden><i data-ic="wallpaper"></i><span class="lbl"> Wallpaper</span></button>
<button class="btn soft pv-edit" title="Buka dengan editor teks" hidden><i data-ic="editor"></i><span class="lbl"> Edit</span></button>
<button class="btn soft pv-dup" title="Gandakan jendela ini"><i data-ic="newwin"></i><span class="lbl"> Jendela baru</span></button>
<a class="btn soft pv-tab" target="_blank" style="text-decoration:none" title="Buka di tab baru"><i data-ic="newtab"></i><span class="lbl"> Tab baru</span></a>
<a class="btn pv-dl" style="text-decoration:none"><i data-ic="download"></i><span class="lbl"> Unduh</span></a>
</div>
<div class="pvstage"></div>
</div></template>
<template id="tpl-editor"><div class="app-editor">
<div class="fbar">
<button class="btn e-save" title="Simpan (Ctrl+S)"><i data-ic="save"></i><span class="lbl">Simpan</span></button>
<button class="btn soft e-saveas" title="Simpan sebagai… (Ctrl+Shift+S)"><i data-ic="saveas"></i><span class="lbl">Simpan sebagai</span></button>
<span class="esep"></span>
<button class="btn soft e-find" title="Cari (Ctrl+F)"><i data-ic="search"></i></button>
<button class="btn soft e-repl" title="Cari &amp; ganti (Ctrl+H)"><i data-ic="replace"></i></button>
<button class="btn soft e-wrap" title="Bungkus baris panjang (Alt+Z)"><i data-ic="wrap"></i><span class="lbl">Wrap</span></button>
<div class="seg efont"><button class="btn soft e-fdown" title="Perkecil huruf (Ctrl+−)">A−</button><span class="e-fsize"></span><button class="btn soft e-fup" title="Perbesar huruf (Ctrl++)">A+</button></div>
<span style="flex:1"></span>
<button class="btn soft e-reload" title="Muat ulang dari NAS"><i data-ic="reload"></i></button>
<a class="btn soft e-dl" title="Unduh" style="text-decoration:none"><i data-ic="download"></i></a>
</div>
<div class="efind" hidden>
<div class="erow">
<input class="inp2 e-q" type="text" placeholder="Cari" spellcheck="false">
<button class="btn soft e-case" title="Bedakan huruf besar/kecil">Aa</button><button class="btn soft e-re" title="Ekspresi reguler (regex)">.*</button>
<span class="e-count"></span>
<button class="btn soft e-prev" title="Sebelumnya (Shift+Enter)"><i data-ic="prev"></i></button><button class="btn soft e-next" title="Berikutnya (Enter)"><i data-ic="next"></i></button>
<button class="btn soft e-fclose" title="Tutup (Esc)"><i data-ic="close"></i></button>
</div>
<div class="erow e-rrow">
<input class="inp2 e-r" type="text" placeholder="Ganti dengan" spellcheck="false">
<button class="btn soft e-r1" title="Ganti (Enter)">Ganti</button><button class="btn soft e-rall" title="Ganti semua (Ctrl+Enter)">Ganti semua</button>
</div>
</div>
<div class="ewarn" hidden></div>
<div class="ebox"><div class="ehl"><div class="ehl-in"></div></div><textarea class="etext" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea></div>
<div class="estat"><span class="e-pos"></span><span class="e-info"></span><span style="flex:1"></span><span class="e-eol"></span><span class="e-mod"></span></div>
</div></template>
<div id="appmenu" hidden></div>
<div id="menu" class="ctx"></div>
<script>/* =====================================================================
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
</script></body></html>
"""
PAGE_GZ = gzip.compress(PAGE.encode(), 9)     # dikirim terkompresi (±4× lebih kecil) bila browser mendukung


FONT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "Lexend-VariableFont_wght.ttf")


# Ikon situs, disimpan di sini supaya tetap satu file:
#   - SVG untuk tab browser (tajam di ukuran 16–32 px; garis dibuat tebal khusus ukuran kecil),
#   - PNG 32 px cadangan untuk browser tanpa dukungan ikon SVG,
#   - PNG 180 px untuk ikon layar utama HP (apple-touch-icon / "Tambahkan ke layar utama").
FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><defs><linearGradient id="g" x1=".3" y1="0" x2=".7" y2="1"><stop offset="0" stop-color="#F7B2C1"/><stop offset="1" stop-color="#E86A92"/></linearGradient></defs><rect width="24" height="24" rx="5.5" fill="url(#g)"/><g fill="none" stroke="#1d1729" stroke-width="2.4" stroke-linecap="round"><path d="M6.5 15a5.5 5.5 0 0 1 11 0"/><path d="M3.5 15h17M7.5 19h9M12 4.3v1.9M5.6 7.6l1.3 1.3M18.4 7.6l-1.3 1.3"/></g></svg>"""
FAVICON_32 = base64.b64decode(
    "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")
FAVICON_180 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAYAAAA9zQYyAAAzhElEQVR42u2deYAdVbXuv1U9Jul05qEhEMBAIAaZJ0FGjSAYEBCVIBAioujl6rt6BfE+4/WhPkfUyxTDpIIKInOIDAZBRYYIhBkDZIJ05nQ6SXdnOOv+0VNV7bX2UFXnpIOpP2zD6T5nn127Vv1q7W99i7ANj033z9l/y2aMi6KqJuZSEyhqAnMTEZpKQBMBI4r+TGYGEQHMAFHnv0FgdP1kRuxl5fXUTwAMdP4UXu96pefvu/+g8/VSz+uIvX9yfN2vZhxf9+9r4+v6BXN8SLwOInCJQYQVzLyUougd3spLibCUiJaCsLS0hd9omDLpuW21pqiSH8a3vVjb0X/1caUSTybgowB2qcwHx9aM8B+6z1n365yamMRikd4u/rbyB6ZedwyQ5VcTF2V8/MLXS346Jy4axBdphvnS/hl7g0UA3cvMdw9oHfYoXXTw5nfNgl573+ND6raWJjMwOSJMYqChMos4FVkKj8Sxv1PePxkaY3+YXlTS50jvH/8cKQInPs72PTrHmVyc8UVu3jHU+RLvCIn5agHwAFC6ZwtvnT14yilrtssFve7eOcOrOfovAn0O4NqK3ncCI2XvbwmLXYvE8cWpv6El9FkiZPyajI8LwkUlBn6/95fnSb9TaPgm3bmMa6TzLzYBuIZrSlcMPOsjK7aLBc23zWlor6/6Kpj/D6j80bjvMrFlfEaktUT8PEzcxbxWJu7Gl8T4MkRi1x0lPl9AKwM/bO/o+MmIaae29skFzbe9WNtWv/piAn8dZXiYC2K8VASyMXF8Ijg1MYz4/8ixUI5iZWDiZKTrWiQCXpWBiRMXpef4bO8fG9cKJvp2Q23LdXTWWZv6xILm6Ry1H/DYp0H8LYDGbldMnIh0bmYtKxPDwsZ5mTjOxuWOxBa2l85j151kAYP/a8D8J2+l6dNL22xB86y/N7Zv3XQHmD/YF5jYJMGCmFiNxn2ViQMjZXYmDnp/jzvJHzfVV39i6Fkfasm6VKKsf9h255zdOrZ0PFn4Yu7+st23t57bXO9Td/LXOIYRiEWSVKotzpyx1Fb883pYEtT1ete/OXbOEuPrZeren5DHJ46L5DtEz3iSdwAiSqzV9Pg7hy2NL/428flMjU97huh5PTY+xOerFzuQwrjk+OLPIJDG9+Ga9s1/a7/lvj0qGqE33P3nAyLCQwCGbctIbDAxGMTyXyeZL08k9mHOeF6bPSJdcCTrm0yccfzd5y/2DLEyKpVOHHD+KXPLHqE33PPYqVVEf8m9mAuIxJAicer2DeZUZDYjcWIRmyFWiMCUGBcpkbg3cPpF4p6flIx8ECJxct4skVgaH1FqfKnxkDxflIjElvmKMbv5a2zcKSg1vwQazogea/3lA6eXNUK33f3oZSC6IvfDZGAe12BisIM5i4jE5WTi1FnOms3p60zsyHdL5zH1kwn8tYbzTv5B4RG6/a7HPkwU/b/QxcxKJBYZLxVJVPbkPEycwhcbE5ODicmDiSExMfyZmDmxGPo+E0O9s6bnNzFf0vgAYsb3Ntw866RCI3T7Hx7fC9X8NIMbC2XirpesTKxEuuKZWI80ptbDTJWl/9wY378yEytaGeN86uNr4VJ0WOO0k17LHaFbZz02AjV8r3MxS5GY8jJxKuJlYuL0E6XGxOzMTkjMDoWJOSMTo9xMjDgTk8nEsDMxsjBx/E4HYXzQxtczv4MoKt29+rqHBuWK0HzdMzXtTRvmADhy+2TisDyuFxNXMDtRcSbOme/2YOLYxRh+HpnxwMDNo061qfesEbqjacPPjcVcdiZGgUwMk4nhYGJkyRMLkRh9lYmhjw+hTIxQJk5s86fPX2I8kOYXJ62vaf55pgjdfvfjJzKVHpCvHvsV1rMo8zBx5khn7rfa88TK+PooE1dox87CxL3b9Cqzu5g4RAsjvF4iOmnQ1JNne0dovu22KkbpR+48MQUyp3kFZ2ZiZ3bCZMp0dgLajmKfYWIKisRZmFiZTgsTJ4VdViYm5U6RisTKAFLT2zs/EfMPgpCjvX70p0GYkNh2jd9mwT0pHUpsHsQiHVk2HRKTSCaWGF9SyZokcET6CWW72VwcJk1JF0cas+KBh4yTEV/cSYyCKeRRb8/peSIrlpjpbVI2i+K3dRPzkncs5WeKic1NHmG+Yt8nKZiSNmli46L4RcsTW2fe90mvBc2zZtUBpem5mFjYIYPy9G1lYtKZGB5MDJGJlUiM7ZCJ4/MlMjG2AROzNxPH5wuW9dU7j7H5pdJ3+cY59c4F3bZpwJfBGItYJGYpsqQjMcG8zSM2GNIHayyOxINMSmpoPCgmmdg3EtsiHwIiizQeKPMFYTFo4yGvSGd7QE/eUSHiExLSVXV8CQK23CmgzFeMveXxxS5K0ucrsR6Zdmvd0vol64JunfXYCCK+LH0FF58nNiOxzpwmE6MvM7ElEieZGNY8MefKE9sjcfpi8WZiLU8cwMSAJRJL45Gegbr/HdFlrdf8YaS6oKs3bf02GI0Ge1qYGCoTk4WJpcVDAnOmJzWuse+jTAwLE4NT10YeJiaRieU7RSgTI7GtrWNAOBPHIzG0OxeE4osUGYAAlLgRNdX/LS7ojrsemwDQZ+yRjux5Yko+sElMnL6CVe0EbNoJwVqgTzKxvrjzMzGXkYnTd9bU+SY5D49UjaUrEsOyw2mcb3GHlsDMn1lzzZ27GQuaaevRDK6yMjGnmRg6wylMnM4Tq5HYM/JVgok5gInJuE1KqS4HEyMVmbMyMcrExOxgYvZkYqEMzpgv8RkscYerqq6KTjQWdKmEE3uvYLIzMVFq8NsxE6uRGLrWxMLE7MPEiUjsw5xKJKZtz8ScmYlTz2hI3hmS85U8j+mgw0QnJu9qt91W2147cgUzN0rPH9YKEueOlO31FHJVesfOUwOiaiesO2L+/hZZNSr+2okifETCv4e4w6loecJ3OBO/2DJwcMdIOuusTREAdFSPOJ5LXYs5nSd2MLE1deRgYmRgYi6IiWFlzjQuSEwMCxML81UoE6OyTIzKMTFKrOrDKV293jtfg9atrju+BzkYOC351CowKJnMlygkpXAG3VZMnB5/NiaGhYnZg4nJZGIo2ZMMTEwaE5ODicmTicnBxJSRiWNQbQ+W6bI1Pg0AImYmBiaLD24qE6N8TAwHEyOEiUlkYpSViaEzJ0GudvaKxGFMbKvksTI7hzAx6UzMFiamdErRkldPPaNJWpiud/ooMxNtvGPO4SB+opwqLRsTF6on9mLOECYuhiXd30MYH1nYuBAfkT7NxH5sn04RlqIjIqbS/mIkhsbE7GRilDFPbM1OiJs9yg6nFxOjfExsiXyGd53AolYmNrQyChNTHiaGhYkpKVsIZ2LH+OR9iyji/SMwRifVbNnzspVgYvhoJyDfjs0dOxsTm3lWTm/fwo+JOYCJTb24ZcfOxcTsYGLOw8SwMLEkJNOLQaQdWKQFbdr4khfb4Aig0duOiak8TAwbE8PCnCnHJEuljpknDq+ZhE92wpUntjIxJfCvMkwMTyZmCxOngiHJ85VejwweXU3AYKueOFA7kYjEcOhjweqdQdYmpE6qY3vZ1E6ksjiWk2xsypDjTkHmnWJ5SwseeelFPPvWAgDAgbvvhhMmTMTwxkYzEpM7EqvaCWjaiTi+kbEpJt2xRA0FFKyUNDOUisxWoRdMMxtyZJuU9dj1fqNp4+2PPArCMTY/5Lwun8myHMWfOOEY32st4OPXHDq+hH9yxvG5/JyvnDULNz3+KDq2bEkE+rrqalxwzLH4t0knyi6fFj/n3tdNF9Ee5ixZ3EOtLqL+LqSAZXxiB4AkE+f159bON4j+WA3C6EL0xB4qNjVPDI3xkpsufkwMJQ/ry8QUnieOi9wJ+OnsWbhuzsPig33Hli245pGHQSB8cdKHFX24PF9sclM4E8ORJ1aw0pYgCGPiYsYn5bGJS6MjZh5MGbITbiaGPxOjICamIpiYc+WJ31i2HNc+8jBcx9WPPIQFK1ZkZ2JbBRE5mJjcTMwZmRhB+nA7E6t5dUqVA3aPi2l0RMBgPdLlYWJkZmJoWRMXE7Od9byZGDIT2/Th3eN6+s358D2eefNNnYnV4oJkytDOnLquGOmdu4KYGIbBo88OrMzE1nFJ6xE8OGJGnS0Py6IvRnLx+UQ6pF07rSqtOCMhPE9MjmwAUZCPiE82p/vn60uXei/o15ctdeSJu5jZO0+s+4gYNYA9F4OeVydj88aSJ4aWJ7ZkcyxaHtNbjy0+Lb2PKFGmPDFg5hmtkVhiYuh5WPT+NMvAyM3ErDNxSCSGJRKnKzu6/65tU4f3gl7f1uZgYg5kYm0fgK2pMbEAWTj/oVoYSPOVIRLDc98CDEQ2JiaNieHJxFSOPDEXy8QBNW02FRvDFPJ4HQUzMbvyxHAwMbjvMLFNDqF460U2JmYrE5ObiX1r7YxStMowMTyY2DtPDPO5GKFG3algUhYmhoOJUUYmRhgTy5tY2rg6X4h0JoY1Eqf33m1MTD5MLDGeBxOzwsRgh9bE2Pa2MadcCUPK5koW/2xO+S2L80XKZsj2wsQIZmIVM2RXW0pWfbOrmhiKtgOcuJ25mVjJnsAeibsjpao1QWpRSYxH0m1aYGIii4+IJU8ciBs2KajdXg3BDkV9honh94yWTLmSud4MbVE8QluZmDzzxPHKDnt2wlZJAY+8rJOJkZOJBXyy+XRk5Y1seWJKyKt9VIl9iolBVoxweSlS6hktPr5IZWLS2Di5zaktDisTOyIxhEgcwsRBKjZyMzFreXVLnti71UwmJuacTAyk7btcPh1lZ2KSVYuSGQ9LnoVd5zFSmdjqNaY7JzGnjRz1mkQiRySmbEyMECZWa9hg0RNTQmuCjGtaFQiVnYmlIAOHCU3RTAzLeOTOCmTt99j5M5KZGAITyzt31jw2pBZk6e4Qfio2UKWZ2F7DhjQOJG6zYS1o+hITU8WY2L0vYTg+IVVYLdRMRnJlBwQm5mAmpiKZOE+emHIwsXGtuWsSw1J1fYuJuWAm5hAm9ui5A8U3pvsNIumki5GYtEisMzFnYWJS8sSwROJ4tTM5IksWJmY5TwxVlO8boX12yPooE5MfE5PExHAwMcz1qOvDk6nkyIuJYXMVLZiJS/nyxHq1s6kNkJnYP08MIU88fOBA7wU9cmCjXgPY15mYszJxV6cJTyZma88dU8sT+UdiUv2eRSamMjFxcCQmt3+y498csEM2fvTO3gt6n6adMzExXEwMR55YUFX6+DlLeXYnE0u2bSITOyp1yOEjQj3tKnwjcYF5YnIwsXckpvxM7IzEsI8v9Qxx/D77YFTjIK/ofMz4fTIxMVxM7OHTwV5MTPnyxB7+4smgJvt1kIePSIKhrZFYyxO7VGzQmRjsYGLPShjZBTWEiSE+yHKAg1J6PPU1Nfjvj53pXNBXnP5x1NdUV46JKQMTi2ZDes8dVdMRxMQI9xePrcfI6n3WF/LEwiK0MTEUJrb7iOhMnCVPfNSee+HKT52DQf36Gwu5sV8//M+Uc/H+9+zp7a1XCBOzLxMjnImd2absTGx4KcLu4EXrb5nNler1LDkBpXW/IY5Jcxe8id888Tc8v2gh2jdtxgG77YYzDj4Ux+y9j9WhpxLja2lrw5LVq/DIyy/h+bcXoZqq8N6dxuBD+0zAzsOGobG+n7MvobSRJjoUqY5PdsekOa+/gruf+wfmLlqA/rW1eN+YXTHlkCOw/5hdRMcknz6UAGU+n1n7LCb2Tdb/erZZyWo82KX0vmSpxhWrhf2qibWqbUmv+8P778UNj/9Z/L4fO/gQXH7yqehfX1do9Xq6GnnhqlX4x4I3MX/FCry9ZjWWrmvBsrVrsGL9es8sx0CMGjQYTY2DsNPgIRg3chQO3HUsxg4b7lntnJpfShsjyuezbdMmfOu+u3Hfi8+J45r2/qPxpeMnpd4/fdHb5kmyfzNfN9ebiTeh1euxBZ3fW674SAezVpGAG/78KH74wP3WxbL/rmNxw7TPor6mRuzAmvZk84ks6zvacf/zz+GJ+f/EPxYuwKoNfgs39Bg+YCAOHDsWh+8xDqfsuz/619UW5ue8cVMHPvvrm/DckkXWMXz1Qyfh3MOOVDwATY9Au7deeXyzxYts/a8eYNOHIjQSZ410yZ4cRFB8HXo/YMmq1Zj0g+94LYwDdh2L687/DBrq6zL7iGzduhV/mf9P3PPsXPzp1ZcNn41yH3XV1ThhnwmYvO8BOHLcnp1zEXtgtPmMpH0xNmzuwEW/vhHPLVns9dl/+vf/xIiGgXafj5J+R037iPSMT/DpSPqM+PiIyHeuzgXdR5jYh6Huf/5ZfPW3t3oviIk7j8GN0y7CgLq6oPFt5a2459lnce2jD2PJmjXoC8cuQ4bi4mNPwMkT34coqgqKdOs7OjDtVzfgpaVve3/ej07/JCZNmKib8lSAiV292ZFy+IrU3h027zOLO6aRJ4YjTxyYnXhj2bKgRfDi20tw/sxr0bJxo7yjmNJOcKmE+194DpN/9mN8487b+8xiBoDFa1bjsjtvx2nX/AyzX5zXs+tmzRMzo6WtHVN/OTNoMQPAGyuXq/pwuSOwkicO9BcP6c2OVDYqMs2nbXliFsTojjyxkQqyq+tsffbAjGEDGoIXwkvvvI3zr78OrW1t1v6K8xYtxBlX/wz/edtvsGDlSvTV482VK/CVO36LT/ziKszrxodUf8Xu+VrX1oYLfjUTrzQvDf6cIV1pR4al76PimGT2aPfsfpazD2Vkq9FKMq9DOwHYtR2QHO1d2gkzTzy+aadMi+C15qU4b+a1aNm4wch7Ll+3Dl+9/VZ8asbVeC3Did9Wx8tL38HZN1yLS++8HcvWrTPyxS1t7Tj3pl/gtWXNmd5/QtNOSh9KJY9NUhsOfYezHH0oo0x99qyVE0hapTq2yQ0BkaPnyYG7jsWEnXbOdIJebV6KT8+8rmtRd37O7Bfm4SM//QFmzXse2+tx3wvP4ZSrfoJHXn2p56SvbduAc2+a0YkNGY737TQG+zaN0bUm5Oi546G/hkV/bdOa2HxjqPXmWRyeX0zmP1VfByF7UoSL6OJVq3DG/1yJDZs2ZTpZ40aOwk1TL8SPHpqNO//xDN5Nx8cPOASXHPchTP3VTMxfkW0xN9TW4ffTLsbOQ4Y688S5sxNqtsyyTgyX095x0fqbZ7H89J+/5wW88pM+vTsQ04h0ju+FJYsx7cZfYENHR6aTNqCuLvPf9vWjobYO6zdlnJfaOsw8+3xM3Gnn3D131M2YonruCOsp0rMTXDwTiyotWX/NsFdj7ztmF9x4wWcxoLY204nb0NERbjuwHRzMyL6Ya2pxw9lTE4t5WzMxHL4x6T6U1HrT/eyfJ+76/4lawDJoO1Ltfm1X5qtL38HUG2ZgXXtbNgsBKmYhHTx2Nxy++zgM6d8fg/r1w6D+AzC4Xz8M7t8fQ/sNAAhYvWED1rZtxNq2jWjZsBEtbRuxauMGPPnWm5i7aEExCxopCzfPo7G+HtefPRV7j2oqa564LB2B4/r61pvuZ1VDUSEm9tVOaNqEV5cuxdQbrsO69vZg1yLKsaI/sOd4TNrnvTh+/AQM6t/PqoVJT356nlZvWI85r72KB195EX99858VXdAD6+px4zlTMX5kU2E7diIbO57R5EUqP6Np4+uM0Ln72SnajgAm9ukJbutnN3/5Mpx3w3VYu3FjWRf0hKadcO7hR+K48RMwoK5OLlwNnKd0oFrX1o5HX38Vv37qb3i5+Z2yXqSD+/XHjVMuwLgRI/skE4doQBgAtd54H/tE4vSEVaIHi9SzA5oWAIy3Vq7EOTOv8V7UISd/j+Ej8O/HT8IJe08QtAmxL1wSxpdFC9P1+kOvvIifznkYC1avLPw7De7XH788Zxp2Hz4CRfQ4SZ5v9/ns/PtS1+vm+QTCe7B0Lui8TBwSib3MKrJ3SH1r5Qqcd/2MwpRwowY24uJjTsBpBxyIqigyLY+c88UGNZrMCfUkAcDW0lbc9fyzuPqxP2H5+tZCvtfQ/gNw05QLsPuw4UFMXLmOwG59ePf89gjdwKDWG+7jSkVi9aRJzCk0Mnfrrjt/Lly5AtNuvh7N61osjp9kfSBs7NcPFx51DM4++HDU1dYqbFxcJPZh1k1btuCWp5/AzCf+Yn0Idn2/psZBmPHJ87Db0OGynrqsTCzhY8ZuWIKOvjqxYwdHdbGlnx2M1mlSqi7pImp1OyVzBxEpZ30o5UhDBjR0lconT2z3OFy35L1GjsKMT1+A4d26kYz+yWBHrV1g9XptdTWmHnE0Jr/vAFx468345wpZqNX9/dLft6dbFBFGDGhInUdBOwHN0SnZIYG9e+4oOmdN2yE6d5G1Y3HkzhPnde0UtrlZr95lmypL8AOW8thfuf1WNLe2dDJVd5fRLm2KazEfved43PKZz3cuZqL0HpC5/WtUPZsdUqW8OjtUf5JPR1ygdct5F+L9u4+zfpfu79v5/Tvfjwh4p2UtLr33DneeGLCPL+XybtQAQstjCx0fLA5exp3C4uAVidoJmF2nxEisdWKF7OfMgt80yKIF0Hwd4re7lI/HzMf/jL+9MV84sW6unHLoEbjqk59Gv+oa0xeDHFoFCvOKo5w9RfrV1OKaT5yDM/Y7yPm9pAv50fmv4eYn/6qOR3TIUr3rHL4ncGg74NB2CP7iUPzFI4bDK86xY5dop1BQnz3R5wFy7+n4l1+wYiWufOSPmR6Svn7iKbjsxFN6crhZqtfV8VGBeuLY4okowjdPmoz/OG5Spu/8wzkPYvHqVcm+hMF9KOHpL+72Een1e/bzEZHcCiIrE7ODiTkPE0NlYnj4TyDFegDwjbt/n+nEfu4Dx+HsQ49QPNlMJkZBTJxJTwxTT3z+YUfis0cck+m7f+uP9ylMTOVlYnIwMTlUdopvTFQIE6uONpSJiVVmp3Sb5N7fn/3iPGfhp8bMXzzugylJJMk9PIyOu8UwcXY9ce+/v/CBY3HsuPHB3/+pRW/hT6+/IjAxl5eJ2cLE5PARsfTciQwmpgxMzAITU/p2kGJi8mFii39ybJyl0lb88MEHgk/mXiNH4cdnfMpbv1tOJs6mJ+4dR0QRvj/5TIwfOTp4Hn786EModT04upk4udNgZWI4sieuShifPpSpVG9k6yliZWLITAxfJmYEMidkv2JmzHphnppz1o5hAxowY8pU1FVXl5eJoTExPCIxCSV5qTKkGHP2q6nF1WdO6Smd8j0WrV2NB199Se7RLmZxPJnYK3tiZ2JXH8r0eCKdieHuiiW2ODM92YKZmP367DEzGIyrHn0k6ATWVFVhxpTzMXxAQ3CemEKYGLqfM4Snf9EzTuspkvLN7h7fiIaBuOrMKaipqgqak+ueeKzHyliq+VRrAMvMxC5/cUr5i0fZmRiWp/+40WI4EyciMXTvMxDhwZdfxOI1q4NO3uc/cCz2Gjk6U57YFondet30bVxnYuMOBod/cozZJzbtjGmHHRU0J2+sWoFH33itzzExK16KmqttlBYi+TMxDD9nqJ1Pw5hYZFCS/ZN/8/TfgzUM5x5+VC4m5pxMbPpPQ3wQt+3Ykda1q+v/nH/I+9FYXx80N7fOfcqanZCYGKLfc8aeO64+lCn5gFSDGhWSJ05EYh/mJJGJbS6nUuRb3roOzyxcEHTSvnDM8aivrskVifMyMTyZWOqo4Ozz2PUN+tfU4uL3Hxs0N08ufgvNrescPXc8fDqK8BeHjptk6R0fuZiYfJg4IaRxMLEYiY1m3w6f4s6L4q7n5gadsJ0GDcaZBxwC3+5OfYGJde2ELU/c+QEf3+9g7Nw4OGiO7nt5XsrCgqw9d5DVX5w8/cWNi8bWcyfmy5H231WZGA4mTl0EaiSGzMRQahLTpfMMxh3Phi3o/zjhRERE2fPEQoMc9c5VIBPL2glHnpgZNVVV+LcPHBe8oA01oNZzh+x+00R5mBiqgxclyCA5vkjskZHo9qRF4vRJIv++duzoMOqRl124aiXeXutv07XP6CZM2ue9ufPEfjti7MHElGrfrOT9bdoJ6M7/3eP8yN77Ytzwkd7z9ObqlViwepUfE3NAH0oKZWKIPXfM+UpmSSKdidkjEkPukUEObQc5VHYe2okn33ojKPKcfdBh4vZ1JiaGjYlhYU5KPYhC3ZxIM7FdO2F3/j/7gEOD5uqZxQvCmRihPXf8mDhd9gVLp4fOLlgEj0gcysQI7N2hZwM07cQzgVXSx+y5t0fvjiKYGFYmNrMnFiY2rhJJ2+HqzQ4c5ZCZGtvhixdk77lDvj13/JiYDCNRsva4iZx54kxMjExMHKKd+Mt8/8ro8SNHY0j//o48MSx54jgTIxcTcxYmJoVBu8fj6HQ7emAj3jNshPd8Pb14QXYmLuVlYkufzFT1t+QbE5lMTNuEiUO0E/OXL0Nrh79lwZF7jLPnieHoUwhHdieIiXV9uMrEKS2MmseGnp04arf3eM/Xqo0b8NaalZmZGDYmhouJ5dd9nnF6KlZMEb2dicnGxHB0w4JDT+yxY/fasjCH0KP22LMYJiYfJoaDie199pxMzI7e7Ep24siABd05x80e3c/kO1aIvziUSJzuY+jShxt6aH8mDovEZGFQsZ+dbceu6+2XBGQ36qtrcOAuY4OYGOJtjwRtgsWFlbIysU0fHtu4DcwTHzxmN9R3V+J4HG+va7F3BE5HZGWe7Eyc1AzpfShZ1l8L44rCmZjLwsSsVMJIkW7J2rXeJ2bPkaM67QcCmBhCX8KgPnuk9NkTRPzWSByg+nPliauIgjj6nXVrlTwxsjGxdQfW30uRFS/FHrOIlqvvZBTsq+DrO/HbZ/6OOa+/hnlvL0Lru9QJ9F/laKitw35NY3DCHnvh9IkHWLzrKHcPFtWjkAFqueoPrHnGiY48CUelbD4dKzesx1fu+B3mLl6wYyW8C49Dx4zFdyZNxogBA60+HzafjqxeipHGSFB8OhIMinAmBjMuue2WHYv5XXw8tWQhvjb7bpRKJaulsszE5NFzR6+EiaxM7PDp0JlTZ+LfzX0SL7yzZMdZf5cfc99ZhLtenpeBidmjN7teCRMVkif2zE4wA08vWrjjbP+LHE8vWShk1kL04e6eO+nn7AjeeWJ4RGJKNFKXUmNvZmxis+PY/o43Vq+UNR6ezv/pSAyL839Pn0J/JoZHJGa19q/79WEDBu440/8ix5B+/exMDDcTy93ZoFhNxPsUZmJisu6IkVCTmKXMfsexfR77jBhlZ+KA6nD2qNQhxLUcgUxM0I0KdW0C4xMHHoLaquodZ/tdftRX1+ATEw8KZmLfSCwLy9DtbadEYtKZmEU9McW2cWXtxC6Dh+Abk07eccbf5cfXj56E0QMbg5nYFonTmCKlmqvt1c42JrZ5shkGH4kWXR/b70DsMmQovnbP7wtzpN9x9I1jVMNA/P8Pnor9m8bkY2Kbg5fU/LMbc9f+7PecxIxS7x58qhsWQXPcd+woCk7r3X++tGUtlq9vRcfmzRZHe3sruJXr12Nt20YMrK/DqIZBQhdPSuh1zfFlcNaH1DhH+Bn3nSASb5MktJARG/VIO7DiT/uOWvx8Ll3XgvWbOzCkvj+GDxjg7H6WPt/dR211NZoaGjFiQENFe+5wTCAFok4Hf4aUsrMxMYsWqt3FvGoeG6bLaVPjYIxuHGT2tbM13+Li+trJffe0xQul716x2gS9p03Xv9IFonnGt3P+blVmzx2H3zTsent46sfjjkndHxTJEkobE8PTRZTlGjt2ZE8SKUJNh+32eciiYoNoayU8Q5D2tE3m6nLpiSXVn5M5FW2DND7F5VS3dfPYsYNjfICjZtJ8RlPnC2G+MZFa00YWvTOSVeHiRUGWypNYjZroUBTiU0yKnlistROetsnWs8N0fJLmiS26cKsnm1IDCItHnLYDKxsp+lSvF5QnpgxMnAoyyOUv3uXCKjonkavniexdZ+31rFTCsKUShsgRiQmGwaAtEkONxJKeOFlJI925iBwumUJHXlskTs+vU0/syPuTpRJG9tbLkSf2qA4n1eDTrOFMeCmyFpHTpkbdzklqJHYwMTsicaIlm1IJQ3olDIuND1NagNTjspr3JHv3JKKAniIsCGsUo0u3VgFe3Z0og7eet3YCjjyxR3bC1nMHor84LEycNK/pwU8kW9BBqNSJnCo7XyaGg4k5BxOTpRq7aCZGuh2F8oDnZGJ3pU5fYWJSmZgMF1F7zx0PJnZ6KcK4Y5nj0Zk9SjOxWHPnw8SwRGLINYneTJwob9LYMwsT2/vsMTt6ingysXefPdgjcaFMTGSyuuqP4eddl7hoSPYPsTMxEhctW6vs08GVBOckh/+uFxOXcjIxezIxHEwM2eVUco5PMjEKZ2LxYoPDtTMnE8PFxIZ5UAATM8RqbLI47IMdNZzseIZw+cb0OCdpTExK37i8TJwhErOrUkFlTvY4qTojZ2Niys3EWiRmIRKTEokh+Dln6kNJNiZmmYlZYGKyZcN0L0XTkEnpzkYx5yS7XZV/doIyRGJWmRh+TAx/JkZFmJjzMzEcTIyseWJSJMEWJuaCmNjac8eSxw7wjenScshMTHBEYgsTh0RimyebLxM/s3ghXlj6Ntq2bDaT8dYtR8+D5a08dbvZ+fchH1zA97AOjNCvuhoTR+2Eg5p2CWBiqggT2/L+koNXtVs7YTKgubdu0U6kWoEl379LO+LY208yce/fPzL/FXzzwXt3WCAUdAyqq8d/HX0iTthjr2QePtXKT9XCaNXY0vmMry9V85PWwri1RbTmx79jCFv3uq9C39BOXPPEY7j274/tWIVlOD530JG46OAjM2hNhEUv+rKY5zOt5cmqhYk0JmbBCUhNYXnlieHBnCRkJ0zmfGHpOzsWcxmPa+f+FfOa3/ZmYqM1X5C/uJ2JQ/3FIx8mVs3Ag/LE9nxsiH/y9U/9dceqK/Nx8/NPOZkYFq2J5i8eysRW3xjBXzxS88Rw5IlF7zpXNa/koOObJ+aePPFrK5t3rLgyH/9ctULouQOx505Inlj1m1a8FDnQ1Tby6imSt8+eMxLbq8XT42tpa9ux4sp8rO1oM3Zg4dVzR/EXJ7fWhC2OSTZX2zi+RE4mRvmZmBIXi1vFtteIUTtWXJmPcUNHGOdzWzAxB/rGRE4mRhmZGI4dPMjaidMm7LdjxZX5OH38vl6RuNxM7FsdbvYpFCNxmZkYDu0EZO3Eae/dD+OH74jS5TomDB+Nk/d8rz0SozJMrFeHQ/TLjuyR2MbE9t7YFMDETmaHyew/OOl07DVs5I7VV/AxfuhIfPe4kw2tibUGMCcTs4WJ9Z47StHG6u//hsVqam0HJ0M1LzQm9t5R1N//5rlP4I3VK9Hcug5beKuc/CePZH25DvXzbQMMH6j6LkLRdvp810RVGDWgAeOGjsA5Ew9Sd+zS50OtCidTrx2+nkz7Of3ve/+O1nz/Nyzv2CU1CkiUlju3jjy1ERykPRC/vDY+w0TbX6Ph/z3img5lMSXeJr4jRt5V1ZYJ8dhRk60fyr1j57WDDLPljGgRETBPURAToygmhqwndkg9nb2ng2ra7Co2SH32DOaTumHB1CqIKrbeqmd1fITU4iehGFrXh8NSk6gxMVeQiZMVT/BwtU31YBFqKiNfJobFawxqdsKfiRN6YgiqP9FbD3Jn0biPCFlq7GBWt5NRUxk3M2F9UWhlYARvVSJ7V+r4MahaA1hmJkYAE8MnOwaHfh3xihXArneG/KBo3VGEY0fR6PtnicTwj8QUHIlJkCGzQ6sANWWk6ok99OHg/NXrheSJ4cgTB0VicvqLG30JDX07LH0eySjzisi2U+fp+ij5TxiRmBw9MsiSLdEiMScjMQdH4nStnRLpoPfZM1xYCR76cEu1uMVHBBl27ILzxKCgnjv26nB2+ovD6i8OIXUL6/giNxN7RmKPjqeZmZiLZGLYmRjpSooUE4ttkpNaExsTQ6lJ9GfidEFtsXli+NYkSnliwM7swUxsVsSw1cGr2zmpKCaGBxOTHxOTi4nJEYlJY2LYmdjZi5pyMXGevGwlmBg5mZg0OYQ3E1OiIgiBNZNRUCQmBxPDg4nZ4TedyrLYa9k0xx37HYLIwcQ+2QljMW4jJkYeJqbCmdjdcwfJB11ILd3C7hTxizkKYmI2XR9FJoYPE8POxEaEITOvLLUlFjzZfHS70Gragj3ZKJiJOY+KzZKNsvl0pP1QxN7sTiZGPiZmBxPHggWRQ9tB8S5YoUzMFcoTk4OJHd568TxubiaGLxNzMBOH5om9e7NbfDr8+lA68tjx+SoTE+vFARDnKQJRi5WJSWdiICA7QXp2wsqcNiZO5YHDmTigeh19h4m5gDwxhOwEPBr2WJkY6YsFmZhYy55IDl5I4A23RFziZld2gtS8rD8TI9DnwebT4WZi3x07VJ6JM0diBDIx/JkYoUxMnnliZGLiEH9xJPcJFkRE1JyFiSkHE7PZLENlYoM9JU821n1EsjExcjFx5kgMWyRGIBNDZWJ4MbHjPJKDicmRPbExcYC/eOo8Nkdc4gVZ8sR+fsDCl4SDieFgYk6ZvGiRGHmYGLmYGFm1E3AzcTLSUSYmhhcTs52J2cLEpFSeSOfRM5vDHpUwBDRHRNwsRmKyMzF5MbH/0z/SkYNMQZS7RtHu/N9XmVjzrmPnjh3nY2KgPEzMDm89X1dbdnR6iGfjiFBiNEfM1JwpT2xjYnLkiRPZCZ88bOWYGAEup3mZmCzedVYmhouJY88e3h2By8fEVETPHUunh1gCoTkiKjWLkRg5mFjIUpByJWdjYpSNiRO45PKfQD4m5lxMTJY8MRsRD45KD10L48HEkJkYuZk46fyvudr2DKRUao5KtPU5NRJTqqeI5BwPLRKzX544ExOjMkwMRySGIxJ7MzEJTAxHJObAPDHbIzFreWyfnjtaN7TcTGz6i5fk+QEzqkvcuZZXfftXrxJhPBfkXWcWNsQXH/c8TQOs6mLK6a2nj69MXmw5K1QS8MGWyo7YAkiMz+mEmq1SRxwfLGVUYMWrsJBKmNdG/ewLe3f3WJldHBPDk4nlal7bnYIyRGIuKxOTX57Yl4nJwcROFVv6QUx3/leZmP2d/8vGxGT6TWu+MbHx3IXeHiuYLbEULDt3OhPDi4lJZeLwHTJbdoLKysScM0+saCjYkfd3zlO4PrxwJoaDiWFhYlNwrvrGdK83Zp7ds6CHDlozB8wtUjcllYmRj4kZNmbvy0xsYfZgJlY6GLjy/iTUcKZVbOzIY3vscGo9dwplYtaYGB6dHnrG17Jq+Kq/9SxouuSSDhDN9u0pggL67NG2zBOjiB07V+9zSWTPCaZUsxSAkCfWs02q3hn5duwgWguE99xBQM8dcb4UrU6MBGZPnD59Uxw5wIzZSSZmj+yEZP7hx8ScFqYUGIkp1SPFPxKTaB0bwsTu7ETqGcI5Pp2JqUgmRhYmpnIysay/lhpCMd3Va3jePWml6OH4KtWZmALzxGTvZwdH7w7kyRNzLibuZj0f3a6545mNiSmgZpKLZGJYIrHah5JzMjG8eu7I2NozPq7dXPOAsaCHTT9nCYAZbibmwDyxhYnhiMQoNxM78tiJFBXMGkBfJiZ/JmZL9XoIEyMrE5fcvdn9mVivmYQxX1Cf0SS/6d71WJoxdMZFLcaCBoAt1Zu+CaDdxqDvLibmDEyMcCZmR82kZ/U6CzWTGhODysTECGFidl6UtiIQDy/Fdmyt+b9I9FiJHaMuv3AZwD+15onhZmKqCBMjnInJd8fOUh2el4k9IrEZBQrOE5ODicnU8hTJxHKrcpe/uHSn4J+Ovvbzy9UFDQBR/abvMpdatA6j1t7YcETiQpkY4UycYnsrE5NDV0x2/4k8kdjS0d2s7CCTieFiYvUBXzIDysrEZDCxzdfZ5Soq1CSuq4nwHWP9pv/D0EsvagHwPa3DaGWZmMrDxKR4xaknOTBPLBTAikxMBTBxKU9vdvLPE/c8IPv4iFDCW8+9A6v7i+s1ifjusJ9fss65oAGglXAlGMsyM3HuSGw6EqUjMYlVxWkmdlggGPiRYnavSh3HMwQ5agDLzcTWjsDsz8TKPBKkrISNiSnYS1GomVzQtrHhSmntigt69+lT25kxPTMTGxLJjF2UVCaOXcmuPKxXdoI8aibDmZjKysQoDxPDwcTIy8Ts7aWoCZUi4Fu73zS13XtBA8DwqoUzGHgoeyQO62enNXF0s55P7w5OCogqxMSiJxuFM7GcJ4ZHJLYxMXn4YQhMDEee2MHEIV6KcqUOPTRi5OpfautWXdA0fXqJopozuYR55WFiOCKxu6atcCamPsDEubQT9mxTQt/u8NaDBxMjAxOzxaeDHBJbAubVVPGZNH16yfI79mPV9F+MKW2tepaA4boRfqydBAv62HicYkFP7K3XjV+t/s78yV7UNsf4pFNPufTh6TtKH9ETy4LrbTE+aaESlmyOcMSYn1+yxPZ7keuNhk2/cEkEnswltKl5Ysh5YgQwcS+mILDa2d/lFIqhYCgTF61iKz8TkycTQ9yxs+axC2Bi92pGG0qlk12L2StC90Tqy68/gwm3ART59+5I9RSpUIWHu3dHkqUZlYnEtpfzR7qQHizp/XjH17f03LFXuHieR/tRKpVKZ+107Zfu8PnlyPddh10x7Q4wLpd2yEj1GlOYmFz+zqb+Gq6axCAmhj8Tl4pnYqj6cNP5P5SJUQATQ0q1uWoSRVlA7sUMoHS572IOitDdx8rLbziVwb8koNHGxD3/dn4f7n2azsPEyh1DY2J7c6btgYl9x8cpN9m+wcQexzpQNGX0VV+8L+SPotBPGX7FBXdTKToMjAX2PLFF22HWqOdn4sA8MQsNeYqKxFYmhoOJIbCxyMS+Whiojk7bjIndcXbhVi4dGrqYM0XonsvnspuHdWDLb0H8weKZWP4PWSLxDia29U/07UNZKBO7VuSftiA6a8xVX1yV5c+jrJ/b+N3zVg2fP/BEgK8tnomhM3EpJxP7RmIP77psTIyKM7Eu9PLtQ1kkE1sX88xRy0dPyrqYc0XoBFdfOuODoOgnDEzMkgfVmFgNnO/KPHEFx9cXInHyeBGML4++5pKH875RVMRohn/vsw8Pq1uyXwS+AMxv52ZicvgBkyNPTBa9c1CemPogE3N+JnZE4ootZsJbAM4eNXL1fkUs5sIidPxY/OUf96uvbfg8iL4BxhBb6LQxMQkmMNsfE5e357jMxBkjMXk4JhV0MLAmAq5YsWL1zyfe3lmtXdw1UqZj7aVXD9nMtd8ASl8EqDahuiKl4JGUn+nITZTCDlKvjrgUFLC8v2D7JWsTXH+vjE9aPJnGJ72eHl/6TkdJP2pjfBU6CJvAfFUH13x77DUXrynPR5T5WHvp1UM6uOajBJ4M4MPEaHh354mp8uPre0wcP9Yz8GAV8T1tpZp7yrWQK7agE9M6/bba5RtXH0NEp3IJH42IdtUjcbxJphaJKaFNcEc6EqSYtkiXingaDonZicpHYm38xhcofyhezCjdG0XRPSuWrZpTNFb0mQWdPlq+PHNoR3Vp14hLY0uEXYmxKwO7grArmHYFeDRAUfmYGInKl8owsWV8Vi1MKhLn0GjkPEoAmgEsArCIQIuYS4sQYVG0lRZtqooW5Um75T3+FzTpvE4g2zfEAAAAAElFTkSuQmCC")


def _icon(data, mime):
    resp = Response(data, mimetype=mime)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/fav-icon.svg")
def favicon_svg():
    return _icon(FAVICON_SVG, "image/svg+xml")


@app.get("/fav-icon-32.png")
@app.get("/favicon.ico")
def favicon_32():
    return _icon(FAVICON_32, "image/png")


@app.get("/fav-icon.png")
def favicon_180():
    return _icon(FAVICON_180, "image/png")


@app.get("/font/main.ttf")
def font():
    """Font Lexend (opsional). Letakkan file .ttf di folder yang sama dengan
    nas_web.py; jika tidak ada, browser memakai font cadangan."""
    if not os.path.isfile(FONT_FILE):
        abort(404)
    return send_file(FONT_FILE, mimetype="font/ttf", max_age=86400)


@app.get("/")
def index():
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        resp = Response(PAGE_GZ, mimetype="text/html")
        resp.headers["Content-Encoding"] = "gzip"
    else:
        resp = Response(PAGE, mimetype="text/html")
    resp.headers["Vary"] = "Accept-Encoding"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# ============================================================
if __name__ == "__main__":
    if not WEB_PASS and not load_admin().get("web"):
        sys.exit("NAS_WEB_PASS belum diisi. Contoh: NAS_WEB_PASS=rahasia python3 nas_web.py")
    log_load()
    h = _FlaskLogHandler(logging.WARNING)
    app.logger.addHandler(h)
    logging.getLogger("werkzeug").addHandler(h)
    sys_log("info", f"Web NAS dimulai (port {PORT}{', mode uji coba' if DRY_RUN else ''})")
    if not os.path.isdir(SHARE_ROOT):
        sys_log("warning", f"Folder share tidak ditemukan: {SHARE_ROOT} — SSD belum ter-mount?")
    caps = thumb_caps()
    if not caps["video"]:
        sys_log("info", "ffmpeg belum terpasang: video tidak dibuatkan thumbnail (sudo apt install ffmpeg)")
    if not caps["img"]:
        sys_log("info", "Pillow belum terpasang: gambar tidak dibuatkan thumbnail (sudo apt install python3-pil)")
    threading.Thread(target=history_worker, daemon=True).start()
    threading.Thread(target=fast_worker, daemon=True).start()
    threading.Thread(target=maintenance_worker, daemon=True).start()
    threading.Thread(target=journal_worker, daemon=True).start()
    threading.Thread(target=wifi_apply_blocks, kwargs={"delay": 20}, daemon=True).start()   # pasang ulang blokir Wi-Fi setelah boot
    app.run(host="0.0.0.0", port=PORT, threaded=True)
