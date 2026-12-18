# FieldDebugRecorder 模块

通过 `ABPLAYER_FIELD_DEBUG` 宏开启。PICO 仅在构建时显式加 `--field-debug` 才包含此模块。手动点击开始和停止，数据保存在头显上。

## 功能
- 浏览和任务页右上角的 **LOG** 仅记录数据，适合在 PICO 上测滚动和帧率。录制可跨页面继续，播放工具栏的计时按钮也能停止。
- **REC** 在浏览、任务和播放工具栏可用。它同时申请 Android MediaProjection 录屏，拒绝或启动失败时继续记录数据。可见图层取决于设备和系统，视频可能不含透视或独立合成层。
- **运行时诊断日志**
  - `screen.mp4` — 成功录屏时才有。录屏默认使用 640×360、30 fps 和 1.5 Mbps，时间戳见 `videoStartedEpoch`。用 `screen_rec` 事件的 `videoStartOffsetMs` 估算视频起点相对会话开始的偏移，-1 表示未知。
  - `pico_frames.csv` — PICO 专有。每帧记录手势、射线、列表、封面加载、UI 重绘、合成层提交、XR 状态和帧耗时。与事件文件按 `frame` 和相对时间对照。
  - `events.jsonl` — 结构化时间线（路由/Tab/筛选/弹窗切换、左右手柄与手势射线命中变化、视频解码/2D↔3D 切换/Seek、AVM 与 Spatial HTTP 请求耗时及状态码、>22ms 帧卡顿告警、1Hz 帧率与内存统计、脱敏 `PlayerPrefs` 与任务快照）
  - `vrapi.log` 记录 Quest 帧率和 GPU 占用。`native.log` 记录当前应用的原生播放器事件。PICO 可对照 `Overlay3DSync`、`PicoVideo` 和 `sceneAHB` 查看选帧、EGL 交换和硬件缓冲区传递。
  - `unity.log` — 完整 Unity 日志/警告/报错与异常堆栈
  - `meta.json` & `summary.txt` — 一眼定位问题的摘要报告（Quest 包含 VrApi 汇总）

## PICO 场景影片帧率

在连续播放区间内，对照 `pico_frames.csv` 的 `video_buffer` 增量和 `scene_video_seq`、`scene_video_pts_ms` 的变化。前者计 Unity 绑定次数，后两者可排除重复画面，场景影片以外为 -1。切片、跳转和暂停分开统计。

`sceneAHB` 每约 3 秒汇总一次。Android 待出图限一帧，加上栅栏等待和 Unity 未读标签后总计最多两帧。`fenceOverlap` 统计前帧已出图且仍在发布时接纳下一帧的次数。`busy` 等于 `waitImage`（前帧待出图）加 `waitSubmit`（发布串行化）。`waitUnity` 表示未读或预留名额已满，`waitRelease` 表示图像尚未释放。`readyAvgUs` 和 `readyMaxUs` 从绘制获准计到取得图像，包含调度等待。另查 `fenceAvgUs`、`timeout` 和 `rejected`。`submitted` 到 `consumed` 统计提交及 Unity 读取标签，跨窗口可有在途帧。最终绑定结果以逐帧 CSV 为准。

## PICO 异常定位

