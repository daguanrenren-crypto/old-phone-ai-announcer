#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Old-Phone Multi-AI Voice Announcer Server
Turn any spare old phone (even iPhone 5c / iPad 4 running iOS 10.3.3 Safari)
or desktop browser into a dedicated multi-AI voice broadcast station.

Features:
- Multi-AI seat routing with distinct neural TTS voices & fixed opening intros
- Lifecycle events: start | done | decision | alert
- Pre-speech short synthesized chimes (gentle / crisp / urgent 3-beep, NO BGM)
- Per-seat independent mute toggles persisted in settings.json
- Direct MP3 passthrough (multipart upload / base64 / 4KB chunked upload / URL relay)
- Zero third-party web frameworks (Python stdlib + edge-tts)
"""

import argparse
import asyncio
import base64
import collections
import datetime
import email.parser
import email.policy
import io
import ipaddress
import json
import math
import os
import queue
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import edge_tts
except ImportError:
    edge_tts = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(BASE_DIR, "audio_cache")
TOKEN_FILE = os.path.join(BASE_DIR, ".token")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
os.makedirs(AUDIO_DIR, exist_ok=True)

# Weather config (Open-Meteo, free, no API key required; cached 20 min)
WEATHER_CITY = os.environ.get("WEATHER_CITY", "Beijing").strip()
WEATHER_LAT = os.environ.get("WEATHER_LAT", "39.9042").strip()
WEATHER_LON = os.environ.get("WEATHER_LON", "116.4074").strip()
_WEATHER_CACHE = {"ts": 0.0, "data": None}
_WMO_CODES = {
    0: ("晴", "☀"), 1: ("多云", "🌤"), 2: ("多云", "⛅"), 3: ("阴", "☁"),
    45: ("雾", "🌫"), 48: ("雾凇", "🌫"), 51: ("小毛雨", "🌦"), 53: ("毛毛雨", "🌦"),
    55: ("密毛雨", "🌧"), 61: ("小雨", "🌧"), 63: ("中雨", "🌧"), 65: ("大雨", "🌧"),
    71: ("小雪", "🌨"), 73: ("中雪", "🌨"), 75: ("大雪", "❄"), 80: ("阵雨", "🌦"),
    81: ("强阵雨", "🌧"), 95: ("雷阵雨", "⛈"),
}


def fetch_open_meteo_weather():
    now = time.time()
    if _WEATHER_CACHE["data"] and now - _WEATHER_CACHE["ts"] < 1200:
        return _WEATHER_CACHE["data"]
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={urllib.parse.quote(WEATHER_LAT)}&longitude={urllib.parse.quote(WEATHER_LON)}"
        f"&current=temperature_2m,relative_humidity_2m,weather_code"
        f"&daily=temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=1"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AI-Announcer/2.3"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        cur = raw.get("current") or {}
        daily = raw.get("daily") or {}
        code = int(cur.get("weather_code", 0) or 0)
        desc, icon = _WMO_CODES.get(code, ("多云", "⛅"))
        tmax = (daily.get("temperature_2m_max") or [cur.get("temperature_2m", 0)])[0]
        tmin = (daily.get("temperature_2m_min") or [cur.get("temperature_2m", 0)])[0]
        data = {
            "ok": True,
            "city": WEATHER_CITY,
            "temp": round(float(cur.get("temperature_2m", 0))),
            "humidity": int(cur.get("relative_humidity_2m", 0) or 0),
            "desc": desc,
            "icon": icon,
            "tmin": round(float(tmin)),
            "tmax": round(float(tmax)),
            "updated": datetime.datetime.now().strftime("%H:%M"),
        }
        _WEATHER_CACHE["ts"] = now
        _WEATHER_CACHE["data"] = data
        return data
    except Exception:
        return _WEATHER_CACHE["data"] or {"ok": False}


# Quiet hours (24h format): default 02:00 - 06:00 (urgent alerts still bypass)
QUIET_START_HOUR = int(os.environ.get("QUIET_START_HOUR", "2"))
QUIET_END_HOUR = int(os.environ.get("QUIET_END_HOUR", "6"))
MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_JSON_BYTES = 20 * 1024 * 1024    # 20 MB
MAX_CONTROL_JSON_BYTES = 512 * 1024  # 512 KB
MAX_CHUNK_UPLOADS = 20
MAX_CHUNKS_PER_UPLOAD = 256


def validate_safe_http_url(url):
    """Block file://, non-HTTP(S), and private/loopback/link-local SSRF targets."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Blocked URL scheme: {parsed.scheme}")
    host = parsed.hostname
    if not host:
        raise ValueError("Missing hostname")
    if host.lower() in ("localhost", "localhost.localdomain"):
        raise ValueError("Blocked loopback hostname")
    infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    if not infos:
        raise ValueError("Unable to resolve host")
    for info in infos:
        ip_obj = ipaddress.ip_address(info[4][0])
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError(f"Blocked non-public IP: {ip_obj}")
    return parsed.geturl()


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        validate_safe_http_url(abs_url)
        return super().redirect_request(req, fp, code, msg, headers, abs_url)

