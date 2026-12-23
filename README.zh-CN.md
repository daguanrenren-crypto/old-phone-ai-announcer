# Old-Phone Multi-AI Voice Announcer

<p align="center">
  <a href="README.md">English</a> | <b>简体中文</b>
</p>

**把抽屉里吃灰十年的老手机或旧平板（甚至 iPhone 5c / iPad 4 · iOS 10.3.3），改造成多 AI 联合语音播报台。**

<p align="center">
  <img src="assets/preview.png" alt="iPhone 5c 实机效果" width="320" />
</p>

当你同时跑着多个 AI Agent（Muse / Claude / 本地 Coding Agent / Gemini / GPT / 定时脚本）时，不用来回切窗口盯进度——它们在**任务开始、完成、需要你拍板**三个节点自动向桌边旧设备播报，**听声辨人、排队不吞消息**。

```text
[Muse / Claude] ──┐
[Local Agent]   ──┼── POST /api/announce ──► [Python 轻量播报服务]
[Gemini / GPT]  ──┤   (文字 / 自带MP3原声)       │  Edge-TTS 分席音色 + 内存合成提示音
[定时/监控脚本] ──┘                              ▼
                                    Wi-Fi 轮询 + FIFO 排队播报
                                                ▼
                     [任意旧手机 / iPhone 5c (iOS 10 ES5) / 旧 iPad / 浏览器]
                            大字字幕 · 顶部4席位独立静音 · 点历史即重播
```

---

## 核心亮点

- **苹果实景动态天气 Canvas + 8 套主题**：纯 Canvas 2D 全天候动态引擎（~20fps 丝滑不发烫），随 Open-Meteo 实时天气与昼夜自动切换 **晴天（日光晕+镜头光斑）/ 阴天软云 / 雨天（雨滴打在卡片顶边溅水花）/ 雷雨微闪 / 飘雪 / 雾霾 / 晴夜弯月流星**；轻点超大字天气卡可随时循环预览 7 种特效，点右上角可在 **苹果实景** 与 **辉光管 / 午夜蓝 / 彩虹 / 星光 / 魅紫 / 赛博青 / 黑客绿** 共 8 套主题间一键切换。
- **精简大字 3D 翻页时钟**：突出大字年月日 + `92px` 高 3D 翻页时钟（`HH:MM:SS`）+ 独立超大字天气卡 + 4 席位静音栏 + 清爽单张最新播报卡，4 寸老屏一像素不浪费。
- **专属平板大屏模式（`/ipad`）**：旧 iPad / 平板直接打开 `http://<LAN_IP>:8788/ipad`，自动呈现横屏双栏指挥台（上半屏巨幕翻页时钟、下半屏左播报主卡 + 右历史流），自带 **「本机发声 / 本机仅看字幕」独立防回音开关**，手机和平板同时摆桌上也绝不重唱。
- **老古董级设备原生兼容（严格 ES5 + HTTP 206 分段流）**：0 构建、0 外部 CDN，服务端支持标准 HTTP `206 Partial Content`（Range）+ 前端 `playToken` 原子队列锁，彻底解决 iOS 10 连续播报打断问题；实测在 **iPhone 5c / iPad 4（iOS 10.3.3 Safari）** 上丝滑运行，现代手机/平板/电脑全通吃。
- **听声辨人 + 固定开场白**：默认内置 4 个 AI 席位（可在 `server.py` 自由改名换音色），先报名字再报内容：
  - `Muse`：晓晓女声（`zh-CN-XiaoxiaoNeural`）
  - `Agent`：云希男声（`zh-CN-YunxiNeural`）
  - `Gemini`：晓伊女声（`zh-CN-XiaoyiNeural`）
  - `GPT`：云健男声（`zh-CN-YunjianNeural`）
- **自带原声 MP3 直播（跳过 TTS）**：支持 `multipart/form-data` 文件直传、JSON `audio_base64`、**4KB 分片小包上传**（防弱网/SSH 断流）及 `audio_url` 服务端中转，适合拥有专属音色的 AI 直接播自己的声音。
- **播报前短提示音 + 急促音效区分（无背景音乐）**：纯 Python 内存合成 3 种短提示音：
  - `start`（任务开始）：轻柔单音（~0.20s）
  - `done`（任务完成）：清脆双音（~0.28s）
  - `decision` / `alert`（需要拍板 / 紧急告警）：**急促三连高音**（~0.48s）