- `sceneAHB.deferred` 统计 AI 3D 在上一张场景图尚未取走时延后选帧的次数。每次请求延后 1 到 3 毫秒，保留原来的音画时间基准。对照 `waitImage`、`sourceHz` 和头显帧率判断是否有改善。`drawAvgUs` 和 `drawMaxUs` 只计从绘制获准到调用 EGL 交换前的线程耗时。它们包含在 `readyAvgUs` 和 `readyMaxUs` 对应的时间段里，不能用作 GPU 耗时。
- `[ABPlayerRender]` 约每 3 秒记录可见场景、眼缓冲尺寸、视口比例和注视点渲染档位。`faces`、`mirror`、`grid`、`filter` 分别计玻璃反射立方体面、影片镜像复制、染光网格采样和滤波次数。用同一窗口的 `frames` 和 `ms` 换算。开启 LOG 时从逐帧 CSV 读 GPU 耗时，未开启时查看 `appGpuMs` 和 `compMs`。-1 表示未采到，结合系统 `PxrMetric` 判断。
- `[ABPlayerDanmaku]` 中 `pos`、`frame`、`pts` 依次是播放进度、已绑定影片帧时间、实际弹幕时间（毫秒）。对照 `ticks`、`moving`、`recovered`（播放状态未更新时由连续影片帧恢复推进）、`advanced`（跟踪弹幕年龄增加）、`visible` 和 `hidden`。另看分段请求结果及 `PicoVideo` 的 `startMs`、`discontinuity`、`mediaState`、`bufferMs`，区分重新打开影片、跳转和缓冲。
- 未开 LOG 时，从 ADB 对照 `[ABPlayerEnv]` 的 `request`、`switch` 和 `arrived`。`first` 指进程内首次进入。`waitMs` 包含排队和资源加载，`captureMs` 包含跨帧抓图时间，两段重叠的 `overlapMs` 只计一次。`peakFrameMs` 是切换期间最长的 Unity 帧间隔，另看资源就绪前的 `loadPeakMs` 与场景启用后三帧的 `firstDrawPeakMs`。`lighting` 记录亮度和染光混合值（0 到 100），`dim` 是虚拟场景环境光的压暗权重（0 到 1）。`[ABPlayerGlass]` 的 `stop`、`resume` 分眼记录调用耗时，恢复成功需再看到新标定帧。
- B3110 在片库或纯虚拟场景播放期间，双眼预览均停止且满足空闲条件连续 8 秒后，分眼释放会话。场景切换时推迟停止预览。`idle close` 的 `asyncMs` 包含后台关闭和主线程观察到结果的时间，`peakFrameMs` 记录期间的最大帧间隔。超过 2 秒会打印 `slow close` 并继续等待，避免并发重开。用 `PxrMetric` 核对帧率，再次请求时应出现 `idle reopen` 和 `Fresh calibrated RGB frame`。
- B3110 的 `skipPausedRoom` 表示全景或纯虚拟场景请求略过已暂停的透视层。返回透视或带真实视窗的场景时应关闭。`audioTimestampSkipped` 统计拒用的异常 PCM 时间戳，按音轨从 1 开始，按 2 的幂次打印。用 `audioAdvancing` 和 `audioUnderrun` 交叉检查。
- B3110 全景默认走 Vulkan。不开 LOG 时可从 ADB 观察 `Vulkan panorama` 的首帧尺寸、`panorama mesh visible` 和 `route=vulkan` 的送帧速率。开 LOG 时，`pico_composition` 的 `panoMesh`、`panoVisible`、`panoFade` 记录渲染路径、渲染器可见状态和淡入进度，`pausedRoomSkipped` 统计跳过已暂停透视层的帧数。图层计数取自跳过后的提交。渲染器可见仍需佩戴确认最终画面。
- 在 `events.jsonl` 对照 `pico_surface` 的图层 ID、首次查询失败、就绪、绑定和 EGL 确认。每秒的 `pico_composition` 统计应用 OpenXR 提交点的空帧、无透视层、单层、多层、未知和失败次数，`thermal` 为 Android 热状态，-1 为不可读。运行时后续合成的图层可能与应用提交点不同。
- `pico_frames.csv` 的 `room_requested`、`room_sdk_enabled` 分别表示应用请求和 SDK 开关。用 `popup_create_id`、`popup_layer_id` 关联弹窗创建和复制。耗时为 CPU 微秒，`popup_copy_miss` 表示当帧复制未就绪，提交结果另看 `popup_result`。
- `native.log` 中的 `passthrough_layer_count`、`qcom_system_heap` 是应用进程中的厂商日志分类。分别检查 `DefaultAudioSink` 时间戳警告、`audioUnderrun`、`audioSinkError` 和音视频编解码错误。记录的播放位置不等于耳机实际出声时间。
- 采集结束后尽早运行 `Tools/pull_debug_report.py`。若系统 events 缓冲区仍保留该时段，脚本将本应用的图形内存访问拒绝和设备表面温度状态变化另存到 `pico_system.csv`。系统审计事件与应用进程告警不可相加。

## PICO 手追分析

1. 点 LOG，慢拖后停住松手，再快甩松手，等列表停下后点停止。查看 `pinch_up` 到 `drag_end` 的帧差，再看 `offset_100` 和 `velocity_y`。追踪丢失会产生 `pinch_cancel`。左右手的 `source` 为 0 指尖距离、1 AimActivate、2 Pinch。数值后缀 100 或 1000 表示放大倍数，列表位移使用画布局部单位。
2. 对照 `dt_us`、`window_us`、`redraw_cpu_us`、`quad_cpu_us` 和 `gpu_us`。Unity 的计时结果可能滞后或重复，按 `timing_start_ticks` 去重。XR 可选指标缺失时为 -1。提交结果仅在对应 submits 大于 0 时有效。提交成功不保证该帧已显示。
3. `previous_probe_us` 只计上一次帧末采样及写入缓冲的耗时。每 1.5 秒刷盘。卡顿总数逐帧统计，PICO 对常规卡顿的 JSON 详情限频，原始帧间隔保留在 CSV 内。
4. 对照 `environment_picker` 开关事件和 `env_open`、`env_hovered`、`env_alpha_1000` 判断环境选择器的状态。面板、弹窗及首个光标的 `*_index` 从 1 开始表示当帧 UI 提交顺序，0 表示未提交。`popup_*` 也记录同层的其他浮窗和详情抽屉。PICO 前景层的 `*_depth` 越小越靠前。播放时的设置浮层看 `settings_open`，片库设置页看 `ui_state.route`。

