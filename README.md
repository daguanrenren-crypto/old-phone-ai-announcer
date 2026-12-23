# Old-Phone Multi-AI Voice Announcer

<p align="center">
  <b>English</b> | <a href="README.zh-CN.md">简体中文</a>
</p>

**Turn any spare old phone or tablet (even an iPhone 5c / iPad 4 on iOS 10.3.3 Safari) into a dedicated multi-AI voice broadcast station.**

When you run multiple AI agents at once (Muse, Claude, local coding agents, Gemini, GPT, or cron scripts), stop switching tabs to check progress. Your agents announce **task start**, **completion**, and **decisions needed** straight through a spare device on your desk — with distinct voices per AI, FIFO queuing, and zero dropped messages.

<p align="center">
  <img src="assets/preview.png" alt="iPhone 5c Live Preview" width="320" />
</p>

```text
[Muse / Claude]  ──┐
[Local Agent]    ──┼── POST /api/announce ──► [Lightweight Python Hub]
[Gemini / GPT]   ──┤   (Text or Direct MP3)     │  Per-seat Edge-TTS + In-memory Chimes
[Cron / Alerts]  ──┘                            ▼
                                    Wi-Fi Polling + FIFO Queue
                                                ▼
                      [Any Old Phone / iPhone 5c (iOS 10 ES5) / iPad / Browser]
                      Large Subtitles · Per-Seat Mute · Tap History to Replay
```

---

## Highlights

- **Apple-Style Live Weather Canvas + 8 Themes**: Built-in pure Canvas 2D live weather engine (~20fps, cool and smooth on old phones) that automatically adapts to live Open-Meteo weather & day/night cycles — **Sunny (warm sun halo + lens flare)**, **Rain (card-edge water splashes)**, **Thunderstorm**, **Snow**, **Fog**, **Cloudy**, and **Starry Night (crescent moon + shooting stars)**. Tap the oversized weather card to preview all 7 scenes, or tap the top-right pill to switch between **Apple Live** and 7 classic solid themes (Nixie, Midnight, Rainbow, Starlight, Purple, Cyber, Matrix).
- **Enlarged 3D Flip Clock & Minimalist Focus**: Prominent date header + tall `92px` 3D flip clock (`HH:MM:SS`) + standalone big-font weather card + 4-seat mute bar + clean single latest broadcast card — zero clutter on a 4-inch screen.
- **Dedicated Tablet Dashboard (`/ipad`)**: Open `http://<LAN_IP>:8788/ipad` on an old iPad / tablet for a dual-column landscape command center (giant flip clock on top, active broadcast + scrollable history below) with a **Local Audio / Subtitles-Only toggle** to prevent echo when running both a phone and an iPad side by side.
- **Legacy Device Friendly (Strict ES5 + HTTP 206 Range)**: Zero-dependency strict ES5 HTML + full HTTP `206 Partial Content` streaming and atomic `playToken` queue locking. Battle-tested on **iPhone 5c & iPad 4 (iOS 10.3.3 Safari)**, plus modern phones, tablets, and desktop browsers.
- **Distinct Voices & Fixed Intros per AI Seat**: Know which AI is talking without looking at the screen (fully customizable in `server.py`):
  - `Muse`: Xiaoxiao (`zh-CN-XiaoxiaoNeural`)
  - `Agent`: Yunxi (`zh-CN-YunxiNeural`)
  - `Gemini`: Xiaoyi (`zh-CN-XiaoyiNeural`)
  - `GPT`: Yunjian (`zh-CN-YunjianNeural`)
- **Direct MP3 Passthrough (Bypass TTS)**: Already have an AI with its own signature voice? Push raw MP3 audio via `multipart/form-data`, JSON `audio_base64`, **4KB chunked upload** (resilient over flaky SSH/tunnels), or `audio_url` server-side relay.
- **Short Pre-Speech Chimes (No Background Music)**: Three clean, in-memory synthesized WAV chimes differentiate urgency at a glance:
  - `start`: soft single ping (~0.20s)
  - `done`: crisp two-note chime (~0.28s)
  - `decision` / `alert`: brisk triple alert beep (~0.48s)
