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
PAGE = r"""__NAS_PAGE__"""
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
    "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")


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
