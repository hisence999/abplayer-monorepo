import hashlib
import json
import os
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Tuple

from .db import query_all


def _file_rows(conn):
    sql = (
        "SELECT f.id, f.path, f.filename, f.size, f.mtime, f.part, f.movie_id, f.quick_hash, "
        "m.code, m.title, m.resolution "
        "FROM movie_files f JOIN movies m ON m.id = f.movie_id "
        "WHERE f.missing = 0"
    )
    return query_all(conn, sql)


_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_reparse(path: str, cache: dict) -> bool:
    cached = cache.get(path)
    if cached is not None:
        return cached
    try:
        attr = getattr(os.lstat(path), "st_file_attributes", 0) or 0
        cached = bool(attr & _REPARSE) or os.path.islink(path)
    except OSError:
        cached = False
    cache[path] = cached
    return cached


def _is_link_path(path: str, cache: Optional[dict] = None) -> bool:
    """符号链接，或路径上某一级目录是联接。硬链接、盘符映射不算。

    盘符映射（X:\\ → \\\\nas\\share）会让 realpath 和原路径不同，不能拿来判断链接，
    否则整块下载盘都会被跳过。高频目录里的重复名字是硬链接，交给 inode 合并。
    """
    cache = cache if cache is not None else {}
    try:
        if os.path.islink(path) or _is_reparse(path, cache):
            return True
    except OSError:
        return False
    parent = os.path.dirname(path)
    seen = set()
    while parent and parent not in seen:
        seen.add(parent)
        if _is_reparse(parent, cache):
            return True
        nxt = os.path.dirname(parent)
        if nxt == parent:
            break
        parent = nxt
    return False


def _inode(path: str):
    try:
        st = os.stat(path)
        if st.st_ino:
            return (st.st_dev, st.st_ino)
    except OSError:
        pass
    return None


def _prefer_link_name(candidate: dict, current: dict) -> bool:
    """同一硬链接保留不在「高频」分类目录里的那条名字。"""
    def rank(row: dict) -> tuple:
        path = (row.get("path") or "").replace("/", "\\")
        return ("\\高频\\" in path, len(path))

    return rank(candidate) < rank(current)


def _without_links(rows: List[dict]) -> Tuple[List[dict], int]:
    """去掉符号链接和目录联接，并把指向同一文件的硬链接折成一条。返回 (保留行, 跳过数)。"""
    kept: List[dict] = []
    index: Dict[tuple, int] = {}
    cache: dict = {}
    skipped = 0
    for row in rows:
        path = row["path"]
        if _is_link_path(path, cache):
            skipped += 1
            continue
        ident = _inode(path)
        if ident is not None and ident in index:
            skipped += 1
            slot = index[ident]
            if _prefer_link_name(row, kept[slot]):
                kept[slot] = row
            continue
        if ident is not None:
            index[ident] = len(kept)
        kept.append(row)
    return kept, skipped


def _rows_for_dedupe(conn) -> Tuple[List[dict], int]:
    return _without_links([dict(r) for r in _file_rows(conn)])


