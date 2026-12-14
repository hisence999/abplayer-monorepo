"""Run semi-automated (default) or automated ABPlayer UI visual walkthrough on Quest 3.

Captures Quest 3 OS screenshots, flagged visual issues marked inside the headset HUD,
VrApi 90Hz FPS/Stale metrics, panel-truth.csv spatial telemetry, and runtime logs, then
generates a self-contained HTML inspection report.

Usage:
  py -3 -B Tools/run_ui_visual_audit.py --keep-open
  py -3 -B Tools/run_ui_visual_audit.py --mode auto --no-wait
"""
import argparse
from datetime import datetime
import html
import json
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys

from verify_xr_apk import PACKAGE as DEFAULT_PACKAGE

CHECKPOINT_LABELS = {
    "audit-01-cold-start": "01 · 冷启动近距锚定 (1.15m / 0.58x)",
    "audit-02-head-turn": "02 · [手动] 转头验证空间世界锁定",
    "audit-02-move-drag": "02 · 底部拖拽杆空间移动",
    "audit-03-manual-drag": "03 · [手动] 亲手拖放面板与推远拉近",
    "audit-04-manual-shrink": "04 · [手动] 亲手拉角缩小 (< 0.58x) 与回弹",
    "audit-05-bili-partition": "05 · B站分区标签与选择器",
    "audit-06-settings": "06 · 设置页 (预构建 + 空间音频控件)",
    "audit-07-tasks": "07 · 任务与 3D 缓存管理页",
    "audit-08-local-grid": "08 · 本地片库 4列 3:2 网格",
    "audit-08b-local-facets": "08b · 本地五维筛选弹窗",
    "audit-09-detail-drawer": "09 · 本地影片详情抽屉 (Underlay -5)",
    "audit-09b-lightbox": "09b · 详情剧照全屏灯箱",
    "audit-10-flat-playback": "10 · 平面立体播放 + TopBar 变形 + 字幕",
    "audit-11a-flat-format": "11a · 平面态「格式」浮层 (隐藏 VR 行)",
    "audit-11b-flat-tone": "11b · 平面态「色调」浮层",
    "audit-11c-flat-subtitle": "11c · 平面态「字幕」浮层",
    "audit-11d-flat-brightness": "11d · 亮度与环境光透视调光条",
    "audit-12-manual-transport": "12 · [手动] 拖进度条 + 扳机摇杆切集",
    "audit-13a-immersive-hidden": "13a · 沉浸隐藏态 (零 UI 遮挡)",
    "audit-13b-settings-from-playback": "13b · 播放中直达设置 -> 返回大厅防黑屏",
    "audit-14a-pano-controls": "14a · VR180 全景自动进入与控制栏",
    "audit-14b-pano-format": "14b · Pano 态「格式」浮层 (含 VR 视场/缩放)",
    "audit-14c-pano-tone": "14c · Pano 态「色调」浮层",
    "audit-14d-pano-subtitle": "14d · Pano 态「字幕」浮层 (禁用平面档位提示)",
    "audit-14e-pano-toast": "14e · Pano 态 Toast 提示胶囊",
    "audit-15-manual-pano-drag": "15 · [手动] VR180 环视 + 握把拖视角",
    "audit-16-manual-pano-clean": "16 · [手动] 隐藏 Pano 控制栏 + 字幕归位",
    "audit-17-final-catalog": "17 · 退出全景回到目录大厅",
}


def pick_quest_serial(adb, requested):
    lines = subprocess.check_output([adb, "devices"], text=True).splitlines()[1:]
    online = [line.split()[0] for line in lines if len(line.split()) >= 2 and line.split()[1] == "device"]
    if requested:
        if requested not in online:
            raise SystemExit(f"Requested ADB device '{requested}' is not online. Online: {online}")
        return requested
    if not online:
        raise SystemExit("No Quest 3 connected via ADB. Connect USB or ADB Wi-Fi first.")
    usb = [s for s in online if ":" not in s]
    return usb[0] if usb else online[0]


