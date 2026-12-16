#!/usr/bin/env python3
"""Put N random, not yet used podcast episodes on a Kreativ-Tonie, optionally followed by a fixed file.

Run with the tonie-podcast-sync venv Python, e.g.:

    ~/.local/share/tonie-podcast-sync/.venv/bin/python scripts/refresh_random.py \
        --tonie benjamin --podcast "alle gegen nico" --count 2

"Not yet used" means: not heard by this child in the current listening cycle of this series and not a
current chapter on any Tonie of the account (so both Tonies never carry the same episode). The listening
history keeps one list per child and series, keyed "<tonie>+<podcast>" (--history-file, appended after
every verified upload). Siblings do not block each other. --reset-cycle (only on the user's explicit
wish) archives the current cycle and starts a new one; archived cycles are never deleted.

Nothing on the Tonie changes when no fitting selection exists (exit code 3).
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import html
import os
import json
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

if __name__ == "__main__" and os.environ.get("PYTHONPATH") and not sys.flags.ignore_environment:
    # A caller's PYTHONPATH (e.g. the Hermes runtime's own site-packages) shadows the venv's pinned
    # pydantic & co. and breaks imports; re-exec isolated from PYTHON* variables.
    os.execv(sys.executable, [sys.executable, "-E", *sys.argv])

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import tonie_sync  # noqa: E402

CAPACITY_SEC = 5370  # default safety ceiling below the 90-minute Kreativ-Tonie limit
TONIE_LIMIT_SEC = 5400  # hard 90-minute Kreativ-Tonie limit
PER_TRACK_MARGIN_SEC = 10
MAX_TITLE_LEN = 58
DEFAULT_MIN_SEC = 600
LATER_PART = re.compile(r"teil\s*[2-9]", re.IGNORECASE)
EXIT_NO_SELECTION = 3
EXIT_VERIFIED_UNRECORDED = 4
PENDING_DIR = ".pending"  # unverified work, never counted as used
HISTORY_FILE = "listening-history.json"


def norm(title: str) -> str:
    """Normalize a title for prefix comparison (cloud titles may be shortened)."""
    return re.sub(r"[^a-z0-9äöüß]", "", title.lower().split("|")[0].rstrip("…"))


def is_used(title: str, used: list[str]) -> bool:
    n = norm(title)
    return any(n.startswith(u) or u.startswith(n) for u in used if u)


def parse_duration(raw: object) -> int:
    seconds = 0
    for part in str(raw or "0").split(":"):
        seconds = seconds * 60 + int(float(part or 0))
    return seconds


def short_title(title: str) -> str:
    return title if len(title) <= MAX_TITLE_LEN else title[: MAX_TITLE_LEN - 3] + "…"


def build_pool(entries: list[dict], used: list[str], min_sec: int) -> list[dict]:
    """Return unique, complete, unused episodes as dicts with title/url/seconds."""
    pool, seen_titles, seen_urls = [], set(), set()
    for entry in entries:
        enclosures = entry.get("enclosures") or []
        if not enclosures:
            continue
        url = enclosures[0].get("href")
        title = re.sub(r"\s+", " ", html.unescape(entry.get("title", ""))).strip()
        seconds = parse_duration(entry.get("itunes_duration"))
        key = norm(title)
        if not url or not key or key in seen_titles or url in seen_urls:
            continue
        if seconds < min_sec or LATER_PART.search(title) or is_used(title, used):
            continue
        seen_titles.add(key)
        seen_urls.add(url)
        pool.append({"title": title, "url": url, "seconds": seconds})
    return pool


def choose(pool: list[dict], count: int, budget_sec: float, rng: random.Random, attempts: int = 5000) -> list[dict] | None:
    """Pick `count` distinct episodes whose RSS durations (plus margin) fit the budget."""
    if len(pool) < count:
        return None
    for _ in range(attempts):
        pick = rng.sample(pool, count)
        if sum(e["seconds"] + PER_TRACK_MARGIN_SEC for e in pick) < budget_sec:
            return pick
    return None


def probe(path: Path) -> dict:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_format", "-of", "json", str(path)])
    return json.loads(out)["format"]


def write_json_atomic(path: Path, data: object) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as file:
            file.write(json.dumps(data, ensure_ascii=False, indent=2))
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def history_key(slug: str, podcast_key: str) -> str:
    return f"{slug}+{podcast_key}"


def load_listening(path: Path, allow_missing: bool = False) -> dict:
    """Per child and series listening lists. A missing file fails closed unless explicitly initialised,
    so a moved or mistyped history never silently turns into "nothing heard"."""
    if not path.exists():
        if not allow_missing:
            raise SystemExit(f"listening history missing: {path} (first run: add --init-history)")
        return {"schema_version": 1, "lists": {}}
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("lists"), dict):
        raise SystemExit(f"invalid listening history (needs a lists object): {path}")
    return data


def listening_entry(data: dict, slug: str, podcast_key: str) -> dict:
    return data["lists"].setdefault(history_key(slug, podcast_key), {
        "tonie": slug, "podcast": podcast_key, "cycle_started": now_iso(), "heard": [], "past_cycles": []})


def heard_titles(data: dict, slug: str, podcast_key: str) -> list[str]:
    return [h["title"] for h in data["lists"].get(history_key(slug, podcast_key), {}).get("heard", [])]


def reset_cycle(data: dict, slug: str, podcast_key: str) -> None:
    """Archive the current cycle (kept forever) and start an empty one."""
    entry = listening_entry(data, slug, podcast_key)
    stamp = now_iso()
    if entry["heard"]:
        entry["past_cycles"].append({"started": entry["cycle_started"], "ended": stamp, "heard": entry["heard"]})
    entry["heard"], entry["cycle_started"] = [], stamp


def record_heard(data: dict, slug: str, podcast_key: str, titles: list[str]) -> None:
    entry = listening_entry(data, slug, podcast_key)
    known = [norm(h["title"]) for h in entry["heard"]]
    stamp = now_iso()
    for title in titles:
        if title and norm(title) not in known:
            entry["heard"].append({"title": title, "at": stamp})
            known.append(norm(title))


def commit_history(path: Path, slug: str, podcast_key: str, titles: list[str], reset: bool,
                   allow_missing: bool = False) -> None:
    """Re-read, apply an optional cycle reset plus the verified titles, write, all under one file lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load_listening(path, allow_missing=allow_missing)
        if reset:
            reset_cycle(data, slug, podcast_key)
        record_heard(data, slug, podcast_key, titles)
        write_json_atomic(path, data)


