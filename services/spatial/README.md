# Spatial 3D Server (`spatial-3d-server`)

Quality-first **RTX 5090 2D-to-3D video conversion & progressive HLS queue server** ("点菜队列") built for **Meta Quest 3** Photon-style spatial playback (`avm-quest`).

## Architecture Highlights

- **Temporally Consistent Video Depth (`Video-Depth-Anything`)**:
  Uses `nunif/iw3` `VideoDepthAnythingModel` (`VDA_S` / `VDA_B` / `VDA_L`) with sliding-window spatial-temporal DPT attention, `DepthAA` neural depth anti-aliasing, foreground `edge_dilation`, exponential moving-average (`EMA`) depth normalization, and scene-cut boundary state resets to eliminate inter-frame flicker.
- **Clean Disocclusion View Synthesis (`mlbw_l2`)**:
  Uses `nunif/iw3` **Multi-Layer Backward Warping (`sbs.mlbw`)** neural stereo synthesis in FP16 on RTX 5090 (`preserve_screen_border=True`), generating crisp **Full Side-by-Side (`3840x1080`)** stereo frames without stretched-pixel smearing.
- **Progressive HLS Pre-Buffer (`hevc_nvenc` + Media3 ExoPlayer)**:
  The encoder writes an atomic EVENT playlist with one closed GOP per segment (about 1 s by default) and 48 kHz stereo AAC. The video stream determines the end time.
  1. `queued` -> `buffering` (`seekable: false`)
  2. Flips to `ready_partial` after the initial buffer (default 4 s, capped at 45% for short clips, minimum one segment). The EVENT track keeps its existing seek limit.
  3. Appends `#EXT-X-ENDLIST` and flips to `ready_full` (`seekable: true`) upon completion.
- **PC 3D timeline**. Prefer the optional `realtime_hls_url` for a partial conversion. It appears when the full source is local and measured throughput reaches 1.02×. This VOD playlist shares a continuous timestamp grid with the disk cache. An uncached seek takes priority on the same GPU worker. FFmpeg pipes these segments directly into a shared 128 MiB memory cache. Only the contiguous conversion is persisted and counts toward completion.
  When `scrub_preview` is true, request `/api/spatial/media/{id}/realtime/preview.jpg?ms=…` with the normal paired headers while dragging. Seek once on release. The Quest build needs Android compile SDK 35 for Media3's HEVC segment handling. Run the `wave2-seek` Quest replay with a development APK to check the interaction.
- **Safe LRU Cache Manager**:
  Enforces a configurable disk quota (default `10 GiB`) inside `cache/`, evicting oldest finished items to the Windows Recycle Bin (`send2trash`).
- **Extensible `SourceAdapter`**:
  Ships `LocalFileAdapter` with automatic sidecar discovery (`.vtt`, `.srt`, `.xml`) and clean extension hooks for `BilibiliAdapter` and `YouTubeAdapter`.

## Quick Start

```cmd
:: 1. Create isolated .venv and install CUDA 12.8 PyTorch + dependencies
uv venv .venv --python 3.11
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

:: 2. Bootstrap nunif/iw3 (verifies pinned source ZIPs and model weights, no Git required)
.venv\Scripts\python.exe scripts\bootstrap_nunif.py

:: 3. Launch server on 0.0.0.0:8790 (prints PC LAN IPv4 URLs + Windows Firewall check)
start-server.cmd
```

Open `http://127.0.0.1:8790/` on PC to submit local 2D videos, monitor progressive HLS buffering, and inspect live **SBS / Depth / Dubois Red-Cyan Anaglyph** 3D previews.

### Sign-in and pairing

