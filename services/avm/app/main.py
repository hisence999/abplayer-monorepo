# -*- coding: utf-8 -*-
"""FastAPI 应用装配。"""
from __future__ import annotations

import os
import re
import time

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .access import AccessGate
from .api import router
from .quest import router as quest_router
from .folders import router as folder_router
from .config import WEB_DIR, CONFIG_PATH, STAGING, load_config, ensure_access_token, read_only
from . import db as database

app = FastAPI(title="片匣 · 本地 AV 收藏管理", version=__version__, docs_url="/api/docs")

# Staging keeps a writable copy of playback sessions. Real media paths in that
# copy must never be handed to cleanup, scanner, relocation or editing routes.
_STAGED_GET = re.compile(
    r"/api/(?:health|server/info|stats|facets|actresses(?:/\d+)?|tags|collections(?:/\d+)?|"
    r"recent-watch|continue-watching|quest/(?:verify|media/[^/]+(?:/preview\.jpg|/compat/(?:index\.m3u8|status|(?:g\d+_)?seg_\d{5}\.ts))?)|"
    r"movies(?:/recommend|/\d+(?:/similar|/previews|/subtitles|/playback-info|/playback-file)?)?|"
    r"cover/\d+|covers/preview/\d+/[^/]+)"
)


def _staging_allowed(method: str, path: str) -> bool:
    if method in {"GET", "HEAD", "OPTIONS"}:
        return (path in {"/", "/index.html", "/favicon.ico", "/favicon.svg", "/logo.svg", "/logo.png"}
                or path.startswith(("/assets/", "/icons/")) or bool(_STAGED_GET.fullmatch(path)))
    return method == "POST" and bool(re.fullmatch(r"/api/quest/(?:playback/\d+|state/[^/]+)", path))


def _restriction(method, path):
    if STAGING and not _staging_allowed(method, path):
        return "隔离片库只允许浏览与播放"
    if read_only() and method not in {"GET", "HEAD", "OPTIONS"}:
        return "当前为只读验证模式"


def _port():
    return getattr(app.state, "bind_port", None) or os.getenv("AVM_PORT") or load_config()["server"]["port"]


app.add_middleware(AccessGate, port=_port, token=lambda: ensure_access_token(), restriction=_restriction)
app.include_router(router)
app.include_router(quest_router)
app.include_router(folder_router)


def _backup_database() -> None:
    """每日为实际打开的片库做 SQLite 一致性快照，包含尚未合并的 WAL。"""
    try:
        import sqlite3
        from contextlib import closing
        import datetime as _dt
        db = database.DB_PATH.absolute()
        if read_only() or not db.exists():
            return
        stamp = _dt.date.today().strftime("%Y%m%d")
        prefix = f"{db.name}.bak"
        bak = db.with_name(prefix + stamp)
        if not bak.exists():
            with closing(database.connect()) as src, closing(sqlite3.connect(bak)) as dst:
                src.backup(dst)
        # 清理超过 7 天的旧备份
        for old in db.parent.glob(prefix + "????????"):
            try:
                if (not old.name.startswith(prefix) or not old.name[-8:].isdigit()
                        or old.is_symlink() or not old.is_file()):
                    continue
                days = (_dt.date.today() - _dt.date.fromtimestamp(old.stat().st_mtime)).days
                if days > 7:
                    from .file_actions import _send_to_trash
                    _send_to_trash(str(old))
            except Exception:
                pass
    except Exception:
        pass