def record_or_park(path: Path, slug: str, podcast_key: str, titles: list[str], reset: bool, run_name: str,
                   allow_missing: bool = False) -> Path | None:
    """Commit verified titles; if that fails, park them in a sidecar file so they are never lost."""
    try:
        commit_history(path, slug, podcast_key, titles, reset, allow_missing)
        return None
    except BaseException as error:  # noqa: BLE001 - the upload is verified, keep the evidence whatever failed
        sidecar = path.with_name(f"{path.stem}.pending-{run_name}.json")
        sidecar.write_text(json.dumps({"key": history_key(slug, podcast_key), "tonie": slug, "podcast": podcast_key,
                                       "reset_cycle": reset, "titles": titles, "at": now_iso(),
                                       "error": repr(error)}, ensure_ascii=False, indent=2))
        return sidecar


def matches(state: list[tuple[str, float]], titles: list[str], seconds: list[float]) -> bool:
    """True when the cloud chapters equal the expected titles with settled, matching durations."""
    return [s[0] for s in state] == titles and all(s[1] > 0 and abs(s[1] - e) < 10 for s, e in zip(state, seconds))


def download(url: str, target: Path) -> None:
    import requests

    with requests.get(url, stream=True, timeout=180) as response:
        response.raise_for_status()
        with target.open("wb") as file:
            for chunk in response.iter_content(1 << 20):
                file.write(chunk)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     allow_abbrev=False)
    parser.add_argument("--tonie", required=True, help="Tonie slug or alias from tonies.toml")
    parser.add_argument("--podcast", required=True, help="Podcast alias from list-podcasts or a feed URL")
    parser.add_argument("--count", type=int, default=2)
    parser.add_argument("--append-file", type=Path, help="Fixed MP3 played after the episodes, e.g. a meditation")
    parser.add_argument("--append-title", help="Chapter title for --append-file (default: its ID3 title)")
    parser.add_argument("--min-seconds", type=int, help="Skip shorter feed items (default: catalog value or 600)")
    parser.add_argument("--exclude", action="append", default=[], help="Additional title to treat as used")
    parser.add_argument("--cache-dir", type=Path, default=Path.home() / ".cache" / "tonie-podcast-sync")
    parser.add_argument("--history-file", type=Path, default=tonie_sync.config_file().parent / HISTORY_FILE,
                        help="listening lists per child and series (default: next to tonies.toml)")
    parser.add_argument("--reset-cycle", action="store_true",
                        help="start a new listening cycle for this child and series (only on explicit wish)")
    parser.add_argument("--ledger", type=Path, help=argparse.SUPPRESS)  # retired; the history file replaces it
    parser.add_argument("--capacity-sec", type=int, default=CAPACITY_SEC,
                        help=f"playlist ceiling in seconds (default {CAPACITY_SEC}, max {TONIE_LIMIT_SEC})")
    parser.add_argument("--init-history", action="store_true",
                        help="allow a missing history file (very first run only)")
    parser.add_argument("--dry-run", action="store_true", help="Select and report only; change nothing")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.ledger:
        print("note: --ledger is retired and ignored; per child+series lists in --history-file apply", file=sys.stderr)

    import feedparser
    import requests
    from tonie_podcast_sync.cli import _create_tonie_podcast_sync

    tonies = tonie_sync.load_skill_config()
    slug = tonie_sync.resolve_tonie(args.tonie, tonies)
    tonie_id = tonies[slug]["id"]
    podcast = tonie_sync.resolve_podcast(args.podcast)
    catalog = tonie_sync.PODCASTS.get(podcast["slug"] or "", {})
    min_sec = args.min_seconds if args.min_seconds is not None else int(catalog.get("min_episode_sec", DEFAULT_MIN_SEC))
    label = podcast["slug"] or "feed"
    podcast_key = podcast["slug"] or podcast["feed"]
    key = history_key(slug, podcast_key)

    capacity = min(args.capacity_sec, TONIE_LIMIT_SEC - 1)
    budget: float = capacity
    append_title = None
    if args.append_file:
        if not args.append_file.is_file():
            print(json.dumps({"status": "error", "reason": f"append file not found: {args.append_file}"}))
            return 2
        append_title = args.append_title or probe(args.append_file).get("tags", {}).get("title") or args.append_file.stem
        budget -= float(probe(args.append_file)["duration"]) + PER_TRACK_MARGIN_SEC

    client = _create_tonie_podcast_sync()
    cloud = list(client.get_tonies())
    cloud_titles = [c.title for t in cloud for c in t.chapters if not append_title or norm(c.title) != norm(append_title)]
    print("BEFORE", json.dumps({t.id: [c.title for c in t.chapters] for t in cloud}, ensure_ascii=False), flush=True)

    listening = load_listening(args.history_file, allow_missing=args.init_history)
    if args.reset_cycle:  # in memory only; persisted together with the verified upload (commit_history)
        reset_cycle(listening, slug, podcast_key)
    heard = heard_titles(listening, slug, podcast_key)
    used = [norm(t) for t in cloud_titles + heard + args.exclude if t]

    response = requests.get(podcast["feed"], timeout=60)
    response.raise_for_status()
    pool = build_pool(feedparser.parse(response.content).entries, used, min_sec)
    pick = choose(pool, args.count, budget, random.SystemRandom())
    if pick is None:
        print(json.dumps({"status": "no_selection", "unused_pool": len(pool), "history_key": key,
                          "heard_in_cycle": len(heard), "tonie_unchanged": True}, ensure_ascii=False))
        return EXIT_NO_SELECTION
    print("SELECTED", json.dumps([(e["title"], e["seconds"]) for e in pick], ensure_ascii=False), flush=True)
    if args.dry_run:
        print(json.dumps({"status": "dry_run", "titles": [e["title"] for e in pick], "unused_pool": len(pool),
                          "history_key": key, "heard_in_cycle": len(heard)}, ensure_ascii=False))
        return 0

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_name = f"{label}-{slug}-{stamp}"
    work = args.cache_dir / PENDING_DIR / run_name  # promoted to the archive only after verification
    prepared_dir = args.cache_dir / "prepared"
    previous_dir = args.cache_dir / f"{run_name}-previous"
    work.mkdir(parents=True)
    prepared_dir.mkdir(parents=True, exist_ok=True)
    for i, episode in enumerate(pick, 1):
        source, out = work / f"source-{i}.mp3", work / f"{i}.mp3"
        download(episode["url"], source)
        episode["upload_title"] = short_title(episode["title"])
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-vn", "-c:a", "libmp3lame", "-q:a", "2",
             "-metadata", "title=" + episode["upload_title"], str(out)],
            check=True,
        )
        source.unlink()
        episode["actual_seconds"] = float(probe(out)["duration"])
        episode["file"] = out
    total = sum(e["actual_seconds"] for e in pick) + (capacity - budget if args.append_file else 0)
    if total >= capacity:
        print(json.dumps({"status": "too_long", "total_sec": total, "tonie_unchanged": True}))
        return EXIT_NO_SELECTION

    stable = []
    for i, episode in enumerate(pick, 1):
        target = prepared_dir / f"{i:02}-{label}-{slug}.mp3"
        if target.exists():
            previous_dir.mkdir(exist_ok=True)
            shutil.copy2(target, previous_dir / f"previous-{i}.mp3")
        shutil.copy2(episode["file"], target)
        stable.append(target)
    expected = [e["upload_title"] for e in pick]
    expected_seconds = [e["actual_seconds"] for e in pick]
    if args.append_file:
        stable.append(args.append_file.resolve())
        expected.append(append_title)
        expected_seconds.append(float(probe(args.append_file)["duration"]))
    if not all(p.is_file() for p in stable):
        print(json.dumps({"status": "error", "reason": "prepared file missing", "tonie_unchanged": True}))
        return 2

    # Persist the durable assignment with neutral filters, so later config-driven syncs match.
    cli = [sys.executable, str(SCRIPT_DIR / "tonie_sync.py")]
    assign = cli + ["assign", "--tonie", slug, "--episode-sorting", "manual", "--maximum-length", "90",
                    "--episode-min-duration-sec", "0", "--episode-max-duration-sec", "5400",
                    "--volume-adjustment", "0", "--wipe", "true"]
    for path in stable:
        assign += ["--audio-file", str(path)]
    subprocess.run(assign, check=True)

    # Upload with explicit parameters; a dry run first must select the complete list before any wipe.
    upload = {"max_minutes": 90, "sort_order": "manual", "volume_adjustment": 0,
              "episode_min_duration_sec": 0, "episode_max_duration_sec": 5400}
    planned = client.sync_files_to_tonie(stable, tonie_id, wipe=True, dry_run=True, **upload)
    if len(planned) != len(stable):
        print(json.dumps({"status": "error", "reason": "uploader would drop files", "planned": len(planned),
                          "expected": len(stable), "tonie_unchanged": True}))
        return 2
    client.sync_files_to_tonie(stable, tonie_id, wipe=True, dry_run=False, **upload)

    state: list[tuple[str, float]] = []
    for attempt in range(30):
        client = _create_tonie_podcast_sync()
        target = next(t for t in client.get_tonies() if t.id == tonie_id)
        state = [(c.title, c.seconds) for c in target.chapters]
        print("CHECK", json.dumps(state, ensure_ascii=False), flush=True)
        if matches(state, expected, expected_seconds):
            break
        if attempt == 20 and matches(state, expected[:-1], expected_seconds[:-1]):
            # Only the last chapter was silently dropped while all earlier ones settled correctly.
            client._api.upload_file_to_tonie(target, stable[-1], expected[-1])
        time.sleep(10)
    else:
        print(json.dumps({"status": "verification_failed", "cloud": state}, ensure_ascii=False))
        return 1

    titles = [e["title"] for e in pick]
    # Record first: the Tonie is already wiped and verified, so the history must never miss these titles.
    sidecar = record_or_park(args.history_file, slug, podcast_key, titles, args.reset_cycle, run_name,
                             allow_missing=args.init_history)
    summary = {"status": "ok", "tonie": slug, "history_key": key, "titles": titles, "appended": append_title,
               "total_sec": round(sum(s[1] for s in state)), "unused_left": len(pool) - len(pick)}
    try:
        archived = args.cache_dir / run_name
        work.rename(archived)
        (archived / "manifest.json").write_text(
            json.dumps({"podcast": podcast["name"], "tonie": slug,
                        "episodes": [{k: v for k, v in e.items() if k != "file"} for e in pick],
                        "verified_cloud": state}, ensure_ascii=False, indent=2)
        )
    except OSError as error:  # archive bookkeeping only; the upload and history are done
        print(f"warning: could not archive run {run_name}: {error}", file=sys.stderr)
    try:  # retention: keep audio of the newest runs per Tonie only (see prune_cache.py)
        import prune_cache
        prune_cache.prune(args.cache_dir)
    except Exception as error:  # noqa: BLE001 - cache hygiene must never fail a verified upload
        print(f"warning: cache prune failed: {error}", file=sys.stderr)
    if sidecar is not None:
        summary.update(status="verified_unrecorded", pending_file=str(sidecar))
        print("VERIFIED_UNRECORDED", json.dumps(summary, ensure_ascii=False), flush=True)
        return EXIT_VERIFIED_UNRECORDED
    print("VERIFIED", json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
