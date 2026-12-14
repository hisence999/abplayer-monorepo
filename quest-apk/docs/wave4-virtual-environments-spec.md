# Wave 4：可扩展虚拟环境框架与接入规格

## 1. 目标与分阶段推进策略

在 `AB Player`（`com.abplayer.xr`，Unity `6000.0.85f2` Built-in RP）现有透视（Passthrough）观影底座之上，引入**可插拔虚拟环境框架**，让用户随时在透视与多套原创 VR 虚拟环境之间平滑切换，突出场景氛围感、实时电影光影/倒影联动、真实环境毛玻璃折射与空间音频混响联动。

### 推进节奏（先框架 + 单套试点验收，确认 OK 后推行全套）

1. **Wave 4.1（本轮实现并验收）**：
   - 可插拔虚拟环境核心框架（Descriptor + Catalog + Adapter + Manager + 按需加载/卸载）；
   - 视频 Underlay 透明打洞层（`ABPlayerEnvironmentScreenHole`）与虚拟环境透明层渲染队列自动归拢；
   - 统一单目色彩正确电影采样器（`EnvironmentFilmSampler`）；
   - 不中断视频与 UI 的空间幕布平滑切换动画（`VirtualEnvironmentTransition`）；
   - 毛玻璃背板双模取样（透视摄像头 / 虚拟环境 360° 实时 Cubemap 重投影）；
   - 面板拖动条（`PositionControllerBar`）左侧环境小圆点 + 上弹毛玻璃气泡 UI + 设置页同步显示；
   - **首套试点接入**：`CrystalGrotto`（生物荧光晶洞）——覆盖面最全（不透明几何体 + 透明粒子与光柱队列归拢 + 潭水电影倒影 + AsyncGPUReadback 画面光波 + 洞穴声学混响）。
2. **Wave 4.2（试点真机效果确认后推行）**：
   - 批量接入剩余 4 套 Unity 原生环境：`CloudSea`（无边晚霞云海）、`ObsidianLake`（黑曜石极光湖）、`MistMeadowWheat`（雾气麦浪草原，含 3 档麦草色温快捷项）、`MistMeadow`（雾气草原）。

### 明确不做

- 本期不接入 `vr-themes/` 里的 3 套旧 GLB；
- 本期不做外置存储热扫描加载 AssetBundle（框架通过 `Resources` 路径与独立加载器接口预留后续扩展）；
- 不强行拉扯/重置用户自由拖拽的银幕位置（主打场景氛围感）；
- 不迁入源环境目录的 `Preview/` 预览场景与测试视频路径。

---

## 2. 核心架构设计

### 2.1 可插拔框架与零改主逻辑扩展

位于 `Assets/ABPlayer/Scripts/Environments/`：

