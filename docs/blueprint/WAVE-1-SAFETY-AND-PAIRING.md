# Wave 1 施工卡：P0 数据安全止损 + 服务底座 + 设备配对与凭据闭环（v1.2）

> **前置条件**：Wave 0 已打基线 commit；执行前先读 `00-INDEX-AND-CONTRACTS.md`（契约 A、B、三阶段隔离规则、禁区 1–3）。
> **波次目标**：彻底根治物理误删与扫描误标、落地服务归属保护、**同步完成 AVM 与 Spatial 的基础身份/健康/注销契约**、打通 ADB/LAN 配对闭环与凭据隔离。
> **并行组织**：主代理先锁定契约 A/B → **4 路子代理严格按目录并行**（`services/avm/`、`services/spatial/`、`desktop/`、`quest-apk/`，零交叉写入）→ 主代理集成联调与验收。

---

## 轨道 A：AVM 全入口防误删、扫描保护与基础契约（独占 `services/avm/`）

### W1-A1 全入口物理删除彻底重构（P0 最高优）
- **涉及文件**：`web_src/src/views/maintenance/StorageHealthTab.vue:69-84`、`app/dedupe.py:115-186, 426-535`、`app/api.py:2311-2320`
- **硬协议与安全约束**：
  1. **删除记录与删除文件彻底分离**：拆分 `POST /api/files/delete-records`（仅删 DB 缺失记录，绝不碰磁盘）与 `POST /api/files/delete`（入参强制 `target_file_ids: list[int]` + `to_recycle_bin: bool = True`）。
  2. **所有物理删除入口（含 `cleanQuality`、精确去重 `keepFile('exact')`、版本去重 `keepFile('version')`）必须提交明确 `target_file_ids`**，后端**严禁**根据单个 `keep_file_id` 隐式扩大删除范围。
  3. **无效指纹硬闸 + 内容校验**：`quick_hash` 为 `0`/NULL 直接拒绝参与精确去重（HTTP 400）；精确重复判定除大小和 `quick_hash` 外必须补齐完整内容校验（如全量或首中尾+SHA-256 哈希核验）。
  4. **回收站与原子一致性**：默认走系统回收站（`delete_to_recycle_bin=True`），回收失败**严禁静默降级 `os.remove()`**；逐文件返回 `deleted_ids` 与 `failed: [{id, path, error}]`，删除失败的文件**必须保留原 DB 记录**不得标 `missing=1`。
  5. **前端定点更新**：仅更新 `StorageHealthTab.vue` 中 `cleanQuality()` 与 `keepFile()` 的请求与删除前预览弹窗（展示实际目标路径、文件数、总容量），不换整套前端；依托 Wave 0 的 `npm ci` 辅助重编 `web_dist`，核对产出 JS 不再包含 `{kind:"exact", keep_file_id: ..., delete_files: true}`。
- **验收用例（隔离合成库，严禁碰真实媒体）**：
  1. 3 条 `quick_hash=0` 且 `size` 相同记录（1 missing + 2 live），删缺失记录仅清 DB，2 条 live 完好无损。
  2. 同影片 3 个版本，勾选删 1 个劣质版，其余 2 个版本均保留。
  3. 大小与 `quick_hash` 相同但完整内容不同的 2 个文件，拒绝认定为精确重复。
  4. 模拟部分文件回收失败（只读/占用），返回逐文件结果且失败项 DB 记录未被标缺失。

### W1-A2 扫描路径规范化、异常容错与取消止损
- **涉及文件**：`app/scanner.py:38-41, 124-157`、`app/store.py:314-361`、`app/roots.py:55-72`、`app/main.py:191-195`、`app/jobs.py:53`
- **核心约束**：
  1. 统一 Windows 路径标准化 `norm_win_path(p)`（`normcase + normpath + '/'`），`alive_paths` 与库内路径按标准化键比对。
  2. 子目录捕获 `PermissionError`/`OSError` 时记入 `incomplete_dirs`，其下旧记录**禁止标缺失与清理**；低于 `min_size_mb` 过滤跳过的既有记录不得误判消失。
  3. 扫描主循环周期检查 `SCAN.is_cancelled()`，取消后立即中止并**严禁进入 `prune_missing()`**。
  4. `main.py:194` 定时扫描遵守用户配置的 `auto_cleanup`，不再硬编码 `True`。

### W1-A3 令牌日志源头脱敏与契约 A 基础健康接口
- **涉及文件**：`app/main.py:153-158`、`app/cli.py:187-188, 215`、`app/api.py:1924, 2380`
- **核心约束**：
  1. 移除 `main.py:156` (`print("  " + tok)`) 与 `cli.py:188` 的完整令牌明文 stdout 打印（改为脱敏提示）。
  2. 持久化 `library_id`（UUID）到开发/目标库元数据（支持只读兼容模式不写库）；`GET /api/health` 按契约 A 返回 `ok`、`library_id`、`db_path`、`bind_scope`（区分 `lan`/`loopback`）。

