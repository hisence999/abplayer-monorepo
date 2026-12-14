# ABPlayer 分发版

先读 [总纲](docs/blueprint/00-INDEX-AND-CONTRACTS.md) 和对应波次施工卡。跨端身份以 `contracts/schema_version.json` 为准，协议 2，Android applicationId 为 `com.abplayer.vr`。Java/JNI 类名与 Android 包身份分开维护。

- `desktop/` 为 Go 桌面，`services/avm/`（含 web_src、web_dist）和 `services/spatial/` 为内嵌服务唯一源码。修改前端后在 web_src 运行 `npm run build`，同步审核 web_dist。禁止手工复制服务。
- `quest-apk/` 为 Unity Android 工程，使用独立 Library，一次仅运行一个 Unity。资源与 .meta 一起维护，保留原 GUID。
- 分发数据默认在 `%LOCALAPPDATA%\ABPlayer`。本地开发先在当前 PowerShell 执行 `. ./scripts/dev_env.ps1`，将 `ABPLAYER_DATA_DIR` 指向仓外同级 `abplayer-data`（config、avm、spatial/cache、spatial/models、venvs、logs）。开发仅用空库、合成媒体和独立端口 18770/18790。禁止读写旧库、连接旧服 8770/8790、修改旧工作区或覆盖自用包。
- 本机文件清理使用 Windows 回收站（Microsoft.VisualBasic.FileIO 的 SendToRecycleBin 或 Unity MoveAssetToTrash）。禁用 rm 和永久删除。凭据、私钥、数据库、缓存、服务权重与构建产物禁止入库。
- Tier 1 在 Windows 以 Python 3.11、Go 和支持 race 的 MinGW、.NET 10 SDK、uv、Node/npm、FFmpeg、PowerShell 7、匹配 ProjectVersion 的 Unity Android 工具链执行。按模块 requirements 安装测试依赖（含 pytest、pytest-asyncio、httpx），可用 `ABPLAYER_TEST_PYTHON` 指定解释器，`UNITY_EDITOR` 指定 Unity.exe。默认查找同级 abplayer-data/venvs/tier1 与 .toolchain/Unity。
- CUDA 测试使用仓外 `abplayer-data/spatial/vendor/nunif`、`abplayer-data/spatial/models/iw3/pretrained_models/hub` 的本地依赖和权重。Silero VAD 测试使用 `abplayer-data/venvs/subtitles`。可用 `SPATIAL_NUNIF_DIR`、`NUNIF_HOME`、`SPATIAL_SUBTITLE_PYTHON` 覆盖。测试库和媒体使用 logs 下的独立临时目录，失败时保留诊断信息，排查后移入回收站。

在根目录依次执行以下命令。

```powershell
py -3 scripts/export_services.py --pack-embed --verify-clean
py -3 scripts/verify_all.py
pwsh -NoProfile -File scripts/build_desktop.ps1 -SkipExport -SkipTests
```

- `scripts/build_apk.ps1 -BaselineCheck` 试编并验签，保留 versionCode。去掉开关后成功才持久化递增。发布签名与密钥管理按 Wave 3 执行。
- Tier 2 由 Quest 真机验证，Tier 3 由用户佩戴验收。Tier 4A 在隔离快照只读验证真实媒体，通过后才进入 Tier 4B 备份和切换。离线测试不替代真机和发布验收。