| 组件 | 职责 |
| --- | --- |
| `VirtualEnvironmentDescriptor` (`ScriptableObject`) | 描述环境元数据：`id`、`displayName`、`subtitle`、`isPassthrough`、`accentColor`、`transitionTint`、`resourcesPrefabPath`、`thumbnail`、`reverbProfile`、`supportsFilmLink`、`filmMirrorResolution`、`requiresFilmMirrorTexture`、`usesAmbientFilmTint`、`sortOrder` |
| `VirtualEnvironmentCatalog` (`ScriptableObject`) | 存放于 `Assets/Resources/Environments/VirtualEnvironmentCatalog.asset`，有序注册所有环境，仅保存路径字符串与轻量元数据，避免启动强引用全部环境 Prefab |
| `IVirtualEnvironmentAdapter` / `VirtualEnvironmentAdapter` | 挂载于环境 Prefab 根节点（或由 Manager 按类型挂载），接收统一生命周期：`OnEnvironmentEnter(context)`、`OnEnvironmentFrame(filmFrame)`、`OnFilmLinkToggled(bool)`、`OnEnvironmentExit()` |
| `VirtualEnvironmentManager` | 单例总控：按需 `Resources.Load` 实例化、切换完成卸载旧实例并触发清理、持久化所选 ID（`PlayerPrefs`）、全景自动隐退与恢复、透视/MRUK/地面投影/`GlowingMesh`/边界线/混响互斥调度 |
| `EnvironmentFilmSampler` | 共享视频帧采样器：将 `MyVulkanSurfacePlugin.VideoTexture` 通过 `ABPlayerEnvironmentFilmCopy.shader`（复用 `ABPlayerVideoSampling.cginc` 的 `_SourceIsGamma` 与 `_StereoLayout` 左眼裁切）转为色彩正确、单目、带 Mipmap 的轻量 RT（默认 `256×144`），按新帧节流，首页/暂停零 Blit |
| `EnvironmentScreenHole` | 虚拟环境下的视频 Underlay 透明打洞层：仅在「非透视虚拟环境 && `FlatOverlayVisible`」时生效，复用 `Screen` 位姿/缩放/划屏倾斜及圆角羽化参数，使用 `ABPlayerEnvironmentScreenHole.shader`（`Queue=2880`、`ZWrite Off`、`ZTest Always`、`Blend Zero OneMinusSrcAlpha, Zero OneMinusSrcAlpha`）将银幕区眼缓冲挖透 |
| `VirtualEnvironmentTransition` | 空间幕布转场：`Queue=2860` 的球面软光渐变穹幕（位于环境 `≤2750` 之上、视频打洞 `2880` / 3D 银幕 `2900` / UI `≥3000` 之下），切换全过程视频和 UI 一帧不闪不中断；支持快速连点防抖与全景紧急打断 |
| `VirtualEnvironmentGlassCapture` | 虚拟环境 360° 毛玻璃捕获器：使用独立小相机仅渲染环境专属层（Layer 20），首帧渲染满 6 面 Cubemap、常态分帧 1 面/帧低频更新，经 `ABPlayerEnvCubemapToEquirect.shader` 严格按 `PassthroughWindowHistory.shader` 球面反函数转成 `512×256` Equirect RT 喂给 `PassthroughFrostedPanel` |

### 2.2 渲染队列分层铁律

| Queue 区间 | 用途 |
| --- | --- |
| `2000 – 2500` | 虚拟环境不透明几何体、地形、水面、AlphaTest 草叶、天穹（`Geometry+25`） |
| `2600 – 2750` | 虚拟环境透明氛围层（孢子、月光柱、贴地薄雾、草絮等；加载时由框架自动把 `>=2850` 材质压缩至此区间并保留相对顺序） |
| `2860` | 空间切换过渡穹幕（`VirtualEnvironmentTransition`） |
| `2880` | 平面视频 Underlay 透明打洞层（`ABPlayerEnvironmentScreenHole`，仅非透视 + `FlatOverlayVisible` 时激活） |
| `2900` | 端侧 3D / PC 预览视频 Mesh（`SpatialVideo.shader`） |
| `3000+` | 全部 UI、毛玻璃面板、气泡弹窗、字幕、空间弹幕、射线光标 |

### 2.3 毛玻璃双模取样与系统互斥

- **透视模式（`passthrough`）**：保持原行为（`OVRPassthroughLayer` 显示、`shouldBoundaryVisibilityBeSuppressed = true`、启用 `GlowingMesh` / `MrukRoomRelight` / `SelfManagedFloorProjection`、`SpatialAudioBridge.ClearEnvironmentReverb()`、`PassthroughFrostedPanel` 走实景双目摄像头 `SourceCamera`）。
- **虚拟环境模式**：
  - 隐藏 `OVRPassthroughLayer`，置 `shouldBoundaryVisibilityBeSuppressed = false`（恢复 Quest 安全边界保护）；
  - 静音 `GlowingMesh`、`MrukRoomRelight`、`SelfManagedFloorProjection`；
  - 保留 `PassThroughRelight` 的 `screenAverageTexture` 平均色读回（供无需倒影 RT 的环境如麦浪直接吃色）；
  - 通过 `SpatialAudioBridge.SetEnvironmentReverb(desc.reverbProfile)` 下发场景声学混响（尊重设置页「跟随场景混响」总开关）；
  - `PassthroughFrostedPanel` 自动切换至 `SourceEnvironment = 3`，复用已有 360° 球面模糊与 `PanoMode=1` 投影管线，全场景所有面板/抽屉/气泡精准折射背后对应方向的虚拟环境色彩与动态光影。