# Customizable AI seats: distinct voices + fixed intros per event
SEATS = {
    "muse": {
        "label": "Muse",
        "voice": "zh-CN-XiaoxiaoNeural",
        "rate": "+6%",
        "intros": {
            "start": "Muse 开始处理：",
            "done": "Muse 汇报完成：",
            "decision": "Muse 请求拍板：",
            "default": "Muse 来报：",
        },
    },
    "agent": {
        "label": "Agent",
        "voice": "zh-CN-YunxiNeural",
        "rate": "+6%",
        "intros": {
            "start": "本地代理开工了：",
            "done": "本地代理干完了：",
            "decision": "本地代理请求确认：",
            "default": "本地代理来报：",
        },
    },
    "gemini": {
        "label": "Gemini",
        "voice": "zh-CN-XiaoyiNeural",
        "rate": "+6%",
        "intros": {
            "start": "Gemini 开始执行：",
            "done": "Gemini 汇报完成：",
            "decision": "Gemini 请求确认：",
            "default": "Gemini 来报：",
        },
    },
    "gpt": {
        "label": "GPT",
        "voice": "zh-CN-YunjianNeural",
        "rate": "+4%",
        "intros": {
            "start": "GPT 开始思考：",
            "done": "GPT 给出结论：",
            "decision": "GPT 请求确认：",
            "default": "GPT 来报：",
        },
    },
    "other": {
        "label": "系统",
        "voice": "zh-CN-XiaoxiaoNeural",
        "rate": "+8%",
        "intros": {
            "start": "系统任务启动：",
            "done": "系统任务完成：",
            "decision": "系统请求确认：",
            "default": "系统通知：",
        },
    },
}


def resolve_seat_key(source):
    s = (source or "").strip().lower()
    if "muse" in s or "claude" in s:
        return "muse"
    if "agent" in s or "agy" in s or "antigravity" in s or "本地" in s:
        return "agent"
    if "gemini" in s:
        return "gemini"
    if "gpt" in s or "openai" in s:
        return "gpt"
    return "other"


def normalize_event(event_raw):
    e = (event_raw or "").strip().lower()
    if e in ("start", "started", "begin", "开始"):
        return "start"
    if e in ("done", "complete", "completed", "finish", "finished", "完成"):
        return "done"
    if e in ("decision", "approve", "approval", "confirm", "ask", "拍板", "待拍板"):
        return "decision"
    if e in ("alert", "urgent", "error", "告警", "紧急"):
        return "alert"
    return "done"


def load_or_create_token():
    env_tok = os.environ.get("ANNOUNCE_TOKEN", "").strip()
    if env_tok:
        return env_tok
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            tok = f.read().strip()
            if tok:
                return tok
    tok = "ai_" + secrets.token_urlsafe(18)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except Exception:
        pass
    return tok


def get_lan_ip():
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def make_silence_wav():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    return buf.getvalue()


def _synth_tones_wav(notes, volume=0.45, sr=22050):
    frames = bytearray()
    for freq, dur, decay in notes:
        total = int(sr * dur)
        for i in range(total):
            if freq <= 0:
                val = 0
            else:
                t = float(i) / sr
                attack = min(1.0, t / 0.008)
                env = attack * math.exp(-t * decay)
                sample = (
                    math.sin(2.0 * math.pi * freq * t) * 0.85
                    + math.sin(2.0 * math.pi * freq * 2.0 * t) * 0.15
                ) * env * volume
                val = int(max(-1.0, min(1.0, sample)) * 32767)
            frames.extend(struct.pack("<h", val))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