def file_stamp(row: dict) -> tuple:
    """检查当前文件仍对应扫描记录，拒绝目录、链接、变化的文件。"""
    path = row["path"]
    if not os.path.isabs(path) or _is_link_path(path):
        raise OSError("路径非绝对路径或包含链接")
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_size != row["size"]:
        raise OSError("文件类型或大小已变化，请重新扫描")
    if row.get("mtime") and abs(st.st_mtime - row["mtime"]) >= 1:
        raise OSError("文件已变化，请重新扫描")
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def content_hash(row: dict, stamp: tuple) -> bytes:
    with open(row["path"], "rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
    if file_stamp(row) != stamp:
        raise OSError("核验过程中源文件发生变化")
    return digest


def find_exact_duplicates(conn, rows: Optional[List[dict]] = None) -> List[Dict[str, Any]]:
    """非零采样指纹与大小只用于初筛。仅输出逐字节 SHA-256 验证通过的组。"""
    if rows is None:
        rows, _skipped = _rows_for_dedupe(conn)
    groups: Dict[tuple, List[dict]] = {}
    for r in rows:
        if not r["quick_hash"] or not r["size"]:
            continue
        groups.setdefault((r["size"], r["quick_hash"]), []).append(r)
    result = []
    for (sz, h), candidates in groups.items():
        if len(candidates) < 2:
            continue
        verified = {}
        for row in candidates:
            try:
                digest = content_hash(row, file_stamp(row))
            except OSError:
                continue
            verified.setdefault(digest, []).append(row)
        for files in verified.values():
            if len(files) > 1:
                result.append({"kind": "exact", "size": sz, "hash": h, "files": files})
    return result


def find_version_groups(conn, rows: Optional[List[dict]] = None) -> List[Dict[str, Any]]:
    """按番号归组，识别同一作品的不同版本（不同分辨率/压制/字幕/分片）。

    若同番号下的多个文件其实是分卷（xxx_1/xxx_2 这类去序号后基础名相同），
    则标记 multi_part=True。scan() 不把这种整组放进重复结果。
    劣质/损坏判断也会跳过它们：单卷体积小是正常的。
    """
    if rows is None:
        rows, _skipped = _rows_for_dedupe(conn)
    by_movie: Dict[int, List[dict]] = {}
    for r in rows:
        by_movie.setdefault(r["movie_id"], []).append(r)
    groups = []
    for mid, files in by_movie.items():
        if len(files) < 2:
            continue
        group_mp = _mark_multi_part(files)
        groups.append({"kind": "version", "movie_id": mid, "code": files[0]["code"],
                       "title": files[0]["title"], "files": files, "multi_part": group_mp})
    return groups


def pick_best(files: List[dict]) -> dict:
    """在同番号多版本里挑选最佳版：分辨率最高，其次文件最大。"""
    order = {"": 0, "480p": 1, "720p": 2, "1080p": 3, "1440p": 4, "2160p": 5}

    def score(f):
        return (order.get(f.get("resolution") or "", 0), f.get("size") or 0)

    return max(files, key=score)


def scan(conn) -> Dict[str, Any]:
    """一次性返回精确重复组 + 版本组，供前端展示。

    链接文件不计入重复。整组都是分卷的也不计入：那是一部片子的分段，不是重复版本。
    """
    rows, skipped_links = _rows_for_dedupe(conn)
    exact = find_exact_duplicates(conn, rows)
    version = [g for g in find_version_groups(conn, rows) if not g.get("multi_part")]
    exact_files = sum(len(g["files"]) - 1 for g in exact)
    version_files = sum(len(g["files"]) - 1 for g in version)
    return {
        "exact": exact,
        "version": version,
        "exact_groups": len(exact),
        "version_groups": len(version),
        "exact_redundant": exact_files,
        "version_redundant": version_files,
        "skipped_links": skipped_links,
    }


def describe_frame(width: int, height: int) -> str:
    """用画面较长边归成 1080p / 2160p / 8K。对不上就留空，调用方改显示原始宽高。

    VR 左右眼常把 8K 存成 7680×3840，高度不到 4320，仍按 8K 算。
    """
    if width <= 0 or height <= 0:
        return ""
    long_side = max(width, height)
    short_side = min(width, height)
    if long_side >= 7000 or short_side >= 4320:
        return "8K"
    if long_side >= 3800 or short_side >= 2160:
        return "2160p"
    if short_side >= 1440:
        return "1440p"
    if short_side >= 1080:
        return "1080p"
    if short_side >= 720:
        return "720p"
    if short_side >= 480:
        return "480p"
    return ""


def _probe_cache_path():
    from .config import DATA_DIR
    return DATA_DIR / "dedupe_probe.json"


def _load_probe_cache() -> Dict[str, dict]:
    path = _probe_cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_probe_cache(cache: Dict[str, dict]) -> None:
    path = _probe_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _cache_key(row: dict) -> str:
    return f"{int(row.get('size') or 0)}:{int(float(row.get('mtime') or 0))}:{row.get('path') or ''}"


def _ffprobe_frame(path: str) -> Tuple[int, int]:
    """读第一路正片视频的宽高。封面图不算。失败返回 (0, 0)。"""
    from .config import load_config
    from .remux import _resolve_ffmpeg

    _ffmpeg, ffprobe = _resolve_ffmpeg(load_config())
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v",
             "-show_entries", "stream=width,height,disposition",
             "-of", "json", path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
        )
        data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0, 0
    for stream in data.get("streams") or []:
        disposition = stream.get("disposition") or {}
        if int(disposition.get("attached_pic") or 0) == 1:
            continue
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        if width > 0 and height > 0:
            return width, height
    return 0, 0