- **Per-Seat Mute & Quiet Hours**: One-tap mute pills at the top of the screen for each AI seat (persisted in `settings.json`). Built-in quiet hours (default `02:00–06:00`, configurable via env vars); `priority="urgent"` bypasses quiet hours.
- **Minimalist Backend**: Pure Python stdlib + `edge-tts` (with automatic offline macOS `say` + `ffmpeg` fallback).

---

## Quick Start (3 Steps)

```bash
git clone https://github.com/daguanrenren-crypto/old-phone-ai-announcer.git
cd old-phone-ai-announcer
chmod +x start.sh hook.sh remind.sh
./start.sh
```

1. Note the LAN URL printed in your terminal, e.g., `http://<YOUR_LAN_IP>:8788`.
2. Open that URL on your spare phone/tablet on the same Wi-Fi and tap the unlock button once (unlocks iOS Safari autoplay).
3. Tap **"Test Urgent Chime"** at the bottom-left to hear the triple alert chime + voice broadcast.

> **Tip for dedicated desk setup**: Keep the old iPhone/iPad plugged in and set Auto-Lock to **Never** (legacy LCD screens don't suffer from OLED burn-in).

---

## API & Integration

Localhost (`127.0.0.1`) requests work without a token. Remote/cross-device requests require the auto-generated token stored in `.token`: `Authorization: Bearer <TOKEN>`.

### 1. Local Agent Lifecycle Hook (Non-blocking)
```bash
./hook.sh Agent start "Starting test suite"
./hook.sh Agent done "All tests passed and ready to merge"
./hook.sh Agent decision "Two refactor options found, need your call" "Decision Needed" urgent
```

### 2. HTTP JSON Push (Auto Seat Voice + Fixed Intro)
```bash
curl -X POST http://127.0.0.1:8788/api/announce \
  -H "Content-Type: application/json" \
  -d '{
    "source": "Gemini",
    "event": "done",
    "title": "Research Complete",
    "text": "The comparison report is ready.",
    "priority": "normal"
  }'
```

### 3. Direct MP3 Audio Passthrough (Own Voice)
- **Multipart Upload (Recommended)**:
  ```bash
  curl -X POST http://<HOST>:8788/api/announce \
    -H "Authorization: Bearer <TOKEN>" \
    -F "source=Muse" -F "event=decision" -F "text=Please review the latest plan." \
    -F "audio=@voice.mp3"
  ```
- **JSON `audio_base64` or `audio_url`**: Include `"audio_base64": "..."` or `"audio_url": "https://.../voice.mp3"`.
- **4KB Chunked Upload (Flaky Tunnel / SSH Friendly)**: Send chunks to `POST /api/audio_chunk` (`{"upload_id":"u1","seq":0,"data":"<4KB base64>"}`), then call `POST /api/announce` with `"upload_id": "u1"`.

### 4. Device Health & Online Check
```bash
curl http://127.0.0.1:8788/api/health
```
Inspect the `clients` array to verify each connected device's `ip`, `online`, `ago_sec`, `unlocked`, and `ui` version.

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `ANNOUNCE_PORT` | `8788` | HTTP server port |
| `ANNOUNCE_TOKEN` | Auto-generated in `.token` | Bearer token for remote requests |
| `QUIET_START_HOUR` | `2` | Quiet hours start (24h format) |
| `QUIET_END_HOUR` | `6` | Quiet hours end (24h format) |
| `WEATHER_CITY` | `Beijing` | Display city name for live weather pill |
| `WEATHER_LAT` | `39.9042` | Latitude for Open-Meteo weather |
| `WEATHER_LON` | `116.4074` | Longitude for Open-Meteo weather |

---

## Disclaimer

Built as a personal weekend tool and shared as-is under the MIT License. Feel free to fork, tweak voices, and give your drawer's old phone or iPad a second life!
