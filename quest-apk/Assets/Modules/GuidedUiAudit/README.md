# GuidedUiAudit (Removable Debug Module)

Self-contained semi-automated & automated Quest 3 UI visual walkthrough module.

- **Build stripping**: Wrapped in `#if UNITY_EDITOR || DEVELOPMENT_BUILD` — compiles to **0 bytes** in Release builds.
- **Zero production coupling**: Registers itself into `XrReplay` via `[RuntimeInitializeOnLoadMethod]` delegate registry (`XrReplay.RegisterExternalPreset`). No script in `Assets/ABPlayer/Scripts/` references `ABPlayer.GuidedUiAudit`.
- **Safe 1-step removal**: Move `Assets/Modules/GuidedUiAudit` (and `.meta`) + `Tools/run_ui_visual_audit.py` to the Recycle Bin. Production builds and existing `XrReplay` presets continue to compile and pass untouched.
