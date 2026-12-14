"""按目录和版本分组分卷，供详情、网页进度及 Quest 播放共用。"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from .parser import detect_resolution, volume_core, volume_parts


def _quality(label: str) -> str:
    label = re.sub(r"(?<=[kp])\d{2,3}fps\b", "", label.replace("_", " "), flags=re.I)
    value = detect_resolution(label)
    if value:
        return value
    other = re.search(r"\b(?:\d{3,5}x\d{3,5}|\d{3,4}p|[3-8]k|12k)\b", label, re.I)
    return other[0].lower() if other else ""


def _mark_parts(group: list[tuple]) -> None:
    numbers = {number for _, number, _, _ in group}
    if len(numbers) != len(group):
        return  # 同一版本和容器仍有重复段号，禁止猜测归属
    count = max(max(numbers), max(total for _, _, total, _ in group))
    version_key = "set:" + str(min(file["id"] for file, *_ in group))
    for file, number, _, _ in group:
        file.update(version_key=version_key, part_number=number, part_count=count)


def describe_files(files: list[dict], resolution: str = "") -> list[dict]:
    """保留首选文件顺序。仅同版且段号唯一的文件可以连播。"""
    candidates = defaultdict(list)
    for file in files:
        path = Path(file["path"])
        stem = path.stem
        base, number, suffix, total = volume_parts(stem)
        core = volume_core(stem)
        # 非 VR 的 C 通常是字幕版本，只有同版 A/B 才能证明它是第三段。
        letter = re.search(r"(?:^|[-_.\s]|(?<=\d))([a-z])$", core, re.I)
        # CD1-C 的 C 属于版本，不能与 ABC-123-C 的候选段号混用。
        tag = letter[1].lower() if letter and (number is None or core[:letter.start()] == base) else ""
        if number is None and tag and (tag == "c" or len(core) == 1 and tag in "abde"):
            base, number, suffix = core[:letter.start()], ord(tag) - ord("a") + 1, stem[len(core):]
        if number is None and re.fullmatch(r"\d{1,2}", core) and int(core) > 0:
            base, number, suffix = "", int(core), stem[len(core):]
        # 文件级画质优先于父目录；不能将整部影片的最高分辨率套用到所有版本。
        file["resolution"] = (_quality(stem) or _quality(path.parent.name)
                              or (resolution if len(files) == 1 else "") or "")
        file.update(version_key=f"file:{file['id']}", part_number=1, part_count=1)
        if number is None:
            continue
        version = re.sub(r"[-_.\s]+", "-", f"{base}-{suffix}".casefold()).strip("-")
        key = (str(path.parent).casefold(), version)
        candidates[key].append((file, number, total, tag))

    for (_, version), group in candidates.items():
        if not any(tag in ("a", "b") for _, _, _, tag in group):
            group = [item for item in group if item[3] != "c" or "vr" in version]
        if not group:
            continue
        # 单独的 part2.mkv 等通用文件名也可能是独立版本。
        if len(files) > 1 and len(group) == 1 and not version and not group[0][2]:
            continue
        if len({item[1] for item in group}) == len(group):
            _mark_parts(group)
            continue
        containers = defaultdict(list)
        for item in group:
            containers[Path(item[0]["path"]).suffix.casefold()].append(item)
        for copies in containers.values():
            _mark_parts(copies)
    return files


def select_playlist(movie: dict, requested: int | None = None, *,
                    check_disk: bool = False) -> tuple[list[dict], dict | None, list[int]]:
    """详情和播放使用同一默认文件。仅发播放凭证时再检查磁盘文件。"""
    progress = movie.get("progress") or {}
    resume = progress.get("file_id") if not progress.get("finished") else None
    versions = defaultdict(list)
    chosen = None
    for file in movie["files"]:
        versions[file["version_key"]].append(file)
        if file["id"] == (requested or resume):
            chosen = file
    if requested and not chosen:
        return [], None, []

    keys = list(versions)
    if chosen:
        keys.remove(chosen["version_key"])
        keys.insert(0, chosen["version_key"])
    gaps = []
    for key in keys:
        group = versions[key]
        first = group[0]
        playlist = sorted(group, key=lambda file: file["part_number"])
        present = {file["part_number"] for file in playlist
                   if not file["missing"] and (not check_disk or Path(file["path"]).is_file())}
        missing = sorted(set(range(1, first["part_count"] + 1)) - present)
        selected = chosen and chosen["version_key"] == key
        if not missing:
            target = chosen if selected else (first if first["preferred"] else playlist[0])
            return playlist, target, []
        if first["part_count"] > 1:
            gaps = gaps or missing
            if selected:
                break
        if requested:
            break
    return [], None, gaps
