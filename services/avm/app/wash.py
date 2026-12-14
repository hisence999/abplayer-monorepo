# -*- coding: utf-8 -*-
"""洗版：相同内容只留一份，低码率另列待确认。

保留标记来自文件名：un（-U / 无码）、re（restored / _re）、ltx、中文。
相同内容优先留下非 NAS 的那一份，其余盘符上的多余副本也列入建议洗。
硬链接算一份；只去掉其中一个名字不会释放空间。
不同内容的低码率不自动洗，交给复核。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

# 低于参照片码率的这个比例，才放进「待确认」。接近的版本留着。
WASH_BITRATE_RATIO = 0.6
# 未打保留标记、码率却明显高于保留版时，单独标成不建议洗。
WASH_HIGHER_RATIO = 1.25

_UN = re.compile(
    r"(?i)(?:无码|無碼|uncensor(?:ed)?|(?:^|[-_.\s])u(?:c)?(?=[-_.\s]|$))"
)
_RE = re.compile(r"(?i)(?:restored|(?:^|[-_.\s])re(?=[-_.\s]|$))")
_LTX = re.compile(r"(?i)ltx")
_ZH_WORD = re.compile(
    r"(?i)中文字幕|中字|中文|字幕|简体|繁体|繁體|chinese|(?:^|[-_.\s])(?:chs|cht)(?=[-_.\s]|$)"
)
# 非 VR 的 -C / -CH / -UC 当中字。VR 的 -C 是分段。
_ZH_C = re.compile(r"(?i)(?:^|[-_.\s])(?:c|ch|chs|cht|uc)(?=[-_.\s]|$)")
_RES_RULES = (
    (re.compile(r"(?i)(?:12k|8k)\b"), 6),
    (re.compile(r"(?i)(?:2160p|4k|uhd)\b"), 5),
    (re.compile(r"(?i)(?:1440p|2k)\b"), 4),
    (re.compile(r"(?i)(?:1080p|fullhd|fhd)\b"), 3),
    (re.compile(r"(?i)\b720p\b"), 2),
    (re.compile(r"(?i)\b480p\b|\bsd\b"), 1),
)


def is_nas_path(path: str) -> bool:
    """X: / Y: 是本机映射的 NAS。"""
    norm = (path or "").replace("/", "\\").upper()
    return norm.startswith("X:\\") or norm.startswith("Y:\\")


def markers(filename: str, is_vr: bool = False) -> Dict[str, bool]:
    """从文件名认保留标记。目录名不参与，避免上层文件夹把整组都标成中字。"""
    stem = os.path.splitext(filename or "")[0]
    un = bool(_UN.search(stem))
    restored = bool(_RE.search(stem))
    ltx = bool(_LTX.search(stem))
    zh = bool(_ZH_WORD.search(stem)) or (not is_vr and bool(_ZH_C.search(stem)))
    return {"un": un, "re": restored, "ltx": ltx, "zh": zh}


def is_keep_name(filename: str, is_vr: bool = False) -> bool:
    flag = markers(filename, is_vr)
    return flag["un"] or flag["re"] or flag["ltx"] or flag["zh"]


def marker_text(filename: str, is_vr: bool = False) -> str:
    flag = markers(filename, is_vr)
    names = [key for key in ("un", "re", "ltx", "zh") if flag[key]]
    return "+".join(names)


def resolution_rank(filename: str) -> int:
    stem = os.path.splitext(filename or "")[0]
    for pattern, rank in _RES_RULES:
        if pattern.search(stem):
            return rank
    return 0


def collapse_inodes(rows: Sequence[dict]) -> List[dict]:
    """同一 (dev, ino) 收成一条。没有文件号的路径各自保留。"""
    groups: Dict[Any, dict] = {}
    order: List[Any] = []
    for row in rows:
        ino = row.get("ino")
        key = (row.get("dev"), ino) if ino else ("path", row.get("path"))
        item = groups.get(key)
        if item is None:
            item = {
                "key": key,
                "size": int(row.get("size") or 0),
                "mtime": float(row.get("mtime") or 0),
                "paths": [],
                "filenames": [],
                "codes": [],
                "movie_ids": [],
                "vr": bool(row.get("vr")),
                "multi_part": bool(row.get("multi_part")),
                "runtime_min": int(row.get("runtime_min") or 0),
                "hash": int(row.get("hash") or 0),
                "ino": int(ino or 0),
            }
            groups[key] = item
            order.append(key)
        item["paths"].append(row.get("path") or "")
        item["filenames"].append(row.get("filename") or "")
        code = (row.get("code") or "").strip()
        if code and code not in item["codes"]:
            item["codes"].append(code)
        mid = row.get("movie_id")
        if mid is not None and mid not in item["movie_ids"]:
            item["movie_ids"].append(mid)
        item["vr"] = item["vr"] or bool(row.get("vr"))
        item["multi_part"] = item["multi_part"] or bool(row.get("multi_part"))
        item["mtime"] = max(item["mtime"], float(row.get("mtime") or 0))
        item["size"] = max(item["size"], int(row.get("size") or 0))
        runtime = int(row.get("runtime_min") or 0)
        if runtime > item["runtime_min"]:
            item["runtime_min"] = runtime
        if row.get("hash"):
            item["hash"] = int(row["hash"])
    return [groups[key] for key in order]


def _marked(item: dict) -> bool:
    return any(is_keep_name(name, item.get("vr")) for name in item.get("filenames") or [])


def _nas_item(item: dict) -> bool:
    paths = [p for p in item.get("paths") or [] if p]
    return bool(paths) and all(is_nas_path(p) for p in paths)


def keep_sort_key(item: dict) -> tuple:
    """越小越该留。相同内容优先留本地，其次留带 un/re/ltx/中文 的文件名。"""
    return (
        1 if _nas_item(item) else 0,
        0 if _marked(item) else 1,
        -float(item.get("mtime") or 0),
        min((len(p) for p in item.get("paths") or [""]), default=0),
    )


def display_path(item: dict) -> str:
    """展示用路径：优先带保留标记的名字，其次避开「高频」。"""
    paths = list(item.get("paths") or [])
    names = list(item.get("filenames") or [])
    if not paths:
        return ""
    ranked = []
    for index, path in enumerate(paths):
        name = names[index] if index < len(names) else os.path.basename(path)
        norm = path.replace("/", "\\")
        ranked.append((
            0 if is_keep_name(name, item.get("vr")) else 1,
            1 if "\\高频\\" in norm else 0,
            len(path),
            path,
        ))
    ranked.sort()
    return ranked[0][3]


def plan_exact(inodes: Sequence[dict]) -> List[dict]:
    """内容指纹相同的多份物理文件：留一份，其余建议洗。未算出指纹的不判定。"""
    groups: Dict[tuple, List[dict]] = {}
    for item in inodes:
        digest = int(item.get("hash") or 0)
        size = int(item.get("size") or 0)
        if not digest or size <= 0:
            continue
        groups.setdefault((size, digest), []).append(item)
    plans = []
    for (size, digest), items in groups.items():
        if len(items) < 2:
            continue
        ordered = sorted(items, key=keep_sort_key)
        keep = ordered[0]
        wash = ordered[1:]
        plans.append({
            "size": size,
            "hash": digest,
            "codes": _join_codes(ordered),
            "keep": keep,
            "wash": wash,
            "freed": sum(int(item.get("size") or 0) for item in wash),
        })
    plans.sort(key=lambda row: row["freed"], reverse=True)
    return plans


def _norm_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path or ""))


def conservative_wash(plans: Sequence[dict]) -> List[dict]:
    """真正删除时用的收窄范围。

    只删「保留文件在本地、待删路径全部在 NAS、两边路径不重叠」的副本。
    保留文件也在 NAS 上的不删。码率待确认不进这个列表。
    """
    chosen = []
    for plan in plans:
        keep = plan["keep"]
        keep_paths = [p for p in keep.get("paths") or [] if p]
        if not keep_paths or _nas_item(keep):
            continue
        if not any(not is_nas_path(p) for p in keep_paths):
            continue
        keep_norm = {_norm_path(p) for p in keep_paths}
        for wash in plan["wash"]:
            paths = [p for p in wash.get("paths") or [] if p]
            if not paths or not all(is_nas_path(p) for p in paths):
                continue
            if wash.get("key") == keep.get("key"):
                continue
            if any(_norm_path(p) in keep_norm for p in paths):
                continue
            chosen.append({
                "codes": plan.get("codes") or "",
                "size": int(wash.get("size") or 0),
                "hash": plan.get("hash") or 0,
                "keep": keep,
                "wash": wash,
            })
    return chosen


def _join_codes(items: Iterable[dict]) -> str:
    codes = []
    for item in items:
        for code in item.get("codes") or []:
            if code not in codes:
                codes.append(code)
    return " ".join(codes)


def _best_marked_text(item: dict) -> str:
    texts = []
    for name in item.get("filenames") or []:
        text = marker_text(name, item.get("vr"))
        if text and text not in texts:
            texts.append(text)
    return "+".join(texts)


def plan_bitrate(files: Sequence[dict], ratio: float = WASH_BITRATE_RATIO) -> List[dict]:
    """同番号、不同内容里，明显更低码率的未标记版列入待确认。

    带 un/re/ltx/中文 的文件不进待确认。码率接近的不列。
    未标记版反而更高时标成不建议洗，避免把更大的那份洗掉。
    """
    grouped: Dict[str, List[dict]] = {}
    for item in files:
        if item.get("multi_part"):
            continue
        code = ((item.get("codes") or [""])[0] or "").strip().upper()
        if not code:
            continue
        grouped.setdefault(code, []).append(item)

    rows = []
    for code, group in grouped.items():
        if len(group) < 2:
            continue
        measured = [item for item in group if item.get("bitrate")]
        ref = _reference(measured)
        listed = set()
        if ref is not None and ref.get("bitrate"):
            for item in measured:
                if item["key"] == ref["key"] or _marked(item):
                    continue
                rel = float(item["bitrate"]) / float(ref["bitrate"])
                if rel < ratio:
                    rows.append(_bitrate_row(code, item, ref, "待确认", _low_reason(item, ref, rel)))
                    listed.add(item["key"])
                elif _has_keeper(measured) and rel > WASH_HIGHER_RATIO:
                    rows.append(_bitrate_row(
                        code, item, ref, "不建议洗",
                        f"未标记版码率是保留版的 {rel:.2f} 倍",
                    ))
                    listed.add(item["key"])
        top_rank = max((_item_res_rank(item) for item in group), default=0)
        if top_rank:
            for item in group:
                if item["key"] in listed or _marked(item):
                    continue
                rank = _item_res_rank(item)
                if rank and rank < top_rank:
                    higher = [other for other in group if _item_res_rank(other) == top_rank]
                    rows.append(_bitrate_row(
                        code, item, higher[0], "待确认", "文件名分辨率低于同番号另一份",
                    ))
    rows.sort(key=lambda row: row["low_size"], reverse=True)
    return rows


def _has_keeper(items: Sequence[dict]) -> bool:
    return any(_marked(item) for item in items)


def _reference(items: Sequence[dict]) -> Optional[dict]:
    if not items:
        return None
    keepers = [item for item in items if _marked(item)]
    pool = keepers or list(items)
    return max(pool, key=lambda item: float(item.get("bitrate") or 0))


def _item_res_rank(item: dict) -> int:
    return max((resolution_rank(name) for name in item.get("filenames") or []), default=0)


def _low_reason(item: dict, ref: dict, rel: float) -> str:
    reason = f"码率是参照片的 {rel:.0%}"
    low_min = float(item.get("minutes") or 0)
    ref_min = float(ref.get("minutes") or 0)
    if low_min and ref_min and low_min < ref_min * 0.5:
        reason += "，时长明显更短"
    if not _has_keeper([item, ref]):
        reason += "，两组都没有 un/re/ltx/中文"
    return reason


def _bitrate_row(code: str, low: dict, ref: dict, verdict: str, reason: str) -> dict:
    return {
        "code": code,
        "verdict": verdict,
        "reason": reason,
        "low": low,
        "ref": ref,
        "low_size": int(low.get("size") or 0),
        "ref_size": int(ref.get("size") or 0),
        "low_bitrate": low.get("bitrate") or 0,
        "ref_bitrate": ref.get("bitrate") or 0,
        "low_markers": _best_marked_text(low),
        "ref_markers": _best_marked_text(ref),
    }
