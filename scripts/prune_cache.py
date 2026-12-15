"""Retention for the tonie-podcast-sync work cache (downloaded/converted audio of earlier runs).

Keeps:
- `prepared/` untouched (the files currently assigned to the Tonies),
- the audio of the newest `keep_runs` verified runs per Tonie, including their `<run>-previous` copies,
- `.pending/<run>` audio younger than `pending_days` (unverified work that may still need checking),
- every non-audio file (manifests, verified JSON, notes), so the run history stays readable.

Everything else loses only its audio files. Run standalone (`python3 scripts/prune_cache.py [--dry-run]`);
`refresh_random.py` calls it best-effort after a verified upload.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".flac"}
RUN_RE = re.compile(r"^(?P<run>.+-(?P<stamp>\d{8}-\d{6}))(?P<previous>-previous)?$")
DEFAULT_CACHE = Path.home() / ".cache" / "tonie-podcast-sync"


def _tonie_of(run_dir: Path) -> str | None:
    try:
        return str(json.loads((run_dir / "manifest.json").read_text())["tonie"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _audio(directory: Path) -> list[Path]:
    return [p for p in directory.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES]


def plan(cache_dir: Path, keep_runs: int = 3, pending_days: int = 14, now: float | None = None) -> list[Path]:
    """Return the audio files that the retention rule would delete."""
    now = time.time() if now is None else now
    runs: dict[str, tuple[str, str | None]] = {}  # run name -> (stamp, tonie)
    dirs: dict[str, list[Path]] = {}
    for child in cache_dir.iterdir():
        if not child.is_dir() or child.name in ("prepared", ".pending"):
            continue
        m = RUN_RE.match(child.name)
        key = m.group("run") if m else child.name
        dirs.setdefault(key, []).append(child)
        if m and not m.group("previous"):
            runs[key] = (m.group("stamp"), _tonie_of(child))
    keep: set[str] = set()
    by_tonie: dict[str, list[tuple[str, str]]] = {}
    for name, (stamp, tonie) in runs.items():
        if tonie:
            by_tonie.setdefault(tonie, []).append((stamp, name))
    for entries in by_tonie.values():
        keep.update(name for _, name in sorted(entries, reverse=True)[:keep_runs])
    doomed = [f for key, group in dirs.items() if key not in keep for d in group for f in _audio(d)]
    pending = cache_dir / ".pending"
    if pending.is_dir():
        for child in pending.iterdir():
            if child.is_dir() and now - child.stat().st_mtime > pending_days * 86400:
                doomed.extend(_audio(child))
    return sorted(doomed)


def prune(cache_dir: Path = DEFAULT_CACHE, keep_runs: int = 3, pending_days: int = 14,
          dry_run: bool = False, now: float | None = None) -> tuple[int, int]:
    """Delete planned audio files. Returns (file count, bytes)."""
    if not cache_dir.is_dir():
        return 0, 0
    files = plan(cache_dir, keep_runs, pending_days, now)
    total = 0
    for f in files:
        total += f.stat().st_size
        if not dry_run:
            f.unlink()
    return len(files), total


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Prune old audio from the tonie-podcast-sync work cache.")
    ap.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--keep-runs", type=int, default=3)
    ap.add_argument("--pending-days", type=int, default=14)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    count, size = prune(args.cache_dir, args.keep_runs, args.pending_days, args.dry_run)
    print(json.dumps({"status": "dry_run" if args.dry_run else "ok", "files": count, "mib": round(size / 2**20)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