SILENCE_WAV = make_silence_wav()
CHIME_START_WAV = _synth_tones_wav([(587.33, 0.18, 12.0), (0, 0.04, 1.0)], volume=0.38)
CHIME_NORMAL_WAV = _synth_tones_wav([(659.25, 0.10, 10.0), (880.00, 0.17, 9.0), (0, 0.04, 1.0)], volume=0.44)
CHIME_URGENT_WAV = _synth_tones_wav([
    (880.00, 0.085, 7.0), (0, 0.045, 1.0),
    (880.00, 0.085, 7.0), (0, 0.045, 1.0),
    (1174.66, 0.18, 6.0), (0, 0.05, 1.0),
], volume=0.56)


def clean_speech_text(text):
    text = str(text or "").strip()
    text = re.sub(r"```[\s\S]*?```", "，详情请看屏幕。", text)
    text = re.sub(r"[`*_#>~|]", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "链接", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:420]


def decode_audio_base64(b64_str):
    s = str(b64_str or "").strip()
    if not s:
        return None
    if "," in s[:80] and s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s)
        return raw if len(raw) > 200 else None
    except Exception:
        return None


def parse_multipart_form(content_type, raw_body):
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_bytes + raw_body)
    fields = {}
    audio_bytes = None
    if msg.is_multipart():
        for part in msg.iter_parts():
            disp = part.get_content_disposition()
            if disp != "form-data":
                continue
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if filename or name in ("audio", "file", "mp3"):
                if len(payload) > 200:
                    audio_bytes = payload
            elif name:
                fields[name] = payload.decode("utf-8", errors="replace").strip()
    return fields, audio_bytes


def is_quiet_hour():
    if QUIET_START_HOUR == QUIET_END_HOUR:
        return False
    hour = datetime.datetime.now().hour
    if QUIET_START_HOUR < QUIET_END_HOUR:
        return QUIET_START_HOUR <= hour < QUIET_END_HOUR
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