- **按席位独立静音 & 安静时段**：顶部一行 4 个席位开关一键单独静音（持久化保存）；内置安静时段（默认 `02:00–06:00`，可通过环境变量调整），`priority="urgent"` 可穿透静音。
- **极简零框架后端**：仅依赖 Python 标准库 + `edge-tts`（断网时 macOS 自动降级 `say` + `ffmpeg`）。

---

## 3 步快速启动

```bash
git clone https://github.com/daguanrenren-crypto/old-phone-ai-announcer.git
cd old-phone-ai-announcer
chmod +x start.sh hook.sh remind.sh
./start.sh
```

1. 启动后终端会打印局域网地址，例如 `http://<YOUR_LAN_IP>:8788`。
2. 拿起旧手机/平板连同一个 Wi-Fi，浏览器打开该地址，点击 **「点我开启 AI 播报台」** 解锁自动播放。
3. 点左下角 **「测试急促音」**，立刻听见急促三连音 + 语音播报！

> **老 iPhone / iPad 常驻建议**：插着电源线，在系统设置里将「自动锁定」设为「永不」（老机型多为 LCD 屏，低亮度常亮不怕烧屏）。

---

## API 与集成示例

本机回环（`127.0.0.1`）调用免 Token；远程/跨设备调用需携带自动生成的 Token（位于项目根目录 `.token`）：`Authorization: Bearer <TOKEN>`。

### 1. 本机脚本 / Agent 自动钩子
```bash
./hook.sh Agent start "开始执行自动化测试"
./hook.sh Agent done "测试全部通过，可以合并代码"
./hook.sh Agent decision "发现两个重构方案，请确认选哪一个" "待拍板" urgent
```

### 2. HTTP JSON 推送（自动按席位配音色 + 开场白）
```bash
curl -X POST http://127.0.0.1:8788/api/announce \
  -H "Content-Type: application/json" \
  -d '{
    "source": "Gemini",
    "event": "done",
    "title": "调研完成",
    "text": "竞品对比报告已整理完毕。",
    "priority": "normal"
  }'
```

### 3. 推送自带原声 MP3（直接播放原声，跳过 TTS）
- **文件直传（推荐）**：
  ```bash
  curl -X POST http://<HOST>:8788/api/announce \
    -H "Authorization: Bearer <TOKEN>" \
    -F "source=Muse" -F "event=decision" -F "text=请确认最新方案" \
    -F "audio=@voice.mp3"
  ```
- **JSON `audio_base64` 或 `audio_url`**：在 JSON 中附加 `"audio_base64": "..."` 或 `"audio_url": "https://.../voice.mp3"`。
- **4KB 分片小包上传（弱网 / SSH 隧道防断流）**：逐片 `POST /api/audio_chunk`（`{"upload_id":"u1","seq":0,"data":"<4KB base64>"}`），最后 `POST /api/announce` 带 `"upload_id": "u1"` 即可自动合并直播。

### 4. 查看设备实时在线状态
```bash
curl http://127.0.0.1:8788/api/health
```
返回中的 `clients` 字段会显示旧设备的 `ip`、`online`、`ago_sec`、`unlocked` 和 `ui` 版本。

---

## 环境变量配置（可选）

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `ANNOUNCE_PORT` | `8788` | 服务监听端口 |
| `ANNOUNCE_TOKEN` | 自动生成到 `.token` | 远程推送鉴权 Token |
| `QUIET_START_HOUR` | `2` | 安静时段开始小时（24 小时制） |
| `QUIET_END_HOUR` | `6` | 安静时段结束小时（24 小时制） |
| `WEATHER_CITY` | `Beijing` | 天气胶囊显示的城市名 |
| `WEATHER_LAT` | `39.9042` | Open-Meteo 纬度 |
| `WEATHER_LON` | `116.4074` | Open-Meteo 经度 |

---

## 说明

个人自用折腾出来的小玩具，按原样以 MIT 协议分享，不承诺长期维护；欢迎自取魔改，给抽屉里的老手机/旧平板再找份好差事。
