# -*- coding: utf-8 -*-
"""洗版 dry-run。只读片库和文件头尾，不移动、不删除。

    python scripts/wash_dryrun.py
    python scripts/wash_dryrun.py --out data/wash-dryrun

建议洗的只有「内容相同」的多余物理文件。低码率写在另一张表，等复核。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import sqlite3
import stat
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import DATA_DIR, DB_PATH, load_config  # noqa: E402
from app.dedupe import _is_link_path, _mark_multi_part  # noqa: E402
from app.remux import _resolve_ffmpeg  # noqa: E402
from app.scanner import _compute_quick_hash  # noqa: E402
from app.wash import (  # noqa: E402
    WASH_BITRATE_RATIO,
    collapse_inodes,
    conservative_wash,
    display_path,
    is_nas_path,
    plan_bitrate,
    plan_exact,
    resolution_rank,
)

SIZE_GAP = 1.5


def _gb(size: int) -> str:
    return f"{(size or 0) / 1024 ** 3:.2f}"


def _mbps(bitrate: float) -> str:
    if not bitrate:
        return ""
    return f"{bitrate:.2f}"


def _drive(path: str) -> str:
    norm = (path or "").replace("/", "\\")
    return norm[:2].upper() if len(norm) >= 2 else ""


def _load_rows():
    uri = f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            """
            SELECT f.id, f.path, f.filename, f.size, f.mtime, f.part,
                   m.id AS movie_id, m.code, m.vr, m.runtime, m.has_code
            FROM movie_files f
            JOIN movies m ON m.id = f.movie_id
            WHERE f.missing = 0
            """
        ).fetchall()
    finally:
        conn.close()


def _hash_inode(item: dict) -> tuple:
    for path in item["paths"]:
        digest = _compute_quick_hash(path, item["size"])
        if digest:
            return item["key"], digest
    return item["key"], 0


def _probe_item(ffprobe: str, item: dict) -> float:
    for path in item["paths"]:
        minutes = _probe_minutes(ffprobe, path)
        if minutes:
            return minutes
    return 0.0


def _probe_minutes(ffprobe: str, path: str) -> float:
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=40,
        )
        text = proc.stdout.decode("utf-8", "replace").strip()
        seconds = float(text.splitlines()[0]) if text else 0.0
    except (OSError, ValueError, subprocess.TimeoutExpired, IndexError):
        return 0.0
    if seconds <= 1:
        return 0.0
    return seconds / 60.0


def _apply_bitrate(item: dict, minutes: float, source: str) -> None:
    item["minutes"] = minutes
    item["duration_source"] = source
    if minutes > 0 and item.get("size"):
        item["bitrate"] = (item["size"] * 8) / (minutes * 60) / 1_000_000
    else:
        item["bitrate"] = 0


def _write_csv(path: Path, header: list, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(header)
        writer.writerows(records)


def _exact_records(plans: list) -> list:
    records = []
    for plan in plans:
        keep = plan["keep"]
        for item in plan["wash"]:
            records.append([
                plan["codes"],
                _gb(item["size"]),
                "相同文件",
                "NAS" if is_nas_path(display_path(item)) else "本地",
                _drive(display_path(item)),
                " | ".join(item["paths"]),
                "NAS" if is_nas_path(display_path(keep)) else "本地",
                display_path(keep),
                " | ".join(keep["paths"]),
            ])
    return records


def _bitrate_records(rows: list) -> list:
    records = []
    for row in rows:
        low, ref = row["low"], row["ref"]
        records.append([
            row["verdict"],
            row["code"],
            row["reason"],
            _gb(row["low_size"]),
            _mbps(row["low_bitrate"]),
            f"{float(low.get('minutes') or 0):.1f}",
            low.get("duration_source") or "",
            row["low_markers"],
            "NAS" if is_nas_path(display_path(low)) else "本地",
            " | ".join(low["paths"]),
            _gb(row["ref_size"]),
            _mbps(row["ref_bitrate"]),
            f"{float(ref.get('minutes') or 0):.1f}",
            row["ref_markers"],
            display_path(ref),
        ])
    return records


def _summary(plans, bitrate_rows, stats: dict, ratio: float) -> str:
    freed = defaultdict(int)
    for plan in plans:
        for item in plan["wash"]:
            freed[_drive(display_path(item))] += int(item["size"] or 0)
    confirm = [row for row in bitrate_rows if row["verdict"] == "待确认"]
    hold = [row for row in bitrate_rows if row["verdict"] != "待确认"]
    lines = [
        "洗版 dry-run。没有移动或删除任何文件。",
        "",
        "建议洗：内容相同的多余物理文件。同一行里用 | 分开的路径是硬链接，要腾空间需要一起去掉。",
        "保留谁：相同内容优先留本地；本地也有多份时留较新的一份。un / re / ltx / 中文只在内容不同时保护文件。",
        "待确认：同番号另一份码率低于参照片的 "
        f"{ratio:.0%}，且文件名没有 un / re / ltx / 中文。这张表不算进可释放。",
        "不建议洗：没打保留标记、但码率明显高于保留版的文件。",
        "",
        f"文件 {stats['files']}，跳过链接 {stats['skipped_links']}，读不到 {stats['stat_fail']}。",
        f"物理文件 {stats['inodes']}。参与指纹的 {stats['hashed']}，指纹失败 {stats['hash_fail']}。",
        f"实测时长 {stats['probed']}，改用片长估算 {stats['estimated']}。",
        "",
        f"建议洗 {len(plans)} 组、{sum(len(p['wash']) for p in plans)} 个物理文件，"
        f"可释放 {_gb(sum(freed.values()))} GB。",
    ]
    for drive, size in sorted(freed.items(), key=lambda pair: -pair[1]):
        lines.append(f"  {drive or '?'}  {_gb(size)} GB")
    lines.append(f"待确认 {len(confirm)} 个，体积合计 {_gb(sum(r['low_size'] for r in confirm))} GB（未释放）。")
    lines.append(f"不建议洗 {len(hold)} 个，体积合计 {_gb(sum(r['low_size'] for r in hold))} GB。")
    lines.append("")
    lines.append("建议洗里最大的 20 条：")
    shown = 0
    for plan in plans:
        for item in plan["wash"]:
            if shown >= 20:
                break
            shown += 1
            lines.append(
                f"  {_gb(item['size']):>8} GB  {plan['codes']}  "
                f"{_drive(display_path(item))}  {display_path(item)}"
            )
        if shown >= 20:
            break
    return "\n".join(lines) + "\n"


def build_exact(workers: int):
    """重算相同文件分组。不测码率，也不删除。"""
    rows = [dict(row) for row in _load_rows()]
    link_cache = {}
    kept = []
    skipped_links = 0
    for row in rows:
        if _is_link_path(row["path"], link_cache):
            skipped_links += 1
            continue
        kept.append(row)

    by_movie = defaultdict(list)
    for index, row in enumerate(kept):
        by_movie[row["movie_id"]].append({
            "id": row["id"] or index,
            "filename": row["filename"] or "",
        })
    multipart_ids = set()
    for files in by_movie.values():
        if len(files) < 2:
            continue
        _mark_multi_part(files)
        for item in files:
            if item.get("multi_part"):
                multipart_ids.add(item["id"])

    stat_fail = 0
    loaded = []
    for row in kept:
        path = row["path"]
        try:
            st = os.stat(path)
            dev, ino = st.st_dev, st.st_ino
            size = st.st_size or int(row["size"] or 0)
            mtime = st.st_mtime
        except OSError:
            stat_fail += 1
            dev = ino = 0
            size = int(row["size"] or 0)
            mtime = float(row["mtime"] or 0)
        code = (row["code"] or "").strip() if row["has_code"] else ""
        loaded.append({
            "dev": dev,
            "ino": ino,
            "path": path,
            "filename": row["filename"] or os.path.basename(path),
            "size": size,
            "mtime": mtime,
            "code": code,
            "movie_id": row["movie_id"],
            "vr": bool(row["vr"]),
            "multi_part": row["id"] in multipart_ids,
            "runtime_min": int(row["runtime"] or 0),
        })

    inodes = collapse_inodes(loaded)
    by_size = defaultdict(list)
    for item in inodes:
        if item["size"] > 0 and item["ino"]:
            by_size[item["size"]].append(item)
    to_hash = [item for group in by_size.values() if len(group) > 1 for item in group]
    print(f"指纹 {len(to_hash)} 个物理文件（同体积才读头尾）", flush=True)
    hash_fail = 0
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_hash_inode, item) for item in to_hash]
        found = {}
        for future in as_completed(futures):
            key, digest = future.result()
            found[key] = digest
            done += 1
            if done % 100 == 0 or done == len(futures):
                print(f"  指纹进度 {done}/{len(futures)}", flush=True)
    for item in to_hash:
        item["hash"] = found.get(item["key"]) or 0
        if not item["hash"]:
            hash_fail += 1

    plans = plan_exact(inodes)
    return plans, inodes, {
        "files": len(rows),
        "skipped_links": skipped_links,
        "stat_fail": stat_fail,
        "inodes": len(inodes),
        "hashed": len(to_hash),
        "hash_fail": hash_fail,
    }


def run(out_dir: Path, ratio: float, workers: int) -> str:
    plans, inodes, stats = build_exact(workers)
    washed_keys = {item["key"] for plan in plans for item in plan["wash"]}
    remaining = [item for item in inodes if item["key"] not in washed_keys]

    by_code = defaultdict(list)
    for item in remaining:
        code = (item["codes"][0] if item["codes"] else "").upper()
        if code and not item["multi_part"]:
            by_code[code].append(item)
    probe_items = []
    seen = set()
    for group in by_code.values():
        if len(group) < 2:
            continue
        sizes = [item["size"] for item in group if item["size"] > 0]
        wide = len(sizes) >= 2 and max(sizes) / min(sizes) >= SIZE_GAP
        ranks = [
            max((resolution_rank(name) for name in item["filenames"]), default=0)
            for item in group
        ]
        rank_gap = max(ranks) > min(ranks) if ranks else False
        if not wide and not rank_gap:
            continue
        for item in group:
            if item["key"] in seen:
                continue
            seen.add(item["key"])
            probe_items.append(item)

    _, ffprobe = _resolve_ffmpeg(load_config())
    print(f"测时长 {len(probe_items)} 个（体积差一截或文件名有分辨率）", flush=True)
    probed = estimated = 0
    minutes = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_probe_item, ffprobe, item): item["key"]
            for item in probe_items
        }
        done = 0
        for future in as_completed(futures):
            key = futures[future]
            minutes[key] = future.result()
            done += 1
            if done % 50 == 0 or done == len(futures):
                print(f"  时长进度 {done}/{len(futures)}", flush=True)
    for item in probe_items:
        measured = minutes.get(item["key"]) or 0
        if measured:
            _apply_bitrate(item, measured, "实测")
            probed += 1
        elif item["runtime_min"]:
            _apply_bitrate(item, float(item["runtime_min"]), "片长估算")
            estimated += 1
        else:
            _apply_bitrate(item, 0, "")

    bitrate_rows = plan_bitrate(remaining, ratio=ratio)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(
        out_dir / "exact.tsv",
        ["番号", "可释放GB", "原因", "洗哪里", "盘符", "建议洗的路径", "留在", "保留路径", "保留路径全部硬链接"],
        _exact_records(plans),
    )
    _write_csv(
        out_dir / "bitrate.tsv",
        ["结论", "番号", "原因", "这份GB", "这份Mbps", "这份分钟", "时长来源", "这份标记",
         "这份位置", "这份路径", "参照GB", "参照Mbps", "参照分钟", "参照标记", "参照路径"],
        _bitrate_records(bitrate_rows),
    )
    text = _summary(plans, bitrate_rows, {
        **stats,
        "probed": probed,
        "estimated": estimated,
    }, ratio)
    (out_dir / "summary.txt").write_text(text, encoding="utf-8")
    print(text, flush=True)
    return text


_SAMPLE = 262144


def _sample_digest(path: str, size: int) -> bytes:
    """删前再读头、中、尾。和分组用的指纹分开，避免只信上一次的结果。"""
    digest = hashlib.sha1()
    digest.update(str(size).encode())
    with open(path, "rb") as handle:
        digest.update(handle.read(_SAMPLE))
        if size > _SAMPLE * 3:
            handle.seek(size // 2)
            digest.update(handle.read(_SAMPLE))
        if size > _SAMPLE * 2:
            handle.seek(-_SAMPLE, 2)
            digest.update(handle.read(_SAMPLE))
    return digest.digest()


def _unlink(path: str) -> None:
    try:
        os.remove(path)
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        os.remove(path)


def _mark_missing(paths: list) -> None:
    if not paths:
        return
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        for path in paths:
            conn.execute(
                "UPDATE movie_files SET missing = 1, "
                "missing_since = datetime('now','localtime') "
                "WHERE path = ? AND missing = 0",
                (path,),
            )
        conn.commit()
    finally:
        conn.close()


def _existing_keep(keep: dict) -> str:
    for path in keep.get("paths") or []:
        if path and os.path.isfile(path):
            return path
    return ""


def apply_conservative(plans: list, out_dir: Path) -> int:
    """只删除复核通过的 NAS 副本。保留文件消失就立刻停止。"""
    targets = conservative_wash(plans)
    planned = sum(int(item["size"] or 0) for item in targets)
    print(f"保守删除 {len(targets)} 个物理文件，约 {planned / 1024 ** 3:.2f} GB", flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "deleted.tsv"
    skip_path = out_dir / "skipped.tsv"
    deleted_rows = []
    skipped_rows = []
    freed = 0
    removed_paths = []
    for item in targets:
        keep = item["keep"]
        wash = item["wash"]
        code = item["codes"]
        reason = ""
        keep_path = _existing_keep(keep)
        if not keep_path:
            reason = "保留文件已经不在"
        else:
            try:
                keep_stat = os.stat(keep_path)
            except OSError as exc:
                reason = f"保留文件读不到: {exc}"
                keep_stat = None
            if keep_stat is not None and keep_stat.st_size != int(item["size"] or 0):
                reason = "保留文件体积和计划不一致"
        wash_stats = []
        if not reason:
            for path in wash["paths"]:
                if not os.path.isfile(path):
                    reason = f"待删路径不在: {path}"
                    break
                if _is_link_path(path, {}):
                    reason = f"待删路径是链接: {path}"
                    break
                try:
                    st = os.stat(path)
                except OSError as exc:
                    reason = f"待删路径读不到: {exc}"
                    break
                if st.st_size != keep_stat.st_size:
                    reason = "待删文件体积和保留文件不一致"
                    break
                if (st.st_dev, st.st_ino) == (keep_stat.st_dev, keep_stat.st_ino):
                    reason = "待删路径和保留文件是同一个文件"
                    break
                wash_stats.append((path, st))
            if not reason and len({(st.st_dev, st.st_ino) for _, st in wash_stats}) != 1:
                reason = "待删的几条路径不再是同一份文件"
        if not reason:
            try:
                keep_digest = _sample_digest(keep_path, keep_stat.st_size)
                wash_digest = _sample_digest(wash_stats[0][0], keep_stat.st_size)
            except OSError as exc:
                reason = f"复核指纹失败: {exc}"
                keep_digest = wash_digest = b""
            if not reason and keep_digest != wash_digest:
                reason = "头尾中段和保留文件不一致"
        if reason:
            skipped_rows.append([code, reason, " | ".join(wash["paths"]), keep_path])
            print(f"跳过 {code}: {reason}", flush=True)
            continue
        removed_now = []
        try:
            for path, _st in wash_stats:
                _unlink(path)
                removed_now.append(path)
                parent = os.path.dirname(path)
                try:
                    os.rmdir(parent)
                except OSError:
                    pass
        except OSError as exc:
            skipped_rows.append([
                code, f"删除失败: {exc}", " | ".join(wash["paths"]), keep_path,
            ])
            print(f"删除失败 {code}: {exc}", flush=True)
            removed_paths.extend(removed_now)
            if removed_now and not _existing_keep(keep):
                _mark_missing(removed_paths)
                _write_csv(log_path, ["番号", "GB", "保留路径", "已删路径"], deleted_rows)
                _write_csv(skip_path, ["番号", "原因", "未删路径", "保留路径"], skipped_rows)
                raise SystemExit(f"保留文件消失，已停止: {keep_path}")
            continue
        if not _existing_keep(keep):
            removed_paths.extend(removed_now)
            _mark_missing(removed_paths)
            _write_csv(log_path, ["番号", "GB", "保留路径", "已删路径"], deleted_rows)
            _write_csv(skip_path, ["番号", "原因", "未删路径", "保留路径"], skipped_rows)
            raise SystemExit(f"保留文件消失，已停止: {keep_path}")
        freed += keep_stat.st_size
        removed_paths.extend(removed_now)
        deleted_rows.append([
            code, f"{keep_stat.st_size / 1024 ** 3:.2f}", keep_path, " | ".join(removed_now),
        ])
        print(f"已删 {code} {keep_stat.st_size / 1024 ** 3:.2f} GB", flush=True)
    _mark_missing(removed_paths)
    _write_csv(log_path, ["番号", "GB", "保留路径", "已删路径"], deleted_rows)
    _write_csv(skip_path, ["番号", "原因", "未删路径", "保留路径"], skipped_rows)
    print(
        f"删完 {len(deleted_rows)} 个，跳过 {len(skipped_rows)} 个，"
        f"释放 {freed / 1024 ** 3:.2f} GB",
        flush=True,
    )
    return 0 if not skipped_rows else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="洗版。默认只出清单；--apply 才删除")
    parser.add_argument("--out", default=str(DATA_DIR / "wash-dryrun"))
    parser.add_argument("--ratio", type=float, default=WASH_BITRATE_RATIO)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--apply", action="store_true", help="只删除保留文件在本地的 NAS 重复副本")
    args = parser.parse_args(argv)
    workers = max(1, args.workers)
    out_dir = Path(args.out)
    if args.apply:
        plans, _inodes, _stats = build_exact(workers)
        return apply_conservative(plans, out_dir)
    run(out_dir, args.ratio, workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