def attach_frame_info(groups: List[dict], probe: Optional[Callable[[str], Tuple[int, int]]] = None,
                      workers: int = 4) -> None:
    """给重复组里的每个文件补上宽高。结果按路径、体积、修改时间缓存。"""
    from .parser import detect_resolution

    files: List[dict] = []
    seen = set()
    for group in groups:
        for item in group.get("files") or []:
            if item.get("id") in seen:
                continue
            seen.add(item.get("id"))
            files.append(item)
    if not files:
        return
    probe = probe or _ffprobe_frame
    cache = _load_probe_cache()
    missing = [item for item in files if _cache_key(item) not in cache]
    if missing:
        lock = threading.Lock()

        def _one(item: dict) -> None:
            width, height = probe(item.get("path") or "")
            with lock:
                cache[_cache_key(item)] = {"w": int(width or 0), "h": int(height or 0)}

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(_one, item) for item in missing]
            for future in as_completed(futures):
                future.result()
        _save_probe_cache(cache)
    for item in files:
        found = cache.get(_cache_key(item)) or {}
        width = int(found.get("w") or 0)
        height = int(found.get("h") or 0)
        item["width"] = width
        item["height"] = height
        item["video_size"] = f"{width}×{height}" if width and height else ""
        label = describe_frame(width, height) or detect_resolution(item.get("filename") or "")
        # 探测成功时以这一份文件为准，清掉影片级的旧分辨率，避免各版本显示成同一个档。
        if width and height or label:
            item["resolution"] = label


# ------------------------------------------------------------------ 劣质片智能筛查
#
# 纯启发式，不解析视频流：基于文件名标记、分辨率档位、相对体积、同番号多版本比较。
# 资深收藏者常见痛点：片头广告/推销样片、压得过于模糊的低码率片、
# 同番号重复下载的劣质版本、损坏/不完整的坏档。

# 广告 / 推销 / 预览样片 文件名特征（匹配 basename，不分大小写）
_AD_KEYWORDS = (
    r"sample", r"trailer", r"preview", r"advert", r"广告", r"预告", r"宣传",
    r"片段", r"\bshort\b", r"teaser", r"demo", r"nip", r"\\bpr\b",
    r"promo", r"\\bcm\b", r"fans? ?meet", r"メイキング", r"making",
)
import re as _re
_AD_RE = _re.compile("|".join(f"(?:{p})" for p in _AD_KEYWORDS), _re.I)

# 分卷识别在 parser.split_volume：VR 的 -7 / _F / -R3_4K / _6_8k 和 cd/part 都算同一部的分段。


def _split_part(stem_name: str):
    """把文件名主干拆成 (基础名, 序号)。无序号返回 (原名, None)。"""
    from .parser import split_volume

    base, number = split_volume(stem_name)
    return base, number


