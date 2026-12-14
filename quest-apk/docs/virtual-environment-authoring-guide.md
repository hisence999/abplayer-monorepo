# AB Player 虚拟环境场景制作与接入规范

本文沉淀自 Wave 4 接入 5 套原创虚拟环境（`CrystalGrotto`、`CloudSea`、`ObsidianLake`、`MistMeadowWheat`、`MistMeadow`）时发现的全部底层渲染、色彩、坐标系与 Quest 合成器坑点。后续制作新虚拟环境（室内影院、太空舱、自然景观等）请直接按本规范设计，即可**零返工接入插件框架**。

---

## 1. 坐标系与空间净空约定

1. **单位与原点**：1 单位 = 1 米，`+Y` 向上，`+Z` 为 Unity 正前方（用户初始视线方向），原点 `(0, 0, 0)` 为**观众脚下地面/石台顶面**（`AB Player` 固定使用 `OVRManager.TrackingOrigin.FloorLevel`）。
2. **近身净空**：半径 `1.8m ~ 3.5m`、高度 `0 ~ 3.0m` 内避免放置遮挡视线的低矮顶梁或贴脸立柱，默认假设眼高约 `1.45m ~ 1.65m`。
3. **视距裁剪**：主相机 `near = 0.1m`，`far = 1000m`。远景天空球/湖面/山脉半径请控制在 `<= 850m` 以内，避免被远裁剪面裁断。
4. **主打氛围，不绑定银幕硬坐标**：用户会在空间中自由拖拽、缩放或倾斜银幕，环境脚本读取的银幕位姿与尺寸应由运行时传入，切勿写死固定银幕位置或强制把地面物体做成必须与银幕精确贴合的结构。

---

## 2. 渲染队列与 Quest Underlay 打洞红线（最易踩坑）

`AB Player` 在 Quest 3 上采用 **混合合成架构**：
- 普通 2D / 原生 SBS / 原生 OU 视频走 `OVROverlay` **Underlay**（`compositionDepth = -1`），依赖眼缓冲在银幕区域保持 `alpha = 0`；
- 端侧实时 3D 走眼缓冲 Mesh（`SpatialVideo.shader`，`Queue = Transparent-100 = 2900`，`ZWrite Off`）；
- 所有主 UI、毛玻璃面板、气泡弹窗、字幕与空间弹幕都在 `Queue >= 3000`。

因此制作环境 Shader 必须严守以下队列分段：

| 材质类型 | 允许的 `Queue` | 注意事项 |
| --- | --- | --- |
| 不透明几何体 / 地形 / 建筑 / 水面 | `Geometry (2000)` ～ `Geometry+20 (2020)` | 必须 `ZWrite On`，输出 `alpha = 1` |
| 天穹 / 远景背景球 | `Geometry+25 (2025)` | `ZWrite Off` 即可，确保 `alpha = 1`，避免漏出底层视频或透视 |
| 剪裁植被（AlphaTest） | `AlphaTest (2450)` | 优先用实体几何体替代 AlphaTest 纸片（Quest MSAA 更干净、更省带宽） |
| 透明氛围特效（粒子、光柱、贴地薄雾、尘埃） | **`2600` ～ `2750`**（如 `AlphaTest+150` ～ `AlphaTest+300`） | **严禁使用 `Transparent (3000)` 及以上！** 否则会盖在 3D 银幕（`2900`）和 Underlay 打洞层（`2880`）前面造成穿帮（框架已做兜底自动降队，但源码阶段直接写对最稳妥） |
| 保留区间（环境禁止占用） | `2850 – 3100+` | 保留给切换穹幕（`2860`）、银幕透明打洞（`2880`）、3D 银幕（`2900`）与全部 UI/弹幕（`>=3000`） |

### Shader 编写额外注意

- **支持 Single-Pass Instanced（Stereo Multiview）**：顶点与片元着色器必须包含 `UNITY_VERTEX_INPUT_INSTANCE_ID`、`UNITY_VERTEX_OUTPUT_STEREO`、`UNITY_SETUP_INSTANCE_ID`、`UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO`、`UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX`。
- **禁止依赖全屏后处理（Bloom / PostProcessing Stack）**：发光效果请在 Shader 内直接自发光输出。
- **Alpha 通道保持纯净**：所有不透明与天穹 Shader 输出 `alpha = 1.0`，不要把无关调试值写进 `SV_Target.a`（在 Quest 合成器里眼缓冲 `alpha < 1` 会把背后的 Underlay 视频直接透漏出来！）。
- **无透明叠加的 `Blend One Zero` 全屏/大面片**：切勿使用 `Blend One Zero` 写透明像素覆盖环境。

---

## 3. 电影光影与倒影联动规范（色彩与立体避坑）