---

## 轨道 B：Spatial 基础身份、健康与注销接口（独占 `services/spatial/`）

> **解决依赖错位**：Wave 1 桌面端就需要校验 `library_id` 与调用 Cookie 注销接口，因此基础契约在 Wave 1 先落地，Wave 2 再叠加 GPU 线程保护与指标快照。

### W1-B1 Spatial 契约 A 基础健康与片库校验
- **涉及文件**：`spatial_3d_server/sources.py:24-49`、`spatial_3d_server/app.py:211-220`、`spatial_3d_server/subtitles/jobs.py:61-82`
- **核心约束**：
  1. 启动读取 `SPATIAL_AVM_DB`、`SPATIAL_AVM_LIBRARY_ID`、`SPATIAL_DATA_DIR`，校验目标 DB 中的 `library_id` 与传入值一致并在 `GET /api/spatial/health` 返回 `avm_db_path`、`avm_library_id`、`avm_library_match`。
  2. 在 `/health` 暴露基础 `capabilities`（当前可用字幕模型与 `bilingual_translate: false`），并把 0 字节 `model.bin` 校验先行纳入 `jobs.py`（模型文件大小必须 > 0 才算已安装）。

### W1-B2 Spatial 凭据注销接口与落盘加固
- **涉及文件**：`spatial_3d_server/app.py:714-735`、`spatial_3d_server/online_feeds.py:455-582`
- **核心约束**：
  1. 新增 `POST /api/spatial/auth/clear`，彻底删除 `auth_cookies.json`、`cookies_bilibili.txt`、`cookies_bilibili.run.txt` 并清空内存态。
  2. 收紧 Cookie 文件访问权限（Windows 用户独占 ACL / 优先 DPAPI 保护），且绝不在日志输出 Cookie 原文。

---

## 轨道 C：桌面服务归属、设备选择、配对闭环与凭据隔离（独占 `desktop/`）

### W1-C1 服务归属隔离与 `portkill` Fail-Closed 修复
- **涉及文件**：`main.go:31-33`、`uiapp/app.go:219-220`、`internal/avm/manager.go:256-279`、`internal/spatial/manager.go:206-227`、`internal/adb/portkill.go:59-87`
- **核心约束**：
  1. 为两套 Manager 建立显式 `ownership`（`none | managed | external`）并记录桌面亲手拉起的 `managedPID` 与进程指纹。
  2. 桌面退出 `Shutdown()` **只关闭 `ownership == managed` 且归属验证通过的子进程**；`external` 服务只连只看，退出绝不 `taskkill`。
  3. 修复 `portkill.go:73`：`if name == "" || !allowed` 直接拒绝强杀（fail-closed）；停止外部服务仅在用户显式点击并二次确认后执行。

### W1-C2 托管启动绑定唯一片库与环境参数
- **涉及文件**：`internal/avm/manager.go:207-215`、`internal/spatial/manager.go:154-165`、`internal/config/config.go:22-39`
- **核心约束**：
  1. `Settings` 明确配置 `DataRoot`（业务默认 `%LOCALAPPDATA%\ABPlayer`，开发期由 `ABPLAYER_DATA_DIR` 覆盖）与 `AvmDbPath`；启动 Spatial 时显式注入 `SPATIAL_AVM_DB`、`SPATIAL_AVM_LIBRARY_ID`、`SPATIAL_DATA_DIR` 与经验证的 `SPATIAL_SUBTITLE_MODEL`。
  2. 探活校验 AVM 与 Spatial 的 `library_id` 一致性，若 `avm_library_match == false` 或 AVM `bind_scope == "loopback"` 顶部明确告警并阻止错误下发。

### W1-C3 ADB 参数转义、多设备选择与新分发包名安装校验
- **涉及文件**：`internal/adb/adb.go:52-70, 200-216`、`uiapp/app.go:342-349, 706-743`、`internal/config/config.go:17`
- **核心约束**：
  1. 目标安装与唤起包名统一采用全新分发包名 **`com.abplayer.vr`**（与自用 `com.abplayer.xr` 彻底隔离并存，零覆盖冲突）；`adb.go:201-208` 对远端 `sh` 的 `uri` 与包名做 POSIX 单引号转义，确保 `&code=` 完整送达 APK。
  2. 识别 Quest 设备特征（`Quest` / `eureka` / `panther`），支持多设备下拉选择并持久化 `TargetDeviceSerial`；安装与下发全程绑定同一序列号；安装前后核对包名与 `dumpsys package com.abplayer.vr` 真实 `versionCode`/`versionName`。