def _mark_multi_part(files: List[dict]) -> bool:
    """就地给 files 标注 multi_part。返回整组是否全部为分卷。

    同一部里每个文件都能拆出段号，且至少有两个不同段号，就是分卷
    （VR 的 -R1/_8k、字母段、站点前缀不同也算）。
    否则仍按去掉序号后的基础名聚合，避免整片和单个分卷被当成同一组分卷。
    """
    bases: Dict[str, set] = {}
    volumes = []
    for f in files:
        stem = os.path.splitext(f.get("filename") or "")[0]
        base, num = _split_part(stem)
        f["_base"] = (base or "").casefold()
        f["_vol"] = num
        if num is not None:
            volumes.append(num)
            bases.setdefault(f["_base"], set()).add(num)
    # -C 在普通片里是中文字幕。只有同一基础名已经有 A/B 等段号时，才把 C 收成第 3 段。
    from .parser import volume_core
    c_suffix = _re.compile(r"^(.*\d)[-_\s]c$", _re.I)
    for f in files:
        if f["_vol"] is not None:
            continue
        stem = os.path.splitext(f.get("filename") or "")[0]
        matched = c_suffix.search(volume_core(stem))
        if not matched:
            continue
        base = matched.group(1).rstrip("._- ").casefold()
        if base not in bases:
            continue
        f["_base"] = base
        f["_vol"] = 3
        volumes.append(3)
        bases.setdefault(base, set()).add(3)
    if len(volumes) == len(files) and len(set(volumes)) >= 2:
        for f in files:
            f["multi_part"] = True
        return True
    mp_ids = set()
    for base, nums in bases.items():
        if len(nums) >= 2:
            for f in files:
                if f.get("_base") == base:
                    mp_ids.add(f["id"])
    for f in files:
        f["multi_part"] = f["id"] in mp_ids
    return bool(mp_ids) and len(mp_ids) == len(files) and bool(volumes)

# 分辨率档位 → 权重（用于跨档位质量比较）
_RES_ORDER = {"": 0, "480p": 1, "720p": 2, "1080p": 3, "1440p": 4, "2160p": 5}

# 同番号多版本里，一个版本体积低于「组内最大体积」的比例阈值，低于则判为劣质
_VERSION_SIZE_RATIO = 0.6
# 同分辨率档位下，体积低于该档位中位数的比例阈值，判为低码率/压制过度
_LOW_BITRATE_RATIO = 0.55


def _movie_rows(conn):
    """取出用于质量评估的影片与文件信息。"""
    sql = (
        "SELECT m.id AS mid, m.code, m.title, m.resolution, m.size AS msize, "
        "m.subtitle, m.uncensored, m.file_count, "
        "f.id AS fid, f.path, f.filename, f.size AS fsize, f.missing, f.quick_hash "
        "FROM movies m JOIN movie_files f ON f.movie_id = m.id "
        "WHERE f.missing = 0"
    )
    return query_all(conn, sql)


def find_ad_files(conn) -> List[Dict[str, Any]]:
    """文件名含广告/推销/预览特征的文件（样片、预告、宣传片段）。"""
    out = []
    for r in _movie_rows(conn):
        fn = r["filename"] or ""
        if _AD_RE.search(fn):
            out.append({
                "movie_id": r["mid"], "file_id": r["fid"], "code": r["code"],
                "title": r["title"], "path": r["path"], "size": r["fsize"] or 0,
                "resolution": r["resolution"] or "",
            })
    return out