接入时发现原始原型脚本直接 `Graphics.Blit(videoTexture, sRGB_RT)` 在 Quest 真机上存在两大隐蔽缺陷：
1. **sRGB 重复伽马提亮**：Quest 上 `MyVulkanSurfacePlugin.VideoTexture` 以 `linear=true` 创建但内部存的是 sRGB 编码通道，直接 Blit 到 sRGB RenderTexture 会二次提亮导致倒影发白过曝。
2. **原生 3D（SBS/OU）双拼倒影**：直接 Blit 整张纹理会把左右眼/上下眼两幅画面同时映在湖面/云海里。

### 标准接入方式

- **不要**在环境脚本里自己直接对原始播放器 `VideoTexture` 执行 `Graphics.Blit`；
- 统一由框架的 `EnvironmentFilmSampler` 产出**已完成单目左眼裁切、色彩空间校正且带 Mipmap 的轻量 `RenderTexture`**，通过 `EnvironmentFilmFrame` 传递给环境的 `VirtualEnvironmentAdapter`：
  - 需要模糊画面倒影/局部取色的环境（如湖面、晶洞、云海）：直接消费 `filmFrame.FilmMirrorTexture` + `filmFrame.ScreenCenter / Right / Up / Width`（不再重复分配独立 RT 与额外 Blit）；
  - 仅需整体氛围染色的环境（如麦浪草原、影院灯带）：直接消费 `filmFrame.AmbientColor` 与 `filmFrame.Luminance`（零额外 Blit）；
  - 当 `filmFrame.HasVideo == false`（位于首页或视频未就绪）或用户关闭「电影氛围联动」时，平滑衰减回环境自身静态氛围色，不出现黑框或硬跳变。
- **响应「环境亮度滑块」与「沉浸染光开关」**（真机复盘沉淀）：
  - `EnvironmentFilmFrame` 标准传递 `EnvironmentBrightness`（`[0,1]`，对应顶栏环境亮度滑块）与 `ImmersiveRelightBlend`（`[0,1]`，对应顶栏「沉浸染光」平滑状态）；
  - 新环境 Adapter 应将 `EnvironmentBrightness` 映射到自身固有环境光/自发光基调，并在 `ImmersiveRelightBlend → 1` 时适度压暗固有背景光、同时放大电影染色权重、电影照度与动态光波响应，保证透视与虚拟环境下的沉浸染光手感统一。
- **Underlay 真羽化协作约定**（真机复盘沉淀）：
  - 在虚拟环境中，透视层隐藏后底层 `FlatScreenUnderlay` 背后为纯黑。若 Underlay 自行在边缘衰减 alpha，会与眼缓冲打洞叠加出黑边或硬截断；框架已在虚拟环境激活时自动让 `FlatScreenUnderlay` 保持纯实心（`alpha=1`），并将宽幅四次方羽化（`8.4–13.5cm`）与 32 方向纯加色边缘氛围光晕统一交由 `ABPlayerEnvironmentScreenHole` 控制，实现严格 `(1-m)*Env + m*Vid` 无黑边线性融合。新环境只需保持不透明/天穹输出 `alpha=1`、透明特效 `Queue <= 2750` 即可天然享受平滑羽化。
- **Linear 空间自发光/加色光晕的硬边陷阱**（真机复盘沉淀）：
  - `AB Player` 运行在 Unity **Linear** 色彩空间。在线性空间下哪怕 `0.02` 的残余加色亮度，转到 Quest 显示器 sRGB 也会高达约 `45/255` 的亮灰色；若光晕面片（如银幕溢光、光柱、辉光牌）采用 `exp(-d/k)` 这类永不归零的衰减再在 UV 边界靠窄 `quadFade` 截断，在暗色环境下会直接切出一条明显的矩形硬框。
  - **规范**：所有加色光晕/体积光片必须使用**严格紧支撑的高阶平滑衰减**（如 `(1 - saturate(d / R))^5`，在触达面片外框前预留充足零值边距 `R <= 0.65 * pad`），并对中性高亮色彩做轻微 luma 压缩防止灰雾感。
