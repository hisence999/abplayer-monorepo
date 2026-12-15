# ABPlayer

用 Meta Quest 直接看电脑里的视频和图片。电脑端负责选文件夹、装头显应用和配对；如果你有 NVIDIA 显卡，还能把普通平面电影和照片转成 3D 来看。

[下载 Windows 桌面端](https://github.com/qy4747/abplayer-monorepo/releases/latest/download/ABPlayer-Desktop.exe) · [单独下载 Quest 安装包](https://github.com/qy4747/abplayer-monorepo/releases/latest/download/ABPlayer-Release.apk) · [版本说明](https://github.com/qy4747/abplayer-monorepo/releases/latest)

## 它现在能做什么

- **直接看电脑文件夹（自动兼容全格式与 HDR）**：把电脑上的视频或图片文件夹分享出来，头显里按原目录直接逛、直接看，不需要手动拷贝到头显里。电脑端会自动探测格式，遇到 DTS / TrueHD / EAC3 等头显无声音轨优先仅重封装音频不动原画，HDR10 / HLG / 杜比视界自动做 BT.709 色彩映射，不兼容编码自动转码 HLS 兜底并配合动态缓冲。可选开启 AVM 片库，给电影自动整理封面和信息。
- **普通视频 / 图片一键看 3D**：
  - **图片**：支持在头显本地直接算 3D，也支持交给电脑显卡算更精细的 3D；大图浏览支持滑动翻页、悬浮导航和一键 2D/3D 对比。
  - **视频**：支持在头显里**边转边看**（追求流畅，最高 1080P），也可以在电脑端提前把整部电影**离线转好**（高端显卡最高可转每眼 1440P / 60 帧，画质更好）。VR180 / VR360 球幕视频直接原样播放。
- **内置 B 站观影**：支持扫码与 Cookie 导入登录、大会员 4K 取流、收藏夹分页、直达 UP 主个人空间刷投稿、拼音搜索联想，以及不遮挡画面的屏外弹幕。
- **多种空间与 MR 观影氛围**：支持真实房间透视加屏幕染光、基于房间扫描的 **MR「海景天窗」**（真实墙面开出海底观景窗并保留家具遮挡）、**「鲸游穹顶」**海底观景舱、**「星海现场」**演唱会内场，以及多套通用虚拟环境与固定银幕影厅/片场场景。

## 5 步快速上手

1. **运行电脑端**：下载并打开 `ABPlayer-Desktop.exe`，首次启动会自动联网准备所需环境（自带所需工具，不用自己装一堆软件）。普通 2D 看片不需要独立显卡。
2. **头显开开发者模式**：按 [Meta 官方指引](https://developers.meta.com/vr/documentation/native/android/mobile-device-setup/?device=QUEST)开启 Quest 开发者模式；Windows 电脑首次连线需要安装 [Meta USB 驱动](https://developers.meta.com/horizon/downloads/package/oculus-adb-drivers/)。
3. **插线安装应用**：用数据线连好电脑，在头显里允许 USB 调试，跟着电脑端引导一键安装头显应用。
4. **添加文件夹**：选你想在头显里看的视频或图片文件夹（只会共享你选中的目录和子目录）；如果不需要海报墙片库，跳过 AVM 即可，之后随时可在设置里开关。
5. **一键配对后拔线**：让电脑和头显连上同一个家庭 Wi-Fi，按引导同步并在头显里确认地址，之后拔掉数据线就能无线看片。

> **关于电脑 3D 转换**：只有在你开启「PC 3D 转换」或下载 3D 模型时，才需要支持 CUDA 的 NVIDIA 显卡并下载对应组件（模型权重不随安装包自带）。下载慢时可在设置里切换下载镜像。

## 目前还不完善的地方

现在已经可以稳定用来看日常 2D / 3D 视频和图片，但还有一些明确短板，会在后续版本逐步补齐：

- **极端编码与超高码率仍依赖电脑性能或网络**：电脑端已支持自动音频重封装、HDR 色彩映射与不兼容格式转码兜底；但纯直连不转码仍以 MP4 / MKV（H.264 / H.265 + AAC）最省资源。遇到需实时转码的高码率片源或 8K VR 无线播放时，仍依赖电脑编码性能与稳定的家庭 Wi-Fi。
- **4K 2D 清晰度还有提升空间**：目前 4K 普通 2D 画面在头显显示时仍走统一合成层（VR180 / VR360 球幕不受影响），后续将继续探索更高锐度的独立 2D 呈现方式。
- **高画质离线转 3D 很占硬盘**：提前用高端显卡转整部 1440P 3D 电影时，一部 2 小时影片可能占几十 GB 空间。虽然已经加了磁盘余量保护和自动清理，还是建议在设置里把缓存目录放到大硬盘里。
- **还有少量体验小毛病**：部分虚拟环境 / 全景切换、极端缩放界面时的局部边角，以及环境染光的耗电优化，后面会陆续收尾。

## 后续计划

### 近期：继续打磨画质与功耗

- **更锐利的真 4K 2D 画面**：为普通 2D 视频继续打磨更清晰、低抖动的独立合成路径，看大片和字幕更锐利。
- **更省电、更顺手**：优化环境染光功耗，继续打磨新场景与已知界面细节。

### 中长期：探索更好的空间观影

- **纯手势操作**：放下手柄，直接捏一捏、挥一挥就能选片、翻页和拉进度条。
- **内置浏览器直接看网页视频**：戴着头显刷任意视频网站，把网页里的视频直接接进大屏播放，照样享受染光、虚拟影厅和转 3D。
- **把你的真实房间变成影院**：结合 Quest 的房间扫描，让电影的光影真正洒在真实墙面和家具上；拉动沉浸滑杆，就能从真实客厅平滑过渡到局部变装（天花板变星空、窗外变雨夜），再到完整虚拟影院。
- **更带感的立体效果和聪明片库**：
  - 电脑离线提前算好更强的立体层次，甚至让电影里伸出的手或特效“破框”飞出银幕。
  - 给原生 VR180 / VR360 视频加上自动防抖、自动纠偏，以及不想转头时的“躺看平面视角”。
  - 电脑后台帮你整理片库，以后直接用一句话搜出“雨夜街头的那个镜头”，或者随手收藏喜欢的精彩片段。

## 升级、数据与安全

- **数据与更新**：桌面端默认把配置和缓存放在 `%LOCALAPPDATA%\ABPlayer`（可在设置中把模型和 3D 缓存改到其他盘）。更新桌面端前请先退出旧版本。
- **头显安装包**：正式版包名为 `com.abplayer.vr`。如果之前装过开发测试签名版，需要先把旧测试包卸载再装正式版（注意先备份数据）。
- **局域网使用**：配对采用 v2 协议，请只在信任的家庭局域网内使用，不要把电脑端端口直接暴露到公网。

## 致谢、上游项目与开源许可

- **界面与播放效果参考**：Quest 端空间 UI 交互与播放视觉效果参考了 Photon。
- **AVM 片库服务**：基于上游 [dengji85/avm](https://github.com/dengji85/avm)（MIT）整合与适配。
- **Windows 桌面端**：界面基于 [egoist/mygo](https://github.com/egoist/mygo) 构建。
- **PC 3D 转换与字幕**：
  - 立体视频转换使用 [nunif](https://github.com/nagadomi/nunif)（MIT）、[Video-Depth-Anything_iw3](https://github.com/nagadomi/Video-Depth-Anything_iw3)（Apache 2.0，其中 [Base / Large 权重](https://github.com/DepthAnything/Video-Depth-Anything#pre-trained-models)限非商业使用）和 [Depth-Anything_iw3](https://github.com/nagadomi/Depth-Anything_iw3)（Apache 2.0），详见 [spatial-vendor/NOTICE.txt](desktop/licenses/spatial-vendor/NOTICE.txt)。
  - 图片深度模型可选 [Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2)（Apache 2.0）与 [DA3Mono-Large](https://huggingface.co/depth-anything/DA3MONO-LARGE)。
  - 可选语音转字幕使用 [faster-whisper](https://github.com/SYSTRAN/faster-whisper)，在线视频取流兜底使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp)。
- **Quest 端侧 3D 与界面素材**：端侧实时深度估计使用 [ZipDepth](https://github.com/fabiotosi92/ZipDepth)（MIT，权重来自 [pablovela5620/zipdepth](https://huggingface.co/pablovela5620/zipdepth)）与 [Google AI Edge LiteRT](https://github.com/google-ai-edge/LiteRT)（Apache 2.0）；播放解码基于 Android Media3；其余字体与图标声明见 [Quest 第三方声明](quest-apk/Assets/StreamingAssets/THIRD_PARTY_NOTICES.txt)。
- **随包运行环境与工具**：包含 [FFmpeg / FFprobe](https://github.com/FFmpeg/FFmpeg)（LGPL，见 [ffmpeg/NOTICE.txt](desktop/licenses/ffmpeg/NOTICE.txt)）、独立版 Python 3.11（[python-build-standalone](https://github.com/astral-sh/python-build-standalone)，见 [python/NOTICE.txt](desktop/licenses/python/NOTICE.txt)）、[uv](https://github.com/astral-sh/uv)，以及 Android Platform-Tools 37.0.3 的 [ADB](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/client/main.cpp)、[AdbWinApi](https://android.googlesource.com/platform/development/+/master/host/windows/usb/api/AdbWinApi.cpp) 和 [AdbWinUsbApi](https://android.googlesource.com/platform/development/+/master/host/windows/usb/winusb/AdbWinUsbApi.cpp)（遵循 [Android SDK 条款第 3.5 节](https://developer.android.com/studio/terms)，声明见数据目录 `runtime/adb-*/NOTICE.txt`）。

## 开发者构建

源码分为 [Windows 桌面](desktop/)、[AVM](services/avm/)、[Spatial](services/spatial/) 和 [Quest Unity 工程](quest-apk/)。按 [AGENTS.md](AGENTS.md) 准备独立数据目录后，可运行 `pwsh -NoProfile -File scripts/build_desktop.ps1` 和 `pwsh -NoProfile -File scripts/build_apk.ps1` 构建开发包；正式签名构建见 [发布说明](docs/blueprint/WAVE-3-PERF-UX-AND-RELEASE.md) 与 `scripts/build_release.ps1 -LocalSigning`。