- **全景模式（VR180/VR360）**：`MyVulkanSurfacePlugin.IsPanoMode` 为 true 时自动隐藏当前虚拟环境与打洞层、停止环境毛玻璃捕获，毛玻璃优先走 `SourcePano`；退出全景后自动恢复所选虚拟环境。

### 2.4 拖动条左侧圆点气泡与设置页入口

- **拖动条左侧圆点（`EnvironmentDockButton`）**：
  - 锚定于 `PositionControllerTransform` 左外侧（相对局部偏移 `x = -0.152f`，紧贴可见白条左端 `-0.102m`，间距自然）；同时将 `PositionControllerBar` 过宽的左半隐形碰撞盒从 `-0.245m` 收窄至 `-0.120m`（视觉白条仍在抓握热区内），彻底避免射线误触；
  - 独立 `Canvas` 在运行时通过 `SharedOVROverlayCanvas.RegisterRuntimeCanvas` 纳入主合成层（**0 额外 `OVROverlay` 槽位**，且不破坏场景序列化的 10 Canvas 静态断言）；
  - 同步响应 `UIController` 的 `ApplyAspect` 位置刷新与 `ShowChrome` 沉浸显隐动画；
  - 视觉：毛玻璃感圆形底座 + 主题色核心微光环，透视态为极简半透白环，虚拟环境态点亮环境主题色。
- **向上弹出气泡（`EnvironmentPickerPopup`）**：
  - 直接复用 `FloatingOverlayHost`（`OverlayCaptureLayers.PlaybackPopover`），锚定到圆点 `Transform` 且 `placeAbove = true`；
  - 展示已注册的环境网格卡片（主题色标/预览缩略图 + 中文名 + 当前选中描边），底部附「电影氛围联动」切换胶囊与当前声学混响提示；
  - 同步在 `SettingsPanelView` 场景混响行旁展示当前虚拟环境状态与一键打开选择/切换透视入口。

---

## 3. 验收门禁（Wave 4.1 试点）

1. **静态门禁（`VerifyAndRenderStaticPreviews`）**：
   - `VirtualEnvironmentCatalog` 可加载且至少含 `passthrough` 与 `crystal-grotto`；
   - 所有已注册环境 Prefab 存在、零 Missing Script、全部 Shader 与新增框架 Shader（`ABPlayerEnvironmentScreenHole`、`ABPlayerEnvironmentFilmCopy`、`ABPlayerEnvCubemapToEquirect`、`ABPlayerEnvironmentTransition`）编译零错误；
   - `Assets/Scenes/ABPlayer.unity` 保持既有 10 Canvas 序列化、无私有路径、无退役节点。
2. **PlayMode 闭环（`verify_playmode.py`）**：
   - 拖动条左侧圆点存在、与 `PositionControllerBar` 碰撞盒零重叠、随 `ShowChrome` 显隐；
   - 打开气泡可切换 `passthrough → crystal-grotto → passthrough`，验证：
     - 切入晶洞后 `OVRPassthroughLayer` 隐藏、`shouldBoundaryVisibilityBeSuppressed == false`、`GlowingMesh` / `MrukRoomRelight` / `SelfManagedFloorProjection` 静音、`SpatialAudioBridge.ActiveEnvironmentReverb` 生效、`PassthroughFrostedPanel.IsSamplingEnvironmentBackground` 为真；
     - 透明粒子/月光柱材质 `renderQueue < 2850`；
     - 进入全景后虚拟环境隐退、退出全景自动恢复；
     - 切回透视后旧环境实例销毁并恢复透视链路。
3. **APK 门禁（`BuildQuest3ApkOnly` + `verify_xr_apk.py`）**：产出真机可装 Release APK，在 Quest 3 上验收切换动画、毛玻璃折射、Underlay 4K 清晰度、晶洞倒影光波及 90Hz 流畅度。
