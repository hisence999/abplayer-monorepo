# FieldDebugRecorder 模块

独立的使用期诊断录屏与运行时日志模块，通过 `ABPLAYER_FIELD_DEBUG` 宏开启。

## 功能
- 浏览和任务页的 LOG 只收集运行日志与 VrApi 数据，不请求录屏授权。REC 同时请求录屏，播放页保留紧凑按钮。
- 同时只运行一个诊断会话。在任一页面再次按诊断按钮即可停止并保存。
- **Android 14 / Quest 3 原生 `MediaProjection` 轻量录屏**（默认 `640×360 @ 30fps, 1.5 Mbps` H.264 硬件编码 MP4，含系统合成画面、透视、Underlay 视频、UI 与射线光标，尽可能降低编码对 GPU 帧时的干扰）。
- **全量运行时诊断日志与同进程 `VrApi` 遥测**：
  - screen.mp4 仅在 REC 获得授权并成功录制后生成。events.jsonl 的 screen_rec 事件提供 videoStartedEpoch 和相对会话开始的 videoStartOffsetMs，负值表示没有有效时间。
  - `vrapi.log` & `native.log` — 机内同 PID 后台采集的 1Hz `VrApi` 帧率/AppT/Stale/Tear/GPU%/Fov/LCnt/Preempt/内存 + `VideoOutput` / `ABPlayerDepth` / `PlayerAPI` 原生事件（无需电脑或 `READ_LOGS`）
  - `events.jsonl` — 结构化时间线（路由/Tab/筛选/弹窗切换、虚拟环境/Foveation/头部移动状态、视频分辨率与实时 3D 状态、左右手柄与手势射线命中变化、AVM/Spatial HTTP 请求、>22ms 帧卡顿告警、1Hz 帧率与内存统计、脱敏 `PlayerPrefs` 与任务快照）
  - `unity.log` — 完整 Unity 日志/警告/报错与异常堆栈
  - `meta.json` & `summary.txt` — 一眼定位问题的摘要报告（含 `VrApi` 汇总）

## 头显落盘路径与拉取
- 落盘路径：`/sdcard/Android/data/com.abplayer.vr/files/FieldDebug/<yyyyMMdd_HHmmss>/`
- 只有一台在线设备时，运行 `python Tools/pull_debug_report.py` 即可拉取最新诊断包并自动生成带同步视频跳转的 `report.html`。也可用 `--serial "<quest-serial>"`、`--serial "<quest-lan-ip>:5555"` 或环境变量 `ABPLAYER_QUEST_SERIAL` 指定设备。
- 复用本机正式证书打同包名 FieldDebug 包（与正式包无缝覆盖共用数据）：`pwsh -NoProfile -NonInteractive -File scripts/local_signing.ps1 -SignFieldDebug -VersionBase 1.2.2`。
- 维持无线 ADB 连接使用 `pwsh -File Tools/quest_adb_keepalive.ps1 -UsbSerial "<quest-serial>"`。也可通过 `ABPLAYER_QUEST_USB_SERIAL`、`ABPLAYER_QUEST_LAN_IP` 或 `ABPLAYER_QUEST_MAC` 指定设备。

## 剥离或打包排除方式（任选其一，零残留）
1. **Unity 菜单一键开关**：`ABPlayer -> Field Debug Module -> Disable (Exclude from Builds)`。
2. **命令行打纯净正式包**：`-executeMethod ABPlayer.Editor.FieldDebugModuleBuild.BuildQuest3ReleaseClean`（自动临时剔除宏、Java 类、Manifest 权限与 ProGuard 规则）。
3. **彻底物理剥离**：删除 `Assets/Modules/FieldDebugRecorder/` 目录并移除 Scripting Define `ABPLAYER_FIELD_DEBUG` 即可，主工程零报错。