5. 透视播放时，`room_level_1000` 为环境亮度，`relight_1000` 为沉浸染光过渡，`room_alpha_1000` 为透视遮罩强度。`room_mesh` 记录房间扫描状态，`light_triangles` 和 `light_tops` 分别记录参与求交的房间三角形数和水平桌柜顶面数。未命中时按屏幕位置估算受光。`room_sampled` 表示已采样显示帧，`room_cutout` 表示屏幕遮罩生效。旧版双眼取色字段 `room_surface_1000` 保留为 0，染光直接使用系统透视。
6. `light_buffer`、`light_seq` 和 `light_pts_ms` 逐帧记录投光纹理对应的缓冲编号、序号和媒体时间。Unity 实时 3D 使用深度匹配的 RGB 缓冲时 `light_synced_rgb` 为 1，此时缓冲编号取自匹配帧序号。仅 LOG/REC 异步抽查 96 块发光区（最多每秒 10 次），按 `light_probe_buffer`、`light_probe_frame` 对齐源缓冲和采样帧。各通道 `light_left/right/top/bottom_*` 是对应半屏线性光均值，`light_peak_*` 是分区峰值，均放大 1000 倍。`light_mean_*_10000` 为放大 10000 倍的全屏均值，仅供诊断。

7. PICO 原生平面视频的 `light_swap_to_import_us` 统计该帧 EGL 交换完成到 Unity 取走纹理标记的微秒数。`light_swap_seq_at_import` 为此时最新交换序号，大于 `light_seq` 表示已有更新的视频帧提交。按 `light_buffer` 去重，非原生路径为 -1。拉取工具汇总分位数和视频已前进的次数。这段时间不含后续合成和显示耗时。
8. 按普通、沉浸和切换过程汇总投光帧。房间平面和桌柜顶面可以同时出现，仅估算表示两种几何都没有。`room_mean_ready` 表示本次影片的均值已到达，`room_gain_*` 和 `room_fill_*` 记录目标增益和叠加色的千分值。`room_tint_state` 为 2 表示上次含透视层的提交带有原生调色且接口返回成功，1 表示观察到可用层且色阶中性，0 表示未发现可用层，-1 表示提交被拒后禁用原生调色。后两种采用投影补色。提交成功不能证明系统实际显示了该颜色。`edge_focus_1000` 和 `edge_slider_1000` 记录羽化使用的工具栏过渡和亮度曲线，`edge_outward` 为外羽化开关。

9. `xr_state` 为 4 时应用可见，5 时还持有输入焦点。系统助手弹出时看 `can_submit_video` 和 `video_submits`。虚拟环境中 `scene_panel` 为 1，电影与环境一起渲染。此时看 `flat_visible` 和 `video_buffer` 是否随播放推进。`scene_layout` 为 -1 表示当前没有场景视频纹理，0、1、2 分别表示单眼、左右和上下排列。实时 3D 生成的双眼纹理使用左右排列。

## 头显落盘路径与拉取
- 当前包的目录为 `/sdcard/Android/data/com.abplayer.vr/files/FieldDebug/<yyyyMMdd_HHmmss_fff>/`。日志可能包含媒体名、服务地址和设备信息，分享前检查内容。
- PICO 停止后尽早在 `quest-apk` 目录运行 `py -3 Tools/pull_debug_report.py --serial <设备序列号>`。工具打印每次松手到结束拖拽的间隔，并将系统日志缓冲区内仍可用的本包同期 PxrMetric 另存为 `pico_metrics.csv`。这一秒级数据保留系统原始单位，与逐帧数据共享相对时间 `t_ms`。
- 只有一台在线设备时，运行 `python Tools/pull_debug_report.py` 即可拉取最新诊断包并自动生成带同步视频跳转的 `report.html`。也可用 `--serial "<quest-serial>"`、`--serial "<quest-lan-ip>:5555"` 或环境变量 `ABPLAYER_QUEST_SERIAL` 指定设备。
- 复用本机正式证书打同包名 FieldDebug 包（与正式包无缝覆盖共用数据）：`pwsh -NoProfile -NonInteractive -File scripts/local_signing.ps1 -SignFieldDebug -VersionBase 1.2.3`。
- 维持无线 ADB 连接使用 `pwsh -File Tools/quest_adb_keepalive.ps1 -UsbSerial "<quest-serial>"`。也可通过 `ABPLAYER_QUEST_USB_SERIAL`、`ABPLAYER_QUEST_LAN_IP` 或 `ABPLAYER_QUEST_MAC` 指定设备。

## 剥离或打包排除方式（任选其一，零残留）
1. **Unity 菜单一键开关**：`ABPlayer -> Field Debug Module -> Disable (Exclude from Builds)`。
2. Quest 命令行使用 `-executeMethod ABPlayer.Editor.FieldDebugModuleBuild.BuildQuest3ReleaseClean`。PICO 在仓库根目录运行 `py -3 scripts\build_pico.py`，校验器会检查诊断组件已排除。
3. **彻底物理剥离**：删除 `Assets/Modules/FieldDebugRecorder/` 目录并移除 Scripting Define `ABPLAYER_FIELD_DEBUG` 即可，主工程零报错。
