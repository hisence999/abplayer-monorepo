# AB Player 分发版 Quest 工程

遵守[根目录规范](../AGENTS.md)和[跨端契约](../docs/blueprint/00-INDEX-AND-CONTRACTS.md)。Unity 工程路径为 `quest-apk/`，Editor 版本见 `ProjectSettings/ProjectVersion.txt`。Android applicationId 取自 [schema_version.json](../contracts/schema_version.json)，Java 类和 JNI 导出沿用 `com.abplayer.xr` 命名空间，外播入口保留 `abplayer://play`。

## 构建和验证

- 本工程独享 `Library/`，禁止链接到自用工程或并发运行 Unity。主控在仓库根目录按 Tier 1 流程串行执行。独立验证时用 `ABPLAYER_VERIFY_SCRATCH` 指向仓外专用目录。
- 在本目录可执行 `py -3 -B Tools/DepthEngine/build.py test`、`py -3 -B Tools/VulkanSurface/tests/run.py "<Editor/Data>" --cxx "<g++.exe>"`、`pwsh -NoProfile -File Tools/SpatialAudio/run-tests.ps1`。
- 从仓库根目录运行 `py -3 scripts/verify_all.py --only unity`，使用合成媒体和回环服务运行静态检查及 PlayMode 片库与外观测试。构建及验签使用根级 `scripts/build_apk.ps1`。

## 变更边界

- 禁止引入逆向提取工具或原厂提取资产。保留资源及脚本的原始 .meta GUID，重命名序列化字段时使用 `FormerlySerializedAs`。禁止永久删除文件，按根规范回收。
- 保持 DevAgent 禁用。Meta SDK 会写入本机地址和访问令牌，构建时还会移除设置资产。根级批处理入口通过 `scripts/unity_batch.py` 恢复脱敏模板及原 .meta。手动打开 Editor 后也须检查该文件，禁止提交本机地址、令牌或用户设置。
- 修改 `Assets/Scenes/`、`Assets/Prefabs/`、`Assets/Plugins/Android/`、`Tools/VulkanSurface/`、`Assets/Editor/`、`Tools/verify_*.py` 须独立复核序列化引用、JNI 签名、构建回调和断言。
