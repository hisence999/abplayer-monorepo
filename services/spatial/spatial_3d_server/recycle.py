from __future__ import annotations

from pathlib import Path
from send2trash import send2trash


def recycle_inside_cache(target: Path, cache_root: Path) -> bool:
    """Move a cache file or job directory inside `cache_root` to the OS Recycle Bin.

    Strictly verifies path containment inside `cache_root` and never uses
    permanent deletion APIs (`os.remove`, `os.unlink`, `shutil.rmtree`).
    """
    resolved_root = cache_root.resolve()
    resolved_target = target.resolve()
    if resolved_target == resolved_root:
        raise ValueError(f"Refusing to recycle cache root itself: {resolved_root}")
    if not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Refusing to recycle path outside cache_root ({resolved_root}): {resolved_target}")
    if not resolved_target.exists():
        return False
    send2trash(str(resolved_target))
    return True