For the desktop distribution follow the [Quest setup guide](../../README.md#首次使用). Pairing v2 supplies a shared access token for AVM and Spatial. Remote requests require the `X-Access-Token` header, including HLS segments. Use QR sign-in or cookie import for Bilibili. Only submit local file paths from the local desktop.

### Quest 3 LAN Connection & Firewall Notes

- On startup, `start-server.cmd` prints your PC's real LAN URL (for example `http://192.168.1.100:8790`) and labels virtual proxy/TUN adapters (`198.18.x.x`) so you enter the right IP in Quest 3.
- Ensure Quest 3 and PC are on the same LAN (and if a VPN/proxy runs on Quest 3, bypass `192.168.0.0/16`).
- If Windows Defender Firewall is enabled and blocks inbound TCP `8790`, run the opt-in helper in an elevated PowerShell prompt:
  ```powershell
  powershell -ExecutionPolicy Bypass -File scripts\open-firewall-8790.ps1
  ```

## Shared HTTP API Contract (`0.0.0.0:8790`)

| Method & Path | Description |
| --- | --- |
| `GET /api/spatial/health` | Returns `{"ok": true, "gpu": "...", "version": "0.1.0", "pipeline": "..."}` |
| `GET /api/spatial/items` | Lists items, including their `retained` flag, and `cache.used_bytes` / `cache.limit_bytes` |
| `POST /api/spatial/items/{id}/retain` | Persists `{"retained": true}` or `{"retained": false}`. Retained items are exempt from LRU. A job that cannot fit returns HTTP 507 with `detail.code=cache_quota_exceeded` and capacity in bytes. |
| `GET /api/spatial/items/{id}/status` | Returns `SpatialItem` (`queued \| buffering \| ready_partial \| ready_full \| error`) |
| `GET /api/spatial/items/{id}/metrics` | Conversion FPS, x-realtime speed, segment count, and cache size |
| `POST /api/spatial/jobs` | Enqueues `{"source": "local", "uri": "H:\\path\\video.mp4", "title": "..."}`. Set `auto_convergence` to `true` for shot-local disparity and edge stabilization. It defaults to `false`. |
| `DELETE /api/spatial/items/{id}` | Cancels active render if needed & recycles `cache/{id}/` -> `{"ok": true}` |
| `GET /api/spatial/media/{id}/index.m3u8` | Progressive HLS EVENT/VOD playlist (`application/vnd.apple.mpegurl`, `no-cache`) |
| `GET /api/spatial/media/{id}/seg_XXXXX.ts` | MPEG-TS HEVC+AAC segment (`video/mp2t`, HTTP `Range` `206` enabled) |
| `GET /api/spatial/media/{id}/cover.jpg` | Extracted cover thumbnail (`image/jpeg`) |

## Royalty-Free Verification Sample (`samples/`)

- **Clip**: `samples/blender_showcase_cc_by_32s.mp4` (`1920x1080`, `24 fps`, `32.0s`, H.264 + AAC stereo)
- **Source**: *Blender 3.0 — Features Reel Showcase* by **Blender Foundation** (`https://video.blender.org/w/d4d8cb28-21d7-4ddc-87bb-cc69ab10f16f`)
- **License**: **Creative Commons Attribution 4.0 International (CC BY 4.0)**

## Measured RTX 5090 End-to-End Benchmark

- **GPU**: `NVIDIA GeForce RTX 5090 D v2` (Blackwell `sm_120`, PyTorch `2.11.0+cu128` FP16)
- The tested settings are `VDA_S` at 518p, DepthAA, edge dilation 2, EMA, `mlbw_l2`, divergence 2, convergence 0.5, and screen-border preservation. Output uses Full-SBS HEVC, NVENC P5/CQ20 and stereo AAC.
- Warm 1080p30 conversion of 450 distinct frames measured 31.23–31.61 FPS. The 768-frame 1080p24 clip measured 31.53 FPS. Both matched the original engine run with cuDNN autotuning disabled, including every encoded segment. The historical autotuned HLS and the repeatable reference are both available in the original sample baseline.
- **Progressive HLS Output**: `8` × `4.000000s` IDR-aligned `.ts` segments (`32.000000s` exact duration); `ready_partial` (`seekable: false`) unlocked automatically once `16.0s` (4 segments) flushed, then `ready_full` (`seekable: true`) + `#EXT-X-ENDLIST` at completion.

## 独立字幕服务

沿用 `start-server.cmd` 的单进程启动方式和端口 `8790`。字幕命名空间为 `/api/spatial/subtitles`，可以直接传本地片源的绝对路径、B 站视频或 YouTube 视频链接。2D 播放也可使用。

| 请求（相对命名空间） | 用途 |
| --- | --- |
| `POST /resolve` | 请求体示例 `{"uri":"https://www.bilibili.com/video/BV12N4y1M7rh","preferred_languages":["zh","ja","en"]}`。按语言选择现成字幕，同语言优先人工轨。返回 `status` 和 `track`。 |
| `GET /tracks/{id}.vtt`、`GET /tracks/{id}.json` | `track.vtt_url` 与 `track.json_url` 都是可直接请求的站内路径。JSON 的 `cues` 使用原片播放起点、整数毫秒与半开区间，包含 `id/start_ms/end_ms/text`。 |
| `POST /transcriptions` | 同样传 `uri`，可加 `"language":"ja"` 指定原声语言。立即返回 HTTP 202 和任务 ID。后台先复用现成轨，再检查转写缓存。 |
| `GET /transcriptions/{id}`、`DELETE /transcriptions/{id}` | 查询或取消。正常状态为 `preparing → queued → running → ready`，让卡时回到 `queued`。纯静音返回 `no_speech` 和空时间轴。失败原因在 `error.code`。 |
| `POST /tracks/{id}/translations` | 传 `{"target_language":"zh"}`。通过 `create_app(subtitle_translator=...)` 注入具有 `version` 和 `translate(texts, source_language, target_language)` 方法的后端。双语轨保持 cue ID、原文和时间，JSON 增加 `translation`，VTT 同时显示两种文字。 |

本地支持同名和带语言后缀的 SRT、ASS、VTT（例如 `film.zh-Hans.ass`）及内封文本轨。ASS 抽取对白和换行。图像字幕返回 `bitmap_only`，无字幕返回 `no_track`。B 站分 P 独立解析。需登录、访问受限及限流返回对应 HTTP 状态及 `detail.code`。上述结果均由调用方决定是否显式提交转写。

### 可选的 5090 转写环境

在服务端目录运行以下命令。现成字幕抽取只使用服务端已有依赖。

```cmd
uv venv .venv-subtitles --python .venv\Scripts\python.exe
uv pip install --python .venv-subtitles\Scripts\python.exe "faster-whisper>=1.2,<2" "ctranslate2>=4.6.3,<5"
.venv-subtitles\Scripts\python.exe -c "from faster_whisper.utils import download_model; download_model('large-v3-turbo', output_dir='models/subtitles/large-v3-turbo')"
```

默认 CUDA FP16。按 `SPATIAL_SUBTITLE_MODEL`（本地模型目录或名称）、多语种 `large-v3-turbo`、英语 `distil-large-v3` 的顺序选择含非空 `model.bin` 的模型。服务启动后每 5 秒更新一次 `/api/spatial/health` 中的 `capabilities.active_subtitle_model`，已排队的任务沿用提交时的模型。`SPATIAL_SUBTITLE_PYTHON` 可指定独立解释器，`SPATIAL_SUBTITLE_CUDA_DLL_DIR` 可指定 Windows CUDA DLL 目录（默认复用服务端 Torch 的 lib 目录）。`SPATIAL_SUBTITLE_DEVICE`、`SPATIAL_SUBTITLE_COMPUTE_TYPE` 和 `SPATIAL_SUBTITLE_VAD_THRESHOLD` 分别配置设备、精度和 VAD 阈值。

音频准备与 Silero VAD 在 CPU 执行。YouTube 优先复用完整下载，B 站按当前分 P 的 CID 区分字幕、转写和检查点，转写时读取该分 P 的整段原音轨。现有 GPU 调度器优先处理视频，字幕子进程按语音窗口保存进度。新的可运行视频到达时，子进程有 1.5 秒完成当前窗口，随后调度器回收进程并交还 GPU。服务重启后，中断任务可用相同参数重新提交。

字幕内容、翻译与任务状态持久化在 `cache/subtitles/tracks.sqlite3`。清理整套字幕缓存时先停止服务，再回收 `cache/subtitles`。模型保存在 `models/subtitles`，独立环境保存在 `.venv-subtitles`。

## Running Tests

Launch `start-realtime.cmd` to test this checkout on port 8792. The launcher enables `SPATIAL_PREWARM_GPU=1` so model initialization and representative kernels run on the GPU worker before the server accepts requests. Each checkout defaults to its own `cache/`. The standard launcher retains lazy initialization.

`scripts/benchmark_pipeline.py INPUT NEW_OUTPUT --repeat 3 --profile-last` measures cold and warm conversions, overlapping stage intervals and progressive playback timing. `scripts/compare_stereo.py REFERENCE_PLAYLIST CANDIDATE_PLAYLIST` checks per-eye SSIM, frame count and A/V timestamps. `scripts/measure_stereo_comfort.py` evaluates the optional mode on decoded stereo output and writes a signed disparity heatmap.

The standalone `scripts/benchmark_trt.py` builds or exercises static TensorRT-RTX engines. The reference configuration uses NVIDIA TensorRT-RTX cu13 1.7.1.116, ONNX 1.19.1 and a separate dependency directory selected with `--runtime-dir`. `scripts/calibrate_trt_fp8.py` calibrates FP8 linear projections from a video. Both are experimental. The service defaults to the verified PyTorch path.

```cmd
uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -v
```