def find_low_bitrate(conn) -> List[Dict[str, Any]]:
    """同分辨率档位内体积明显偏小的片（低码率 / 压制过度）。

    仅在分辨率已知（非空）时比较：分辨率未知无法公平评估码率，避免误报。
    """
    by_res: Dict[str, List[dict]] = {}
    for r in _movie_rows(conn):
        res = (r["resolution"] or "").strip()
        if not res or res not in _RES_ORDER or res == "":
            continue  # 跳过未知分辨率
        by_res.setdefault(res, []).append({
            "movie_id": r["mid"], "file_id": r["fid"], "code": r["code"],
            "title": r["title"], "path": r["path"], "size": r["fsize"] or 0,
            "resolution": res,
        })
    out = []
    for res, items in by_res.items():
        if len(items) < 5:
            continue  # 同档位样本太少，避免误判
        sizes = sorted(x["size"] for x in items if x["size"] > 0)
        if not sizes:
            continue
        median = sizes[len(sizes) // 2]
        for it in items:
            if it["size"] > 0 and it["size"] < median * _LOW_BITRATE_RATIO:
                out.append(it)
    return out


def find_version_losers(conn) -> List[Dict[str, Any]]:
    """同番号多版本里，体积明显低于同组最优版的劣质版本（可由 dedupe.pick_best 选出保留项）。"""
    out = []
    for g in find_version_groups(conn):
        files = g["files"]
        if len(files) < 2:
            continue
        if g.get("multi_part"):  # 分卷：单卷体积小是正常的，不判劣质
            continue
        best = pick_best(files)
        best_size = best.get("size") or 0
        if best_size <= 0:
            continue
        for f in files:
            if f["id"] == best["id"]:
                continue
            sz = f.get("size") or 0
            if sz > 0 and sz < best_size * _VERSION_SIZE_RATIO:
                out.append({
                    "movie_id": g["movie_id"], "file_id": f["id"],
                    "code": g["code"], "title": g["title"],
                    "path": f["path"], "size": sz,
                    "resolution": f.get("resolution") or "",
                    "keep_file_id": best["id"], "keep_size": best_size,
                })
    return out


def find_broken(conn) -> List[Dict[str, Any]]:
    """疑似损坏/不完整的片：分片标记为缺失，或同番号多版本里体积异常小（< 最优版 30%）。"""
    out = []
    # 1) 数据库标记为 missing 的文件（磁盘已消失但 movie 仍在）
    miss = query_all(conn,
                     "SELECT f.id AS fid, f.path, f.size, f.movie_id AS mid, "
                     "m.code, m.title FROM movie_files f "
                     "JOIN movies m ON m.id = f.movie_id WHERE f.missing = 1")
    for r in miss:
        out.append({
            "movie_id": r["mid"], "file_id": r["fid"], "code": r["code"],
            "title": r["title"], "path": r["path"], "size": r["size"] or 0,
            "resolution": "", "reason": "磁盘文件缺失", "missing": True,
        })
    # 2) 同番号多版本里体积极小的（损坏/不完整坏档）
    for g in find_version_groups(conn):
        files = g["files"]
        if len(files) < 2:
            continue
        if g.get("multi_part"):  # 分卷：单卷体积小是正常的，不判损坏
            continue
        best = pick_best(files)
        best_size = best.get("size") or 0
        if best_size <= 0:
            continue
        for f in files:
            if f["id"] == best["id"]:
                continue
            sz = f.get("size") or 0
            if 0 < sz < best_size * 0.3:
                out.append({
                    "movie_id": g["movie_id"], "file_id": f["id"],
                    "code": g["code"], "title": g["title"],
                    "path": f["path"], "size": sz,
                    "resolution": f.get("resolution") or "",
                    "reason": "体积远小于同番号最优版，疑似损坏/不完整",
                    "keep_file_id": best["id"], "keep_size": best_size,
                })
    return out


def scan_quality(conn) -> Dict[str, Any]:
    """返回四类劣质片筛查结果。"""
    ad = find_ad_files(conn)
    low = find_low_bitrate(conn)
    ver = find_version_losers(conn)
    broken = find_broken(conn)
    # 去重计数：同一 file_id 可能被多类命中（如既是广告片又是低码率）
    seen = set()
    flagged = 0
    for it in (*ad, *low, *ver, *broken):
        if it["file_id"] not in seen:
            seen.add(it["file_id"])
            flagged += 1
    return {
        "ad": ad, "low_bitrate": low, "version_loser": ver, "broken": broken,
        "counts": {
            "ad": len(ad), "low_bitrate": len(low),
            "version_loser": len(ver), "broken": len(broken),
            "total_flagged": flagged,
        },
    }