### W1-C4 配对回执契约 B 与会话代次防覆盖
- **涉及文件**：`internal/syncpush/pairing.go:83-84, 167-175, 205-215`、`uiapp/app.go:1010-1082`
- **核心约束**：
  1. 按契约 B 拆分 `pairing_generation`（桌面内 `uint64`）、`session_id`（两端共享）、`desktop_id`（持久 UUID）与 `desktop_name`（友好主机名），写入 `protocol_version: 2`。
  2. 修复 `pairing.go:167-170, 209-211`：非法 JSON 返回 `invalid_ack`，超时未收 `/ack` 返回 `unconfirmed`，`ok` 一律 `false`；兼容旧版 APK（`protocol_version < 2`）时不伪造逐项验证成功。
  3. ADB 路径补上 `ack.OK` 判断、LAN 路径补上失败展示；所有异步回调写回 `pushDone`/`pushStatus`/notice 前持锁校验 `a.activePairingGen == gen` 与 `ack.SessionID`。

### W1-C5 凭据来源绑定、日志脱敏、注销联动与并发修复
- **涉及文件**：`uiapp/app.go:356-368, 456-460, 912-914, 970-983`、`uiapp/page_sync.go:223-238`、`internal/avm/manager.go:531-537`、`internal/spatial/manager.go:184`
- **核心约束**：
  1. `resolvedAvmTokenLocked()` 仅当目标 origin 与本机 AVM origin 完全一致才附本机令牌；本地 AVM 离线或换目录即清 `a.avmInfo`。
  2. 抽取统一日志脱敏器接入 AVM 与 Spatial 两个 Manager（覆盖 `access_token`、`x-access-token`、`authorization`、`sessdata`、`bili_jct`、独立长十六进制令牌行）。
  3. 修复 `app.go:912-914` 无锁读 `a.spatialOnline` 的数据竞争；扫码登录不再静默向 Spatial 推明文 Cookie（改由用户明确触发）；`ClearBiliSession()` 支持同步调用 Spatial `POST /api/spatial/auth/clear`。

---

## 轨道 D：APK 配对契约 B、首连确认与加密存储（独占 `quest-apk/`）

### W1-D1 配对部分失败修复与首连信任确认
- **涉及文件**：`Assets/ABPlayer/Scripts/ExternalPlaybackBridge.cs:397-543`、`Assets/Plugins/Android/AbPlayerActivity.java:233-319`
- **核心约束**：
  1. 按契约 B 逐项验证 `avm`、`spatial`、`bilibili`，原样回传 `protocol_version: 2`、`session_id` 与 `results`；仅全部请求项 `saved && verified` 才设 `ok: true, status: "applied"`，否则 `ok: false, status: "partial"`。
  2. 首次遇陌生 `desktop_id` 或变更已有服务器 origin 时，在头显弹出确认框（展示目标地址与同步项），拒绝即回传 `status: "rejected"`；同一可信电脑后续同步可轻提示放行。
  3. `AbPlayerActivity.java` 丢弃非法 DeepLink 时向 Unity 传出可见错误提示。

### W1-D2 AVM 令牌迁移至 Android Keystore 加密存储 + 新分发包名与独立 DeepLink Scheme
- **涉及文件**：`Assets/ABPlayer/Scripts/ConnectionSettings.cs:10, 80, 113-118`、`Assets/Plugins/Android/BiliAccountBridge.java:30-100`、`ProjectSettings/ProjectSettings.asset:145, 168-178`、`Assets/Plugins/Android/LauncherManifest.xml:88-93`
- **核心约束**：
  1. 复用 Keystore AES-256-GCM 封装加密保存 `avm_token`，迁移并清理旧 `PlayerPrefs` 明文键。
  2. 将新仓 `applicationIdentifier.Android` 切换为全新分发包名 **`com.abplayer.vr`**（并调整独立 DeepLink scheme 或确保与自用 `com.abplayer.xr` 并存时零误唤起、零覆盖风险），接入 `scripts/build_apk.ps1` 自动递增 `AndroidBundleVersionCode`。

---

## Wave 1 分级验收清单

- **Tier 1（必须全绿）**：
  - `services/avm/tests/test_dedupe_safety.py` 通过 4 项防误删与扫描保护用例；
  - `services/spatial` 新增 `/health` 片库校验与 `/auth/clear` 单测通过；
  - `cd desktop; go test -race ./... && go vet ./...` 通过（覆盖外部服务不强杀、`portkill` 空名拒杀、ADB 单引号 `&code=`、非法/超时/过期回执、异源令牌不泄露、多行脱敏）；
  - `scripts/build_apk.ps1` 验证自动递增 `versionCode` 且产出包体校验通过。
- **Tier 2（Quest 3 在线则即刻验证，离线则挂待验清单）**：
  - 桌面选定目标序列号安装新版 APK 并验证安装前后版本递增；
  - 实测 ADB 与 LAN 配对：验证首连确认框、故意传错 Cookie 时桌面准确显示 `partial` 并可单项重试。
- **通过后提交**：`feat(wave1): harden AVM deletion safety, service ownership, and pairing protocol v2`