def _record_version() -> None:
    """把当前程序版本写入 config.json，便于升级时识别与提示。"""
    try:
        data = {}
        if CONFIG_PATH.exists():
            try:
                data = __import__("json").loads(CONFIG_PATH.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        if data.get("app_version") != __version__:
            data["app_version"] = __version__
            CONFIG_PATH.write_text(
                __import__("json").dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except Exception:
        pass


@app.on_event("startup")
def _startup() -> None:
    if STAGING and database.DB_PATH.resolve().parent != CONFIG_PATH.resolve().parent:
        raise RuntimeError("隔离数据库和配置目录不一致")
    database.init_db()
    if read_only():
        return
    if STAGING:
        ensure_access_token()
        return
    _backup_database()
    _record_version()
    ensure_access_token()
    cfg = load_config()
    host = cfg.get("server", {}).get("host", "127.0.0.1")
    if host in ("0.0.0.0", ""):
        print("=" * 48)
        print("远程访问已开启，请在本机设置页查看或重置访问令牌。")
        print("=" * 48)
    _start_auto_scan()


@app.on_event("shutdown")
def _shutdown() -> None:
    from . import quest_compat
    quest_compat.shutdown()


def _start_auto_scan() -> None:
    """后台定时增量扫描：按 library.auto_scan_interval（分钟）轮询媒体库。

    复用 scanner.run_scan(incremental=True) 的增量能力（仅处理新增/变更文件），
    与手动扫描共享 SCAN 锁，避免并发写库冲突。间隔为 0 时不启动。
    """
    import threading

    from . import scanner
    from .api import SCAN

    def _loop() -> None:
        while True:
            interval = int(load_config().get("library", {}).get("auto_scan_interval", 0) or 0)
            if interval <= 0:
                # 未启用：睡眠较长后重试（配置可能在运行时被打开）
                time.sleep(60)
                continue
            # 睡眠间隔（秒），按分钟换算
            time.sleep(interval * 60)
            try:
                if SCAN.running:
                    continue  # 手动扫描进行中，跳过本轮
                if not (load_config().get("library", {}).get("paths") or []):
                    continue  # 还没配置扫描目录
                if not SCAN.start():
                    continue
                def _run():
                    try:
                        scanner.run_scan(
                            reserved=True,
                            progress_cb=SCAN.update,
                            incremental=True,
                            auto_cleanup=None,
                        )
                    except Exception as e:  # noqa: BLE001
                        SCAN.error(str(e))
                        SCAN.finish("自动扫描失败：" + str(e))
                threading.Thread(target=_run, daemon=True).start()
            except Exception:  # noqa: BLE001
                try:
                    SCAN.cancel()
                except Exception:
                    pass

    t = threading.Thread(target=_loop, name="auto-scan", daemon=True)
    t.start()


@app.exception_handler(Exception)
async def _unhandled(request, exc):  # pragma: no cover
    return JSONResponse({"detail": f"服务内部错误：{exc}"}, status_code=500)


@app.get("/")
def index() -> FileResponse:
    # index.html 不缓存，确保前端更新后立即生效（避免用户看到旧版）
    return FileResponse(
        WEB_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


# Vite 构建产物：模块脚本与静态资源位于 /assets 下
# 产物文件名自带 contenthash，可安全长缓存；用自定义 StaticFiles 复用相同策略。
class HashedStaticFiles(StaticFiles):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        # 带 hash 的资源视为不可变，长期缓存；其余不缓存
        if "-" in path.split("/")[-1]:
            resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        else:
            resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/assets", HashedStaticFiles(directory=str(WEB_DIR / "assets")), name="assets")


# 品牌资源：favicon / logo / icons 位于 web_dist 根目录，浏览器标签页、桌面图标、关
# 于页都要用。后端没有把整个 WEB_DIR 挂在根下（仅 / 与 /assets 暴露），这里白名单
# 放行，路径逃逸校验保证只允许 web_dist 内的文件。
_BRAND_MIME = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "logo.svg":    "image/svg+xml",
}
_BRAND_CACHE = "public, max-age=604800"  # 一周：favicon 变化频率低

@app.get("/favicon.ico")
def _favicon_ico() -> FileResponse:
    p = (WEB_DIR / "favicon.ico").resolve()
    return FileResponse(p, media_type="image/x-icon", headers={"Cache-Control": _BRAND_CACHE})

@app.get("/favicon.svg")
def _favicon_svg() -> FileResponse:
    p = (WEB_DIR / "favicon.svg").resolve()
    return FileResponse(p, media_type="image/svg+xml", headers={"Cache-Control": _BRAND_CACHE})

@app.get("/logo.svg")
def _logo_svg() -> FileResponse:
    p = (WEB_DIR / "logo.svg").resolve()
    return FileResponse(p, media_type="image/svg+xml", headers={"Cache-Control": _BRAND_CACHE})

@app.get("/logo.png")
def _logo_png() -> FileResponse:
    p = (WEB_DIR / "logo.png").resolve()
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": _BRAND_CACHE})

# 其余 PWA 图标（apple-touch-icon / icon-192 / icon-512 等）统一走 /icons 子目录
app.mount(
    "/icons",
    StaticFiles(directory=str(WEB_DIR / "icons"), check_dir=False),
    name="icons",
)