def parse_vrapi_samples(text):
    samples = []
    for line in text.splitlines():
        m = re.search(r"\bFPS=(\d+)/(\d+)", line)
        if not m:
            continue
        item = {"fps": int(m.group(1)), "hz": int(m.group(2)), "raw": line.strip()}
        for key, pat in (
            ("prdMs", r"\bPrd=(\d+)ms"),
            ("tear", r"\bTear=(\d+)"),
            ("early", r"\bEarly=(\d+)"),
            ("stale", r"\bStale=(\d+)"),
            ("cpuLvl", r"\bCPU\d+/GPU=(\d+)/(\d+)"),
            ("appTimeMs", r"\bApp=(\d+\.\d+)ms"),
        ):
            hit = re.search(pat, line)
            if not hit:
                continue
            if key == "cpuLvl":
                item["cpuLevel"] = int(hit.group(1))
                item["gpuLevel"] = int(hit.group(2))
            elif key == "appTimeMs":
                item[key] = float(hit.group(1))
            else:
                item[key] = int(hit.group(1))
        samples.append(item)
    return samples


def percentile(values, pct):
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * pct))))
    return ordered[idx]


def build_html_report(report_dir, run_dir, summary, result):
    flagged = [s.get("details", {}) for s in result.get("steps", []) if s.get("name") == "audit-flagged-issue"]
    issue_cards = []
    for idx, info in enumerate(flagged, start=1):
        ckpt = info.get("checkpoint", "")
        h_img = run_dir / f"headset-{ckpt}.png"
        u_img = run_dir / f"{ckpt}.png"
        chosen = h_img if h_img.is_file() else (u_img if u_img.is_file() else None)
        rel = chosen.relative_to(report_dir).as_posix() if chosen else ""
        meta = f"节点：{info.get('stepTitle', info.get('stepId', ''))} · 缩放 {info.get('panelScale', 0):.2f}x · 距离 {info.get('panelDistance', 0):.2f}m · Pano={info.get('inPano', False)}"
        img_html = (
            f'<a href="{html.escape(rel)}" target="_blank"><img src="{html.escape(rel)}" alt="{html.escape(ckpt)}"></a>'
            if rel else '<div class="missing">未采集到此问题截图</div>'
        )
        issue_cards.append(
            f'<div class="card issue-card"><div class="card-head"><strong>★ 视觉问题 #{idx} · {html.escape(info.get("stepTitle", ckpt))}</strong>'
            f'<span class="tag issue-tag">头显标记</span></div><div class="issue-meta">{html.escape(meta)}</div>{img_html}</div>'
        )

    issue_section = ""
    if issue_cards:
        issue_section = (
            f'<h2 class="issue-heading">★ 你在头显中标记的视觉问题 ({len(issue_cards)})</h2>'
            f'<div class="grid" style="margin-bottom:28px">{"".join(issue_cards)}</div>'
        )

    cards = []
    for key, label in CHECKPOINT_LABELS.items():
        headset_img = run_dir / f"headset-{key}.png"
        unity_img = run_dir / f"{key}.png"
        chosen = headset_img if headset_img.is_file() else (unity_img if unity_img.is_file() else None)
        if not chosen:
            continue
        rel = chosen.relative_to(report_dir).as_posix()
        src_kind = "头显实录 (OS)" if chosen == headset_img else "Unity 视角"
        cards.append(
            f'<div class="card"><div class="card-head"><strong>{html.escape(label)}</strong>'
            f'<span class="tag">{html.escape(src_kind)}</span></div>'
            f'<a href="{html.escape(rel)}" target="_blank"><img src="{html.escape(rel)}" loading="lazy" alt="{html.escape(key)}"></a></div>'
        )

    perf = summary.get("performance", {})
    passed = summary.get("verificationPassed", False)
    badge_cls = "ok" if passed else "fail"
    badge_txt = "PASSED · 巡检完成" if passed else f"FAILED · {summary.get('error') or '检查未通过'}"
    log_excerpt = html.escape("\n".join(summary.get("runtimeErrors", [])[-40:]) or "(无 Unity Error / Exception)")

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>ABPlayer Quest 3 UI 视觉与性能巡检报告</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;background:#0f1218;color:#e8edf5;margin:0;padding:24px}}
h1{{margin:0 0 8px;font-size:22px}} h2{{font-size:16px;margin:22px 0 12px}}
.sub{{color:#9aa7bd;margin-bottom:16px;font-size:13px}}
.badge{{display:inline-block;padding:6px 12px;border-radius:999px;font-weight:700;font-size:13px;margin-bottom:16px}}
.badge.ok{{background:#0e5f44;color:#b7ffdf}} .badge.fail{{background:#6e1d1d;color:#ffd0d0}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:24px}}
.m{{background:#181d27;border:1px solid #273042;border-radius:12px;padding:12px 14px}}
.m .k{{color:#93a2ba;font-size:12px}} .m .v{{font-size:20px;font-weight:700;margin-top:4px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px}}
.card{{background:#161b24;border:1px solid #263042;border-radius:14px;overflow:hidden}}
.issue-card{{border:2px solid #e05a47}} .issue-heading{{color:#ff8f80}}
.issue-meta{{padding:8px 14px;font-size:12px;color:#ffd2c9;background:#261618}}
.card-head{{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;font-size:13px;border-bottom:1px solid #232c3d}}
.tag{{background:#243045;color:#bcd2f4;padding:2px 8px;border-radius:999px;font-size:11px}}
.issue-tag{{background:#7a2118;color:#ffd2cc}}
.card img{{width:100%;display:block;background:#05070a}} .missing{{padding:48px;text-align:center;color:#7f8da6}}
pre{{background:#121620;border:1px solid #253044;border-radius:12px;padding:14px;overflow:auto;font-size:12px;line-height:1.45;color:#ffd2cc}}
</style></head><body>
<h1>ABPlayer Quest 3 UI 视觉与性能巡检报告 ({html.escape(summary['mode'])})</h1>
<div class="sub">时间：{html.escape(summary['timestamp'])} · 设备：{html.escape(summary['serial'])} · APK SHA256：{html.escape(summary.get('apkSHA256', '')[:12])}</div>
<div class="badge {badge_cls}">{html.escape(badge_txt)}</div>
<div class="metrics">
  <div class="m"><div class="k">中位帧率 (Median FPS)</div><div class="v">{perf.get('medianFps', 'N/A')}</div></div>
  <div class="m"><div class="k">1% Low / 最低帧率</div><div class="v">{perf.get('p01Fps', 'N/A')} / {perf.get('minFps', 'N/A')}</div></div>
  <div class="m"><div class="k">90Hz 刷新率占比</div><div class="v">{perf.get('hz90Ratio', 'N/A')}</div></div>
  <div class="m"><div class="k">VrApi 采样 / Stale 掉帧</div><div class="v">{perf.get('sampleCount', 0)} / {perf.get('totalStale', 0)}</div></div>
  <div class="m"><div class="k">头显标记视觉问题</div><div class="v">{len(flagged)}</div></div>
  <div class="m"><div class="k">Unity 异常 / 截图数</div><div class="v">{len(summary.get('unityExceptionTypes', []))} / {summary.get('headsetScreenshotCount', 0)}</div></div>
</div>
{issue_section}
<h2>全流程巡检截图 ({len(cards)})</h2>
<div class="grid">{''.join(cards)}</div>
<h2>运行时错误日志摘录 (Unity:E / Crash)</h2>
<pre>{log_excerpt}</pre>
</body></html>"""
    out = report_dir / "visual-audit-report.html"
    out.write_text(doc, encoding="utf-8")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=("guided", "auto"), default="guided",
                        help="guided = 混合半自动(头显中文引导+真实手柄体验核心交互); auto = 全自动回放")
    parser.add_argument("--adb", default=shutil.which("adb") or "adb")
    parser.add_argument("--serial", help="Specific ADB serial (defaults to USB Quest 3 if present)")
    parser.add_argument("--apk", type=Path, help="Optional Debug APK to install before running")
    parser.add_argument("--package", default=DEFAULT_PACKAGE)
    parser.add_argument("--out", type=Path, help="Dedicated output folder outside the Unity project")
    parser.add_argument("--no-wait", action="store_true", help="Start immediately without waiting for Enter confirmation")
    parser.add_argument("--keep-open", action="store_true", help="Keep ABPlayer open on headset after walkthrough")
    args = parser.parse_args()

    preset = "guided-audit" if args.mode == "guided" else "ui-audit"
    tools_dir = Path(__file__).resolve().parent
    project_dir = tools_dir.parent
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_dir = (args.out.resolve() if args.out else project_dir.parent / ".tmp" / f"ui-visual-audit-{stamp}")
    if report_dir == project_dir or project_dir in report_dir.parents or report_dir in project_dir.parents:
        parser.error("--out must be outside the Unity project")
    report_dir.mkdir(parents=True, exist_ok=True)
    runs_dir = report_dir / "runs"
    runs_dir.mkdir(exist_ok=True)

    serial = pick_quest_serial(args.adb, args.serial)
    adb = [args.adb, "-s", serial]
    print(f"[VisualAudit] Mode          : {args.mode} ({preset})")
    print(f"[VisualAudit] Target Quest 3: {serial}")
    print(f"[VisualAudit] Output folder : {report_dir}")

    if not args.no_wait:
        print("\n============================================================")
        if args.mode == "guided":
            print("【半自动引导模式】请戴上 Quest 3 头显并拿好手柄：")
            print("  · 静态页面与弹窗会自动切换展示并录屏（下方悬浮条可随时「暂停查看」或「标个问题」）")
            print("  · 到转头锁定 / 拖放 / 缩小(<0.58x) / 进度条+扳机摇杆 / Pano 握把拖视角时，")
            print("    会自动交还真实手柄，按头显提示亲手操作完成即自动推进（也可点「下一步」）。")
        else:
            print("【全自动模式】请戴上 Quest 3 头显观看全流程自动演练。")
        print("============================================================")
        input("戴好头显后按 Enter 键立即开始 >> ")

    log_start = subprocess.check_output([*adb, "shell", "date", "+%m-%d %H:%M:%S.000"], text=True).strip()
    cmd = [
        sys.executable, "-B", str(tools_dir / "replay_quest.py"),
        "--adb", args.adb,
        "--serial", serial,
        "--package", args.package,
        "--preset", preset,
        "--headset-captures",
        "--out", str(runs_dir),
    ]
    if args.apk:
        cmd.extend(["--apk", str(args.apk.resolve())])
    if args.keep_open:
        cmd.append("--keep-open")

    print("[VisualAudit] Launching walkthrough on Quest 3...", flush=True)
    rc = subprocess.call(cmd)

    run_dirs = sorted([p for p in runs_dir.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
    run_dir = run_dirs[0] if run_dirs else runs_dir
    result_path = run_dir / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {"passed": False, "error": "result.json missing"}

    vrapi_raw = subprocess.run(
        [*adb, "logcat", "-b", "main", "-d", "-T", log_start, "-s", "VrApi:I"],
        capture_output=True, text=True, errors="replace", check=False
    ).stdout
    runtime_raw = subprocess.run(
        [*adb, "logcat", "-b", "main", "-d", "-T", log_start, "-s", "Unity:W", "Unity:E", "PlayerAPI:I", "AndroidRuntime:E", "DEBUG:F"],
        capture_output=True, text=True, errors="replace", check=False
    ).stdout
    (report_dir / "vrapi.log").write_text(vrapi_raw, encoding="utf-8")
    (report_dir / "runtime.log").write_text(runtime_raw, encoding="utf-8")

    truth_remote = f"/sdcard/Android/data/{args.package}/files/panel-truth.csv"
    truth_local = report_dir / "panel-truth.csv"
    pull = subprocess.run([*adb, "pull", truth_remote, str(truth_local)], capture_output=True, check=False)
    has_truth = pull.returncode == 0 and truth_local.is_file()

    vrapi_samples = parse_vrapi_samples(vrapi_raw)
    if vrapi_samples:
        fps_vals = [s["fps"] for s in vrapi_samples]
        hz_vals = [s["hz"] for s in vrapi_samples]
    else:
        fallback_samples = result.get("appFrameRateSamples") or []
        fps_vals = [int(s["fps"]) for s in fallback_samples if "fps" in s]
        hz_vals = [int(s["refreshHz"]) for s in fallback_samples if "refreshHz" in s]
    hz90 = sum(1 for hz in hz_vals if hz == 90)
    perf = {
        "sampleCount": len(fps_vals),
        "medianFps": round(statistics.median(fps_vals), 1) if fps_vals else None,
        "minFps": min(fps_vals) if fps_vals else None,
        "p01Fps": percentile(fps_vals, 0.01),
        "hz90Ratio": f"{(100.0 * hz90 / len(hz_vals)):.1f}%" if hz_vals else "N/A",
        "totalStale": sum(s.get("stale", 0) for s in vrapi_samples),
        "totalEarly": sum(s.get("early", 0) for s in vrapi_samples),
        "maxGpuLevel": max((s.get("gpuLevel", 0) for s in vrapi_samples), default=None),
        "maxCpuLevel": max((s.get("cpuLevel", 0) for s in vrapi_samples), default=None),
    }

    error_lines = [line for line in runtime_raw.splitlines() if re.search(r"\bE\s+(Unity|AndroidRuntime)\b|Exception:|FATAL", line)]
    headset_shots = sorted(run_dir.glob("headset-audit-*.png"))
    issue_shots = sorted(run_dir.glob("headset-issue-*.png"))
    summary = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "mode": args.mode,
        "preset": preset,
        "serial": serial,
        "package": args.package,
        "apkSHA256": result.get("apkSHA256", ""),
        "passed": bool(result.get("passed")),
        "verificationPassed": bool(result.get("verificationPassed") and rc == 0),
        "stage": result.get("stage"),
        "error": result.get("error"),
        "unityExceptionTypes": result.get("unityExceptionTypes", []),
        "headsetScreenshotCount": len(headset_shots),
        "flaggedIssueCount": len(issue_shots),
        "panelTruthPulled": has_truth,
        "performance": perf,
        "runtimeErrors": error_lines[-80:],
        "runDirectory": str(run_dir),
    }
    (report_dir / "audit-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    html_report = build_html_report(report_dir, run_dir, summary, result)

    print("\n================ VISUAL AUDIT SUMMARY ================")
    print(f"Status          : {'PASS' if summary['verificationPassed'] else 'FAIL'} (mode={args.mode}, stage={summary['stage']}, error={summary['error']})")
    print(f"FPS (med/1%/min): {perf['medianFps']} / {perf['p01Fps']} / {perf['minFps']}  |  90Hz={perf['hz90Ratio']}  |  Stale={perf['totalStale']}")
    print(f"Flagged Issues  : {summary['flaggedIssueCount']} (highlighted at top of HTML report)")
    print(f"Unity Exceptions: {summary['unityExceptionTypes']}")
    print(f"Headset Captures: {summary['headsetScreenshotCount']}")
    print(f"Panel Truth CSV : {truth_local if has_truth else 'not found'}")
    print(f"HTML Report     : {html_report}")
    print("======================================================")
    return 0 if summary["verificationPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
