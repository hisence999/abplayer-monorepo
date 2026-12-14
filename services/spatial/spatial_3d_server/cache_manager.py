from __future__ import annotations

import ctypes
import errno
import logging
import os
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from .recycle import recycle_inside_cache

logger = logging.getLogger(__name__)

DEFAULT_MIN_FREE_BYTES = 1024 * 1024 * 1024  # 1 GiB safety floor
DEFAULT_MIN_DOWNLOAD_FREE_BYTES = 256 * 1024 * 1024  # 256 MiB hard write floor
DISK_FULL_USER_MESSAGE = "磁盘可用空间不足，请在电脑设置中更换 3D 缓存位置或清理空间"
NO_SPACE_MARKERS = (
    "no space left on device",
    "not enough space",
    "there is not enough space on the disk",
    "enospc",
    "disk full",
    "磁盘可用空间不足",
)


def stderr_indicates_no_space(output: str | bytes | None) -> bool:
    if not output:
        return False
    text = output.decode("utf-8", errors="ignore") if isinstance(output, (bytes, bytearray)) else str(output)
    low = text.lower()
    return any(marker in low for marker in NO_SPACE_MARKERS)


def is_no_space_error(exc: BaseException | None) -> bool:
    """Walk the exception chain and return True if any cause indicates disk exhaustion."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, CacheCapacityError) and cur.disk_constrained:
            return True
        if isinstance(cur, OSError) and (
            cur.errno == errno.ENOSPC or getattr(cur, "winerror", None) == 112
        ):
            return True
        if stderr_indicates_no_space(str(cur)):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def ensure_disk_headroom(
    path: Path,
    min_free_bytes: int = DEFAULT_MIN_DOWNLOAD_FREE_BYTES,
    extra_needed: int = 0,
) -> None:
    """Abort active disk writes before exhausting the host volume."""
    if min_free_bytes <= 0 and extra_needed <= 0:
        return
    try:
        free = int(shutil.disk_usage(path).free)
    except OSError:
        return
    required = max(0, int(min_free_bytes)) + max(0, int(extra_needed))
    if free < required:
        raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)


class _WindowsProcessTreeJob:
    """Bind a child process to an isolated Windows Job Object so terminate() kills the whole process tree."""

    def __init__(self, proc: subprocess.Popen[Any]) -> None:
        self._proc = proc
        self._handle: int | None = None
        if os.name != "nt":
            return
        proc_handle = getattr(proc, "_handle", None)
        if not proc_handle:
            return
        try:
            from ctypes import wintypes

            class _BasicLimit(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class _IoCounters(ctypes.Structure):
                _fields_ = [(f"c{i}", ctypes.c_uint64) for i in range(6)]

            class _ExtendedLimit(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BasicLimit),
                    ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.AssignProcessToJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            info = _ExtendedLimit()
            info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k32.CloseHandle(job)
                return
            if not k32.AssignProcessToJobObject(job, int(proc_handle)):
                k32.CloseHandle(job)
                return
            self._handle = int(job)
        except Exception as exc:
            logger.debug("Process-tree Job Object setup skipped: %s", exc)
            self._handle = None

    def terminate(self) -> None:
        descendants: list[Any] = []
        pid = getattr(self._proc, "pid", None)
        if pid:
            try:
                import psutil

                descendants = psutil.Process(pid).children(recursive=True)
            except Exception:
                descendants = []
        if self._handle is not None and os.name == "nt":
            try:
                from ctypes import wintypes

                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
                k32.TerminateJobObject.restype = wintypes.BOOL
                k32.TerminateJobObject(self._handle, 1)
            except Exception:
                pass
        for child in descendants:
            try:
                child.kill()
            except Exception:
                pass
        try:
            if self._proc.poll() is None:
                self._proc.kill()
        except OSError:
            pass
        try:
            self._proc.wait(timeout=5.0)
        except Exception:
            pass
        if descendants:
            try:
                import psutil

                psutil.wait_procs(descendants, timeout=3.0)
            except Exception:
                pass

    def close(self) -> None:
        if self._handle is not None and os.name == "nt":
            handle = self._handle
            self._handle = None
            try:
                from ctypes import wintypes

                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.CloseHandle.argtypes = [wintypes.HANDLE]
                k32.CloseHandle.restype = wintypes.BOOL
                k32.CloseHandle(handle)
            except Exception:
                pass


class _DiskWatchdogState:
    __slots__ = ("triggered", "_job")

    def __init__(self, job: _WindowsProcessTreeJob) -> None:
        self.triggered = False
        self._job = job

    def terminate_tree(self) -> None:
        self._job.terminate()


@contextmanager
def disk_headroom_watchdog(
    path: Path,
    proc: subprocess.Popen[Any],
    min_free_bytes: int = DEFAULT_MIN_DOWNLOAD_FREE_BYTES,
    interval: float = 1.0,
) -> Iterator[_DiskWatchdogState]:
    """Independently monitor volume free space and terminate the full child process tree on exhaustion."""
    job = _WindowsProcessTreeJob(proc)
    state = _DiskWatchdogState(job)
    stop = threading.Event()

    def _watch() -> None:
        while not stop.wait(interval):
            if proc.poll() is not None:
                return
            try:
                ensure_disk_headroom(path, min_free_bytes)
            except OSError:
                state.triggered = True
                job.terminate()
                return

    thread = threading.Thread(target=_watch, name="spatial-disk-watchdog", daemon=True)
    thread.start()
    try:
        yield state
    finally:
        stop.set()
        thread.join(timeout=1.5)
        if proc.poll() is None:
            job.terminate()
        job.close()


class CacheRemovalError(RuntimeError):
    pass


class CacheCapacityError(RuntimeError):
    def __init__(
        self,
        used: int,
        limit: int,
        reserve: int,
        evicted: list[str],
        *,
        disk_constrained: bool = False,
        disk_free: int | None = None,
        recycle_reclaimed_disk: bool = True,
    ):
        if disk_constrained:
            msg = (
                f"{DISK_FULL_USER_MESSAGE}（已自动清理旧缓存至回收站）"
                if evicted
                else DISK_FULL_USER_MESSAGE
            )
        else:
            msg = f"缓存容量不足：已用 {used} 字节，上限 {limit} 字节，需预留 {reserve} 字节"
        super().__init__(msg)
        self.used = used
        self.limit = limit
        self.reserve = reserve
        self.evicted = evicted
        self.disk_constrained = disk_constrained
        self.disk_free = disk_free
        self.recycle_reclaimed_disk = recycle_reclaimed_disk


@dataclass(slots=True)
class CacheEntryInfo:
    job_id: str
    path: Path
    size_bytes: int
    last_touch_ts: float
    evictable: bool
    priority: int = 1


class CacheInventory:
    """Single-owner byte counters. Only startup and the calibration worker enumerate files."""

    def __init__(self) -> None:
        self.used_bytes = 0
        self.generation = 0
        self._files: dict[str, dict[str, int]] = {}
        self._sizes: dict[str, int] = {}
        self.previews: dict[str, tuple[float, int]] = {}

    def size(self, owner: str) -> int:
        return self._sizes.get(owner, 0)

    def record(self, owner: str, name: str, size: int, mtime: float = 0) -> None:
        files = self._files.setdefault(owner, {})
        if owner == "_preview2d" and name.endswith(".mp4") and "/" not in name:
            self.previews[name] = (mtime, size)
        if files.get(name) == size:
            return
        change = size - files.get(name, 0)
        files[name] = size
        self._sizes[owner] = self.size(owner) + change
        self.used_bytes += change
        self.generation += 1

    def discard(self, owner: str, name: str | None = None) -> int:
        if name is None:
            self._files.pop(owner, None)
            removed = self._sizes.pop(owner, 0)
        else:
            removed = self._files.get(owner, {}).pop(name, 0)
            self._sizes[owner] = self.size(owner) - removed
            if owner == "_preview2d":
                self.previews.pop(name, None)
        self.used_bytes -= removed
        self.generation += 1
        return removed

    def discard_prefix(self, owner: str, prefix: str) -> None:
        for name in list(self._files.get(owner, {})):
            if name.startswith(prefix):
                self.discard(owner, name)

    def discard_staging(self, owner: str) -> None:
        self.discard_prefix(owner, "_full_stage/")

    @classmethod
    def scan(cls, root: Path) -> CacheInventory:
        inventory = cls()

        def visit(directory: Path, owner: str = "", prefix: str = "") -> None:
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                visit(Path(entry.path), owner or entry.name, prefix + entry.name + "/" if owner else "")
                            elif entry.is_file(follow_symlinks=False):
                                st = entry.stat(follow_symlinks=False)
                                inventory.record(owner, prefix + entry.name, st.st_size, st.st_mtime)
                        except FileNotFoundError:
                            continue  # Concurrent rename or recycling.
            except FileNotFoundError:
                return

        visit(root)
        return inventory


def directory_size_bytes(directory: Path) -> int:
    return CacheInventory.scan(directory).used_bytes


class CacheManager:
    """Configurable LRU disk cache manager scoped strictly to `cache_dir`."""

    def __init__(
        self,
        cache_dir: Path,
        max_cache_bytes: int,
        *,
        min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    ) -> None:
        self.cache_dir = cache_dir.resolve()
        self.max_cache_bytes = max(64 * 1024 * 1024, int(max_cache_bytes))
        self.min_free_bytes = max(0, int(min_free_bytes))
        self._same_volume_recycle_stalled = False
        self._stalled_free_snapshot: int | None = None
        self._last_confirmed_disk_gap = 0
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def disk_free_bytes(self) -> int | None:
        try:
            return int(shutil.disk_usage(self.cache_dir).free)
        except OSError:
            return None

    def effective_limit_bytes(self, used_bytes: int) -> int:
        disk_free = self.disk_free_bytes()
        if disk_free is None:
            return self.max_cache_bytes
        disk_limit = max(0, int(used_bytes)) + max(0, disk_free - self.min_free_bytes)
        return min(self.max_cache_bytes, disk_limit)

    def usage_summary(self, used_bytes: int) -> dict[str, int | bool | None]:
        used = max(0, int(used_bytes))
        disk_free = self.disk_free_bytes()
        if disk_free is None:
            return {
                "used_bytes": used,
                "limit_bytes": self.max_cache_bytes,
                "configured_limit_bytes": self.max_cache_bytes,
                "disk_free_bytes": None,
                "disk_constrained": False,
            }
        disk_limit = used + max(0, disk_free - self.min_free_bytes)
        effective = min(self.max_cache_bytes, disk_limit)
        return {
            "used_bytes": used,
            "limit_bytes": effective,
            "configured_limit_bytes": self.max_cache_bytes,
            "disk_free_bytes": disk_free,
            "disk_constrained": disk_limit < self.max_cache_bytes or disk_free < self.min_free_bytes,
        }

    def job_dir(self, job_id: str) -> Path:
        if not job_id or any(sep in job_id for sep in ("/", "\\", "..")):
            raise ValueError(f"Invalid job_id: {job_id!r}")
        p = (self.cache_dir / job_id).resolve()
        if not p.is_relative_to(self.cache_dir):
            raise ValueError(f"Job path escapes cache_dir: {p}")
        return p

    def remove_job_cache(self, job_id: str) -> bool:
        for attempt in range(3):
            try:
                return recycle_inside_cache(self.job_dir(job_id), self.cache_dir)
            except Exception as exc:
                if isinstance(exc, OSError) and attempt < 2:
                    time.sleep(0.15)
                    continue
                logger.warning("Failed to recycle job cache %s: %s", job_id, exc)
                return False
        return False

    def total_usage_bytes(self) -> int:
        return directory_size_bytes(self.cache_dir)

    def enforce_quota(
        self,
        entries: Iterable[CacheEntryInfo],
        reserve_bytes: int = 0,
        *,
        inventory: CacheInventory | None = None,
        used_bytes: int | None = None,
        previews: dict[str, tuple[float, int]] | None = None,
        on_preview_evicted: Callable[[str], None] | None = None,
        on_before_evict: Callable[[str], bool] | None = None,
        on_after_evict: Callable[[str, bool], None] | None = None,
    ) -> list[str]:
        """Evict oldest failed/finished (`evictable=True`) items until logical quota and free disk space are satisfied."""
        entry_list = list(entries)
        if used_bytes is not None:
            total = int(used_bytes)
            preview_map = dict(previews) if previews is not None else {}
        else:
            if inventory is None:
                inventory = CacheInventory.scan(self.cache_dir)
            total = inventory.used_bytes
            preview_map = dict(inventory.previews)

        reserve = max(0, reserve_bytes)
        quota_budget = self.max_cache_bytes - reserve

        def _disk_gap(free: int | None, previous_gap: int = 0) -> int:
            if self.min_free_bytes <= 0:
                return 0
            if free is None:
                # Preserve a previously confirmed physical gap if re-sampling fails transiently.
                return previous_gap
            return max(0, self.min_free_bytes + reserve - free)

        disk_free = self.disk_free_bytes()
        if disk_free is not None:
            disk_gap = _disk_gap(disk_free, 0)
            if disk_gap == 0:
                self._last_confirmed_disk_gap = 0
                self._same_volume_recycle_stalled = False
                self._stalled_free_snapshot = None
            else:
                self._last_confirmed_disk_gap = disk_gap
                if (
                    self._stalled_free_snapshot is not None
                    and disk_free >= self._stalled_free_snapshot + 64 * 1024 * 1024
                ):
                    self._same_volume_recycle_stalled = False
                    self._stalled_free_snapshot = None
        else:
            # Preserve prior confirmed physical gap across calls until a successful sample proves recovery.
            disk_gap = self._last_confirmed_disk_gap if (
                self._same_volume_recycle_stalled or self._last_confirmed_disk_gap > 0
            ) else 0
            if self._same_volume_recycle_stalled and disk_gap == 0 and self.min_free_bytes > 0:
                disk_gap = 1

        quota_gap = max(0, total - quota_budget)
        if quota_gap == 0 and disk_gap == 0:
            return []

        recycle_reclaimed_disk = (not self._same_volume_recycle_stalled) and (disk_free is not None)

        def _note_recycled(freed_size: int, free_before: int | None) -> None:
            nonlocal disk_free, disk_gap, recycle_reclaimed_disk
            sampled = self.disk_free_bytes()
            if sampled is not None:
                disk_free = sampled
                disk_gap = _disk_gap(sampled, disk_gap)
                self._last_confirmed_disk_gap = disk_gap
                if disk_gap == 0:
                    self._same_volume_recycle_stalled = False
                    self._stalled_free_snapshot = None
                elif free_before is not None and freed_size >= 1024 * 1024:
                    min_expected_gain = max(1, freed_size // 4)
                    if (sampled - free_before) < min_expected_gain:
                        recycle_reclaimed_disk = False
                        self._same_volume_recycle_stalled = True
                        self._stalled_free_snapshot = sampled
            else:
                disk_gap = _disk_gap(None, disk_gap)
                if disk_gap > 0:
                    # Cannot verify physical space gain on sample failure: stop wiping healthy caches.
                    self._last_confirmed_disk_gap = max(self._last_confirmed_disk_gap, disk_gap)
                    recycle_reclaimed_disk = False

        # Reclaim transient 2D preview files under `_preview2d` first so they never starve 3D cache quota.
        preview_dir = self.cache_dir / "_preview2d"
        if preview_map:
            preview_files = sorted((stamp, size, preview_dir / name)
                                   for name, (stamp, size) in preview_map.items())
            for _mtime, sz, p in preview_files:
                if quota_gap == 0 and disk_gap == 0:
                    break
                try:
                    free_before = self.disk_free_bytes()
                    if recycle_inside_cache(p, preview_dir):
                        if on_preview_evicted is not None:
                            on_preview_evicted(p.name)
                        elif inventory is not None:
                            inventory.discard("_preview2d", p.name)
                        total = max(0, total - sz)
                        quota_gap = max(0, total - quota_budget)
                        _note_recycled(sz, free_before)
                        logger.info(
                            "Evicted 2D preview cache %s to free space for 3D quota (freed %.1f MB)",
                            p.name,
                            sz / (1024 * 1024),
                        )
                except OSError as exc:
                    logger.warning("Skipped locked 2D preview file %s during quota reclaim: %s", p.name, exc)
            if quota_gap == 0 and disk_gap == 0:
                return []

        evictable = sorted(
            (e for e in entry_list if e.evictable),
            key=lambda e: (e.priority, e.last_touch_ts),
        )
        evicted_ids: list[str] = []
        evicted_set: set[str] = set()

        def _try_evict(entry: CacheEntryInfo) -> bool:
            nonlocal total, quota_gap
            if entry.job_id in evicted_set:
                return False
            if on_before_evict is not None and not on_before_evict(entry.job_id):
                return False
            free_before = self.disk_free_bytes()
            removed = False
            try:
                removed = recycle_inside_cache(entry.path, self.cache_dir)
            except Exception as exc:
                logger.warning("Failed to recycle cache for %s: %s", entry.job_id, exc)
            if on_after_evict is not None:
                on_after_evict(entry.job_id, removed)
            elif removed and inventory is not None:
                inventory.discard(entry.job_id)
            if removed:
                total = max(0, total - entry.size_bytes)
                quota_gap = max(0, total - quota_budget)
                evicted_ids.append(entry.job_id)
                evicted_set.add(entry.job_id)
                _note_recycled(entry.size_bytes, free_before)
                logger.info(
                    "LRU evicted cached job %s (freed %.1f MB)",
                    entry.job_id,
                    entry.size_bytes / (1024 * 1024),
                )
                return True
            return False

        evictable_total = sum(e.size_bytes for e in evictable)
        quota_unmet = total - evictable_total > quota_budget
        disk_unmet = disk_gap > 0 and evictable_total < disk_gap
        if quota_unmet or disk_unmet:
            if disk_gap > 0:
                # Reclaim failed dead caches even when physical free space cannot be recovered on its own.
                for entry in evictable:
                    if entry.priority == 0:
                        _try_evict(entry)
                raise CacheCapacityError(
                    total,
                    self.effective_limit_bytes(total),
                    reserve,
                    evicted_ids,
                    disk_constrained=True,
                    disk_free=disk_free,
                    recycle_reclaimed_disk=recycle_reclaimed_disk,
                )
            raise CacheCapacityError(total, self.max_cache_bytes, reserve, [])

        for entry in evictable:
            if quota_gap == 0 and disk_gap == 0:
                break
            if entry.priority > 0 and disk_gap > 0 and not recycle_reclaimed_disk:
                # Physical deficit cannot be verified/solved by same-volume recycling; admission will fail anyway,
                # so avoid wiping healthy caches in vain even when a logical quota gap also exists.
                break
            _try_evict(entry)

        if disk_gap > 0:
            # Always clean remaining failed dead caches before reporting physical disk exhaustion.
            for entry in evictable:
                if entry.priority == 0 and entry.job_id not in evicted_set:
                    _try_evict(entry)
            if disk_gap > 0:
                raise CacheCapacityError(
                    total,
                    self.effective_limit_bytes(total),
                    reserve,
                    evicted_ids,
                    disk_constrained=True,
                    disk_free=disk_free,
                    recycle_reclaimed_disk=recycle_reclaimed_disk,
                )

        if quota_gap > 0:
            raise CacheCapacityError(
                total,
                self.max_cache_bytes,
                reserve,
                evicted_ids,
                disk_constrained=False,
                disk_free=disk_free,
            )
        return evicted_ids