class AnnouncerHub:
    def __init__(self, token):
        self.token = token
        self.boot_id = secrets.token_hex(6)
        self.lock = threading.Lock()
        self.next_id = 0
        self.next_ready_seq = 0
        self.messages = collections.deque(maxlen=50)
        self.job_queue = queue.Queue()
        self.quiet_mode_enabled = True
        self.muted = False
        self.muted_seats = {k: False for k in SEATS}
        self.clients = {}
        self.chunk_uploads = {}
        self._load_settings()
        self._ensure_monotonic_next_id()
        threading.Thread(target=self._tts_worker, daemon=True).start()

    def _ensure_monotonic_next_id(self):
        max_id = self.next_id
        try:
            for fname in os.listdir(AUDIO_DIR):
                m = re.match(r"msg_(\d+)\.mp3$", fname)
                if m:
                    max_id = max(max_id, int(m.group(1)))
        except Exception:
            pass
        self.next_id = max_id
        self.next_ready_seq = max(self.next_ready_seq, max_id)

    def _load_settings(self):
        if not os.path.exists(SETTINGS_FILE):
            return
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.next_id = max(self.next_id, int(data.get("next_id", 0) or 0))
            self.next_ready_seq = max(self.next_ready_seq, int(data.get("next_ready_seq", 0) or 0))
            self.muted = bool(data.get("muted", False))
            self.quiet_mode_enabled = bool(data.get("quiet_mode_enabled", True))
            ms = data.get("muted_seats") or {}
            for k in self.muted_seats:
                if k in ms:
                    self.muted_seats[k] = bool(ms[k])
        except Exception:
            pass

    def _save_settings(self):
        tmp_path = SETTINGS_FILE + ".tmp"
        try:
            data = {
                "next_id": self.next_id,
                "next_ready_seq": self.next_ready_seq,
                "muted": self.muted,
                "quiet_mode_enabled": self.quiet_mode_enabled,
                "muted_seats": self.muted_seats,
            }
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, SETTINGS_FILE)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass

    def record_client_poll(self, ip, since_id, unlocked, ui_ver, ua):
        now = time.time()
        with self.lock:
            self.clients[ip] = {
                "ip": ip,
                "last_seen_ts": now,
                "last_seen": datetime.datetime.now().strftime("%H:%M:%S"),
                "since": since_id,
                "unlocked": unlocked,
                "ui": ui_ver or "unknown",
                "ua": (ua or "")[:80],
            }

    def get_clients_summary(self):
        now = time.time()
        out = []
        with self.lock:
            for ip, info in self.clients.items():
                age = round(now - info["last_seen_ts"], 1)
                out.append({
                    "ip": ip,
                    "online": age <= 6.0,
                    "ago_sec": age,
                    "last_seen": info["last_seen"],
                    "since": info["since"],
                    "unlocked": info["unlocked"],
                    "ui": info["ui"],
                })
        return out

    def add_audio_chunk(self, upload_id, seq, data_b64):
        uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(upload_id or ""))[:48]
        chunk_str = str(data_b64 or "").strip()
        if not uid or not chunk_str or len(chunk_str) > 262144:
            return None
        try:
            seq_num = int(seq)
        except (TypeError, ValueError):
            return None
        now = time.time()
        with self.lock:
            stale = [k for k, v in self.chunk_uploads.items() if now - v["ts"] > 600]
            for k in stale:
                del self.chunk_uploads[k]
            if uid not in self.chunk_uploads and len(self.chunk_uploads) >= MAX_CHUNK_UPLOADS:
                return None
            slot = self.chunk_uploads.setdefault(uid, {"chunks": {}, "ts": now})
            if len(slot["chunks"]) >= MAX_CHUNKS_PER_UPLOAD and seq_num not in slot["chunks"]:
                return None
            slot["chunks"][seq_num] = chunk_str
            slot["ts"] = now
            return {"upload_id": uid, "received_chunks": len(slot["chunks"])}

    def pop_assembled_audio(self, upload_id):
        uid = re.sub(r"[^a-zA-Z0-9_-]", "", str(upload_id or ""))[:48]
        if not uid:
            return None
        with self.lock:
            slot = self.chunk_uploads.pop(uid, None)
        if not slot or not slot["chunks"]:
            return None
        ordered = [slot["chunks"][k] for k in sorted(slot["chunks"].keys())]
        assembled = decode_audio_base64("".join(ordered))
        if assembled:
            return assembled
        try:
            parts = [base64.b64decode(c) for c in ordered]
            raw = b"".join(parts)
            return raw if len(raw) > 200 else None
        except Exception:
            return None

    def toggle_seat_mute(self, seat_key):
        with self.lock:
            if seat_key not in self.muted_seats:
                seat_key = resolve_seat_key(seat_key)
            self.muted_seats[seat_key] = not self.muted_seats[seat_key]
            self._save_settings()
            return seat_key, self.muted_seats[seat_key]

    def _build_speech_text(self, seat_key, source_display, event, speech_body, add_prefix):
        if not add_prefix:
            return speech_body
        seat_cfg = SEATS.get(seat_key, SEATS["other"])
        intro = seat_cfg["intros"].get(event) or seat_cfg["intros"]["default"]
        if seat_key == "other" and source_display and source_display not in ("系统", ""):
            if event == "start":
                intro = f"{source_display}开始处理："
            elif event == "decision":
                intro = f"{source_display}请求确认："
            else:
                intro = f"{source_display}来报："
        label_check = seat_cfg["label"] if seat_key != "other" else source_display
        if label_check and label_check.lower() in speech_body[:14].lower():
            return speech_body
        return f"{intro}{speech_body}"

    def _pick_chime_url(self, event, priority):
        if priority == "urgent" or event in ("decision", "alert"):
            return "/audio/chime_urgent.wav"
        if event == "start":
            return "/audio/chime_start.wav"
        return "/audio/chime_normal.wav"

    def enqueue(
        self,
        source,
        title,
        text,
        event="done",
        priority="normal",
        voice="",
        add_prefix=True,
        audio_bytes=None,
        remote_audio_url="",
    ):
        seat_key = resolve_seat_key(source)
        seat_cfg = SEATS[seat_key]
        source_display = (source or seat_cfg["label"]).strip()[:24]
        event_norm = normalize_event(event)
        title = (title or "").strip()[:60]
        raw_text = str(text or "").strip()
        remote_audio_url = str(remote_audio_url or "").strip()

        if not raw_text and not audio_bytes and not remote_audio_url:
            return None
        if not raw_text:
            raw_text = f"（{source_display}语音播报）"

        prio_str = str(priority or "normal").strip().lower()
        if prio_str == "urgent" or event_norm == "alert":
            prio = "urgent"
        elif prio_str == "high" or event_norm == "decision":
            prio = "high"
        else:
            prio = "normal"

        speech_body = clean_speech_text(raw_text)
        speech_text = self._build_speech_text(seat_key, source_display, event_norm, speech_body, add_prefix)
        voice_name = voice.strip() if voice else seat_cfg["voice"]
        voice_rate = "+10%" if prio == "urgent" else seat_cfg["rate"]
        chime_url = self._pick_chime_url(event_norm, prio)
        now_str = datetime.datetime.now().strftime("%H:%M:%S")

        with self.lock:
            self.next_id += 1
            msg_id = self.next_id
            self._save_settings()

        if audio_bytes:
            mp3_name = f"msg_{msg_id}.mp3"
            mp3_path = os.path.join(AUDIO_DIR, mp3_name)
            with open(mp3_path, "wb") as f:
                f.write(audio_bytes)
            with self.lock:
                self.next_ready_seq += 1
                ready_seq = self.next_ready_seq
                self._save_settings()
                item = {
                    "id": msg_id,
                    "ready_seq": ready_seq,
                    "seat_key": seat_key,
                    "source": source_display,
                    "event": event_norm,
                    "title": title,
                    "text": raw_text[:600],
                    "speech_text": speech_text,
                    "priority": prio,
                    "voice": "自带原声",
                    "rate": "1.0",
                    "audio_mode": "uploaded",
                    "remote_audio_url": "",
                    "chime_url": chime_url,
                    "time": now_str,
                    "ts": time.time(),
                    "status": "ready",
                    "audio_url": f"/audio/{mp3_name}",
                }
                self.messages.append(item)
            self._cleanup_audio(msg_id)
            print(f"[Audio] #{msg_id} (seq={ready_seq}, {source_display}/{event_norm}) direct MP3 ({len(audio_bytes)}B)", flush=True)
            return item

        audio_mode = "downloaded" if remote_audio_url else "tts"
        item = {
            "id": msg_id,
            "ready_seq": 0,
            "seat_key": seat_key,
            "source": source_display,
            "event": event_norm,
            "title": title,
            "text": raw_text[:600],
            "speech_text": speech_text,
            "priority": prio,
            "voice": "自带原声(URL)" if remote_audio_url else voice_name,
            "rate": voice_rate,
            "audio_mode": audio_mode,
            "remote_audio_url": remote_audio_url,
            "chime_url": chime_url,
            "time": now_str,
            "ts": time.time(),
            "status": "synthesizing",
            "audio_url": "",
        }
        with self.lock:
            self.messages.append(item)

        self.job_queue.put(msg_id)
        return item

    def _find_msg(self, msg_id):
        for m in self.messages:
            if m["id"] == msg_id:
                return m
        return None

    def _download_audio_url(self, url, mp3_path):
        try:
            safe_url = validate_safe_http_url(url)
            opener = urllib.request.build_opener(SafeRedirectHandler())
            req = urllib.request.Request(safe_url, headers={"User-Agent": "AI-Announcer/2.2"})
            with opener.open(req, timeout=20) as resp:
                data = resp.read(MAX_UPLOAD_BYTES + 1)
                if len(data) > MAX_UPLOAD_BYTES or len(data) <= 200:
                    return False
                with open(mp3_path, "wb") as f:
                    f.write(data)
                return True
        except Exception as e:
            print(f"[Audio-URL] Blocked or download failed: {e}", flush=True)
            return False

    def _tts_worker(self):
        while True:
            msg_id = self.job_queue.get()
            try:
                with self.lock:
                    msg = self._find_msg(msg_id)
                    if not msg:
                        continue
                    speech_text = msg["speech_text"]
                    voice_name = msg["voice"]
                    voice_rate = msg["rate"]
                    remote_url = msg.get("remote_audio_url", "")
                    seat_key = msg["seat_key"]

                mp3_name = f"msg_{msg_id}.mp3"
                mp3_path = os.path.join(AUDIO_DIR, mp3_name)
                t0 = time.time()
                ok = False
                final_mode = "tts"

                if remote_url:
                    ok = self._download_audio_url(remote_url, mp3_path)
                    if ok:
                        final_mode = "downloaded"
                        print(f"[Audio-URL] #{msg_id} downloaded ({time.time() - t0:.2f}s)", flush=True)
                    else:
                        voice_name = SEATS[seat_key]["voice"]
                        voice_rate = SEATS[seat_key]["rate"]

                if not ok:
                    ok = self._synthesize(speech_text, voice_name, voice_rate, mp3_path)
                    final_mode = "tts"
                    print(f"[TTS] #{msg_id} ({voice_name}) ok={ok} ({time.time() - t0:.2f}s)", flush=True)

                with self.lock:
                    msg = self._find_msg(msg_id)
                    if msg:
                        self.next_ready_seq += 1
                        msg["ready_seq"] = self.next_ready_seq
                        msg["audio_mode"] = final_mode
                        if ok:
                            msg["status"] = "ready"
                            msg["audio_url"] = f"/audio/{mp3_name}"
                        else:
                            msg["status"] = "failed"
                        self._save_settings()
                self._cleanup_audio(msg_id)
            except Exception as e:
                print(f"[TTS-Worker] Error on #{msg_id}: {e}", flush=True)
            finally:
                self.job_queue.task_done()

    def _synthesize(self, text, voice_name, rate, mp3_path):
        if edge_tts is not None:
            try:
                async def _run():
                    comm = edge_tts.Communicate(text, voice_name, rate=rate)
                    await comm.save(mp3_path)

                asyncio.run(_run())
                if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 400:
                    return True
            except Exception as e:
                print(f"[TTS] Edge-TTS failed ({e}), trying offline fallback...", flush=True)

        # Offline fallback on macOS (`say` + `ffmpeg`)
        say_bin = shutil.which("say")
        ffmpeg_bin = shutil.which("ffmpeg")
        if say_bin and ffmpeg_bin:
            aiff_path = mp3_path + ".aiff"
            try:
                subprocess.run([say_bin, "-v", "Ting-Ting", "-o", aiff_path, text], check=True, timeout=20)
                subprocess.run(
                    [ffmpeg_bin, "-y", "-i", aiff_path, "-b:a", "96k", mp3_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    timeout=20,
                )
                return os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 200
            except Exception as e:
                print(f"[TTS] Fallback say failed: {e}", flush=True)
            finally:
                try:
                    if os.path.exists(aiff_path):
                        os.remove(aiff_path)
                except Exception:
                    pass
        return False

    def _cleanup_audio(self, current_id):
        try:
            for fname in os.listdir(AUDIO_DIR):
                m = re.match(r"msg_(\d+)\.mp3$", fname)
                if m and int(m.group(1)) < current_id - 40:
                    os.remove(os.path.join(AUDIO_DIR, fname))
        except Exception:
            pass

    def get_state(self, since_seq=0):
        with self.lock:
            all_msgs = list(self.messages)
            new_ready = sorted(
                [m for m in all_msgs if m.get("ready_seq", 0) > since_seq and m["status"] in ("ready", "failed")],
                key=lambda x: x.get("ready_seq", 0),
            )
            recent = list(reversed(all_msgs[-15:]))
            quiet_now = self.quiet_mode_enabled and is_quiet_hour()
            return {
                "boot_id": self.boot_id,
                "latest_id": self.next_id,
                "latest_ready_id": self.next_ready_seq,
                "latest_ready_seq": self.next_ready_seq,
                "muted": self.muted,
                "muted_seats": dict(self.muted_seats),
                "quiet_mode_enabled": self.quiet_mode_enabled,
                "quiet_now": quiet_now,
                "server_time": datetime.datetime.now().strftime("%H:%M"),
                "new_messages": new_ready,
                "recent": recent,
            }


HUB = None


class AnnouncerHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        if args and "/api/poll" in str(args[0]):
            return
        sys.stderr.write(f"[HTTP] {self.address_string()} - {format % args}\n")

    def _send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_audio_bytes(self, data, content_type, cache="no-store"):
        total = len(data)
        range_hdr = (self.headers.get("Range") or "").strip()
        if range_hdr.startswith("bytes="):
            try:
                spec = range_hdr[6:].split(",", 1)[0].strip()
                start_s, end_s = spec.split("-", 1)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else total - 1
                start = max(0, min(start, total - 1))
                end = max(start, min(end, total - 1))
                chunk = data[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Cache-Control", cache)
                self.end_headers()
                self.wfile.write(chunk)
                return
            except Exception:
                pass
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(total))
        self.end_headers()
        self.wfile.write(data)

    def _send_wav(self, wav_bytes, cache="max-age=3600"):
        self._send_audio_bytes(wav_bytes, "audio/wav", cache=cache)

    def _read_json(self, max_bytes=MAX_CONTROL_JSON_BYTES):
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return {}
        if length <= 0 or length > max_bytes:
            return {}
        raw = self.rfile.read(length)
        try:
            val = json.loads(raw.decode("utf-8"))
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}

    def _read_announce_payload(self):
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            return {}, None, "Invalid Content-Length"
        if length <= 0:
            return {}, None, None
        if length > MAX_JSON_BYTES:
            return {}, None, "Payload too large (max 20MB)"
        raw = self.rfile.read(length)
        ctype = (self.headers.get("Content-Type") or "").strip()

        if "multipart/form-data" in ctype.lower():
            fields, audio_bytes = parse_multipart_form(ctype, raw)
            return fields, audio_bytes, None

        try:
            body = json.loads(raw.decode("utf-8"))
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        audio_bytes = decode_audio_base64(body.get("audio_base64") or body.get("audio_b64"))
        return body, audio_bytes, None

    def _is_authorized_for_announce(self, body):
        client_ip = self.client_address[0]
        forwarded = (self.headers.get("X-Forwarded-For") or self.headers.get("CF-Connecting-IP") or "").strip()
        if client_ip in ("127.0.0.1", "::1") and not forwarded:
            return True
        auth = (self.headers.get("Authorization") or "").strip()
        bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        x_tok = (self.headers.get("X-Token") or "").strip()
        body_tok = str(body.get("token") or "").strip()
        provided = bearer or x_tok or body_tok
        return bool(provided) and secrets.compare_digest(provided, HUB.token)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            with open(os.path.join(BASE_DIR, "index.html"), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path in ("/ipad", "/ipad.html"):
            with open(os.path.join(BASE_DIR, "ipad.html"), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/weather":
            self._send_json(fetch_open_meteo_weather())
            return

        if path == "/api/health":
            self._send_json({
                "ok": True,
                "version": "2.3",
                "boot_id": HUB.boot_id,
                "latest_id": HUB.next_id,
                "latest_ready_seq": HUB.next_ready_seq,
                "edge_tts": edge_tts is not None,
                "muted_seats": HUB.muted_seats,
                "clients": HUB.get_clients_summary(),
            })
            return

        if path == "/api/poll":
            since_str = (qs.get("since") or ["0"])[0]
            try:
                since_seq = int(since_str)
            except ValueError:
                since_seq = 0
            unlocked_q = (qs.get("unlocked") or [""])[0]
            ui_q = (qs.get("ui") or [""])[0]
            HUB.record_client_poll(
                ip=self.client_address[0],
                since_id=since_seq,
                unlocked=(unlocked_q == "1") if unlocked_q else None,
                ui_ver=ui_q,
                ua=self.headers.get("User-Agent", ""),
            )
            self._send_json(HUB.get_state(since_seq=since_seq))
            return

        if path == "/audio/silence.wav":
            self._send_wav(SILENCE_WAV, cache="no-store")
            return
        if path == "/audio/chime_start.wav":
            self._send_wav(CHIME_START_WAV)
            return
        if path in ("/audio/chime_normal.wav", "/audio/chime.wav"):
            self._send_wav(CHIME_NORMAL_WAV)
            return
        if path == "/audio/chime_urgent.wav":
            self._send_wav(CHIME_URGENT_WAV)
            return

        if path.startswith("/audio/"):
            fname = os.path.basename(path)
            fpath = os.path.join(AUDIO_DIR, fname)
            if fname.endswith(".mp3") and os.path.exists(fpath):
                with open(fpath, "rb") as f:
                    data = f.read()
                self._send_audio_bytes(data, "audio/mpeg", cache="no-store")
                return

        self.send_error(404, "Not Found")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path

        if path == "/api/audio_chunk":
            body = self._read_json()
            if not self._is_authorized_for_announce(body):
                self._send_json({"ok": False, "error": "Unauthorized"}, 401)
                return
            res = HUB.add_audio_chunk(
                upload_id=body.get("upload_id", ""),
                seq=body.get("seq", 0),
                data_b64=body.get("data", ""),
            )
            if not res:
                self._send_json({"ok": False, "error": "upload_id and data are required"}, 400)
                return
            self._send_json({"ok": True, **res})
            return

        if path == "/api/announce":
            body, audio_bytes, read_err = self._read_announce_payload()
            if read_err:
                self._send_json({"ok": False, "error": read_err}, 413)
                return
            if not self._is_authorized_for_announce(body):
                self._send_json({"ok": False, "error": "Unauthorized: invalid or missing token"}, 401)
                return
            if not audio_bytes and body.get("upload_id"):
                audio_bytes = HUB.pop_assembled_audio(body.get("upload_id"))
            prefix_raw = body.get("prefix", True)
            add_prefix = str(prefix_raw).lower() not in ("false", "0", "no")
            item = HUB.enqueue(
                source=body.get("source", "系统"),
                title=body.get("title", ""),
                text=body.get("text", ""),
                event=body.get("event", "done"),
                priority=body.get("priority", "normal"),
                voice=body.get("voice", ""),
                add_prefix=add_prefix,
                audio_bytes=audio_bytes,
                remote_audio_url=body.get("audio_url", ""),
            )
            if not item:
                self._send_json({"ok": False, "error": "text or audio is required"}, 400)
                return
            self._send_json({
                "ok": True,
                "id": item["id"],
                "seat_key": item["seat_key"],
                "source": item["source"],
                "event": item["event"],
                "priority": item["priority"],
                "voice": item["voice"],
                "audio_mode": item["audio_mode"],
                "chime_url": item["chime_url"],
                "speech_text": item["speech_text"],
            })
            return

        if path == "/api/test":
            body = self._read_json()
            ev = body.get("event", "decision")
            item = HUB.enqueue(
                source="Agent",
                title="播报台测试",
                text="旧手机多 AI 语音播报台已就绪，短提示音、固定开场白和按席位静音均正常工作。",
                event=ev,
                priority="urgent" if ev == "decision" else "normal",
            )
            self._send_json({"ok": True, "id": item["id"]})
            return

        if path == "/api/toggle_mute":
            with HUB.lock:
                HUB.muted = not HUB.muted
                HUB._save_settings()
                muted = HUB.muted
            self._send_json({"ok": True, "muted": muted})
            return

        if path == "/api/toggle_quiet":
            with HUB.lock:
                HUB.quiet_mode_enabled = not HUB.quiet_mode_enabled
                HUB._save_settings()
                enabled = HUB.quiet_mode_enabled
            self._send_json({"ok": True, "quiet_mode_enabled": enabled})
            return

        if path == "/api/toggle_seat_mute":
            body = self._read_json()
            seat_key = body.get("seat") or body.get("seat_key") or ""
            key, is_muted = HUB.toggle_seat_mute(seat_key)
            self._send_json({"ok": True, "seat": key, "muted": is_muted, "muted_seats": HUB.muted_seats})
            return

        self.send_error(404, "Not Found")


def main():
    global HUB
    parser = argparse.ArgumentParser(description="Old-Phone Multi-AI Voice Announcer Server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ANNOUNCE_PORT", "8788")))
    args = parser.parse_args()

    token = load_or_create_token()
    HUB = AnnouncerHub(token=token)
    lan_ip = get_lan_ip()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), AnnouncerHandler)
    print("=" * 60, flush=True)
    print(" Multi-AI Voice Announcer is LIVE!", flush=True)
    print(f" Open on old phone : http://{lan_ip}:{args.port}", flush=True)
    print(f" Local API         : http://127.0.0.1:{args.port}/api/announce", flush=True)
    print(f" Token file        : {TOKEN_FILE}", flush=True)
    print("=" * 60, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...", flush=True)


if __name__ == "__main__":
    main()