- **动态浮空银幕的 3 大空间染光陷阱**（真机复盘沉淀）：
  - **陷阱 1（刚性投影竖缝）**：预览场景里的 10m 巨幕在播放器里会被用户拖成 1.8m 近距浮空屏；若对 15~60m 外的云海/远景直接按 `dot(p-c, right) / |right|^2` 映射纹理，整幅画面的左右色差会被压成 20px 竖直硬缝。必须按距离 `qDist` 展宽采样跨度（`spread = max(qDist * 0.65, 1.5)`）并随距离混入画面均值色。
  - **陷阱 2（水面射线 `travel <= 0` 横向切线）**：倒影射线与无限银幕平面求交时，若 `if (travel <= 0) return 0;` 而前方携带强光晕，用户在拉近/倾斜银幕时，银幕无限平面与水平湖面/水池的交线会切出一道贯穿视野的笔直硬线。必须在 `travel -> 0+` 乘以平滑淡出 `smoothstep(0, 0.45..0.75, travel)`，且倒影光晕必须同时受 `travelFade` 与银幕外距衰减约束。
  - **陷阱 3（雾气/白昼原野无空间受光）**：白昼自然环境在暗调观影/沉浸染光下不能仅做全屏压暗与均一色偏，必须用银幕 3D 矩形面光源照亮近景草叶/地表，并为贴地薄雾与空气散射增加基于距离与视线前向散射的体积受光，雾气才不会发闷死黑。

---

## 4. 毛玻璃取样友好设计

虚拟环境下，播放器全部毛玻璃面板与气泡会通过低频 360° Cubemap 采样当前环境并重投影折射：
- 环境各方向（尤其是水平视平线 `-20° ~ +30°`）应具备层次分明且柔和的色彩梯度，避免大片纯黑死区或高频强闪烁噪点（会导致毛玻璃边缘呼吸闪烁）；
- 所有环境可视物体请保持在默认 Layer（实例化时框架会自动递归移入专用渲染层，供主相机与毛玻璃捕获相机隔离渲染）；
- 环境脚本**不要**修改全局 `RenderSettings.skybox`、`RenderSettings.fog` 或主场景的 `Directional Light` 而不做退出还原；若需要局部参数，请优先通过 `Shader.SetGlobal*`（带环境唯一前缀如 `_Grotto*`、`_Cloud*`、`_Lake*`、`_Wheat*`）并在 `OnDisable()` 清理，确保环境互相切换零串色污染。

---

## 5. Quest 3 性能与内存预算

目标为 Quest 3 在 **60fps 4K/5K 视频播放 + 空间 UI + 环境氛围** 下稳定运行无掉帧：

| 指标 | 推荐预算 | 红线 |
| --- | --- | --- |
| Draw Call | `2 – 8` | `<= 15` |
| 三角形数 | `1万 – 8万` | `<= 15万` |
| 贴图内存 | `<= 8 MB`（优先程序化小噪声图或 ASTC 压缩图） | `<= 24 MB` |
| 额外离屏 RT | `0 – 1` 张（如极光图建议降频至 15–20Hz） | 禁止逐帧全分辨率多 pass |
| 透明 Overdraw | 仅少量小颗粒/局部光柱 | 严禁大面积多层半透明堆叠 |

---

## 6. 净室目录与接入清单（新增一套环境只需 4 步）

1. **目录放置**：
   - 将运行时资产（Prefab、Art、Shaders、运行时脚本）放入 `Assets/Resources/Environments/<env-id>/`（或脚本放 `Assets/ABPlayer/Scripts/Environments/Adapters/`，确保 Prefab 路径可被 `Resources.Load` 按需加载）；
   - **严禁迁入**原工程里的 `Preview/` 预览场景、预览相机脚本、本地示例视频路径或私有机位/IP；
   - 若使用了任何外部 CC0/开源贴图或模型，必须在 `Assets/StreamingAssets/THIRD_PARTY_NOTICES.txt` 登记来源与许可。
2. **实现 Adapter**：
   - 继承 `ABPlayer.VirtualEnvironmentAdapter`，实现 `OnEnvironmentEnter`、`OnEnvironmentFrame`、`OnEnvironmentExit`，把 `EnvironmentFilmFrame` 映射到环境的 Shader 或 Controller。
   - 入场时用 `EnvironmentFilmFrame.ArrivalProgress` 驱动水波、风或光照。该值从 0 增至 1，稳定显示和立即切换时为 1。退出时清理对应的 Shader 全局变量。需要自定义景物出现顺序时，在 `VirtualEnvironmentTransition.Profile` 登记环境 ID，并在 `ABPlayerEnvironmentTransition.shader` 的 `reveal` 中定义顺序。代码雨由框架统一绘制。
3. **生成 Descriptor 并注册到 Catalog**：
   - 创建 `VirtualEnvironmentDescriptor`，配好 ID、中文名、主题色、Prefab 路径、声学混响 `EnvironmentReverbProfile` 和预览图。过渡边缘光使用主题色 `accentColor` 或场景专属光色。
   - 追加到 `Assets/Resources/Environments/VirtualEnvironmentCatalog.asset`。
4. **跑门禁验证**：
   - 执行 `VerifyAndRenderStaticPreviews` + `verify_playmode.py`，确认零 Missing Script、Shader 编译全绿、材质队列自动合规、切换与全景隐退无报错即可上线。
