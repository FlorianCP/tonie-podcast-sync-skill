#!/usr/bin/env python3
"""Put N random, not yet used podcast episodes on a Kreativ-Tonie, optionally followed by a fixed file.

Run with the tonie-podcast-sync venv Python, e.g.:

    ~/.local/share/tonie-podcast-sync/.venv/bin/python scripts/refresh_random.py \
        --tonie benjamin --podcast "alle gegen nico" --count 2

"Not yet used" means: not a current chapter on any Tonie of the account, not listed in the shared
history file (--history, appended after every verified upload) and not the ID3 title of any MP3 under
the cache directory. With --ledger, the ledger's used_titles replace both histories (listening-cycle
mode after a deliberate reset) and verified uploads are appended to the ledger instead.

Nothing on the Tonie changes when no fitting selection exists (exit code 3).
"""
from __future__ import annotations

import argparse
import datetime
import html
import json
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import tonie_sync  # noqa: E402

CAPACITY_SEC = 5370  # safety ceiling below the 90-minute Kreativ-Tonie limit
PER_TRACK_MARGIN_SEC = 10
MAX_TITLE_LEN = 58
DEFAULT_MIN_SEC = 600
LATER_PART = re.compile(r"teil\s*[2-9]", re.IGNORECASE)
EXIT_NO_SELECTION = 3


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


def cached_titles(cache_dir: Path) -> list[str]:
    titles = []
    for path in cache_dir.rglob("*.mp3"):
        try:
            titles.append(probe(path).get("tags", {}).get("title", ""))
        except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
            continue
    return titles


def load_history(path: Path) -> list[str]:
    return list(json.loads(path.read_text())) if path.exists() else []


def save_history(path: Path, titles: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    unique = list(dict.fromkeys(t for t in titles if t))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(unique, ensure_ascii=False, indent=2))
    tmp.replace(path)


def download(url: str, target: Path) -> None:
    import requests

    with requests.get(url, stream=True, timeout=180) as response:
        response.raise_for_status()
        with target.open("wb") as file:
            for chunk in response.iter_content(1 << 20):
                file.write(chunk)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tonie", required=True, help="Tonie slug or alias from tonies.toml")
    parser.add_argument("--podcast", required=True, help="Podcast alias from list-podcasts or a feed URL")
    parser.add_argument("--count", type=int, default=2)
    parser.add_argument("--append-file", type=Path, help="Fixed MP3 played after the episodes, e.g. a meditation")
    parser.add_argument("--append-title", help="Chapter title for --append-file (default: its ID3 title)")
    parser.add_argument("--min-seconds", type=int, help="Skip shorter feed items (default: catalog value or 600)")
    parser.add_argument("--exclude", action="append", default=[], help="Additional title to treat as used")
    parser.add_argument("--ledger", type=Path, help="Listening-cycle JSON with used_titles (cycle mode)")
    parser.add_argument("--cache-dir", type=Path, default=Path.home() / ".cache" / "tonie-podcast-sync")
    parser.add_argument("--history", type=Path, default=tonie_sync.config_file().parent / "used-titles.json",
                        help="JSON list of every title uploaded so far (shared across podcasts)")
    parser.add_argument("--dry-run", action="store_true", help="Select and report only; change nothing")
    args = parser.parse_args()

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

    budget: float = CAPACITY_SEC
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

    ledger = None
    if args.ledger:
        ledger = json.loads(args.ledger.read_text()) if args.ledger.exists() else {"schema_version": 1, "used_titles": []}
        history = list(ledger.get("used_titles", []))
    else:
        history = cached_titles(args.cache_dir) + load_history(args.history)
    used = [norm(t) for t in cloud_titles + history + args.exclude if t]

    response = requests.get(podcast["feed"], timeout=60)
    response.raise_for_status()
    pool = build_pool(feedparser.parse(response.content).entries, used, min_sec)
    pick = choose(pool, args.count, budget, random.SystemRandom())
    if pick is None:
        print(json.dumps({"status": "no_selection", "unused_pool": len(pool), "tonie_unchanged": True}, ensure_ascii=False))
        return EXIT_NO_SELECTION
    print("SELECTED", json.dumps([(e["title"], e["seconds"]) for e in pick], ensure_ascii=False), flush=True)
    if args.dry_run:
        print(json.dumps({"status": "dry_run", "titles": [e["title"] for e in pick], "unused_pool": len(pool)}, ensure_ascii=False))
        return 0

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    work = args.cache_dir / f"{label}-{slug}-{stamp}"
    prepared_dir = args.cache_dir / "prepared"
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
    total = sum(e["actual_seconds"] for e in pick) + (CAPACITY_SEC - budget if args.append_file else 0)
    if total >= CAPACITY_SEC:
        print(json.dumps({"status": "too_long", "total_sec": total, "tonie_unchanged": True}))
        return EXIT_NO_SELECTION

    stable = []
    for i, episode in enumerate(pick, 1):
        target = prepared_dir / f"{i:02}-{label}-{slug}.mp3"
        if target.exists():
            shutil.copy2(target, work / f"previous-{i}.mp3")
        shutil.copy2(episode["file"], target)
        stable.append(target)
    expected = [e["upload_title"] for e in pick]
    expected_seconds = [e["actual_seconds"] for e in pick]
    if args.append_file:
        stable.append(args.append_file.resolve())
        expected.append(append_title)
        expected_seconds.append(float(probe(args.append_file)["duration"]))
    assert all(p.is_file() for p in stable), "prepared file missing; Tonie left unchanged"

    cli = [sys.executable, str(SCRIPT_DIR / "tonie_sync.py")]
    assign = cli + ["assign", "--tonie", slug, "--episode-sorting", "manual", "--maximum-length", "90", "--wipe", "true"]
    for path in stable:
        assign += ["--audio-file", str(path)]
    subprocess.run(assign, check=True)
    subprocess.run(cli + ["sync", "--tonie", slug], check=True)

    state: list[tuple[str, float]] = []
    for attempt in range(30):
        client = _create_tonie_podcast_sync()
        target = next(t for t in client.get_tonies() if t.id == tonie_id)
        state = [(c.title, c.seconds) for c in target.chapters]
        print("CHECK", json.dumps(state, ensure_ascii=False), flush=True)
        titles = [s[0] for s in state]
        if titles == expected and all(abs(s[1] - e) < 10 for s, e in zip(state, expected_seconds)):
            break
        if attempt == 20 and titles == expected[:-1]:
            client._api.upload_file_to_tonie(target, stable[-1], expected[-1])  # recover a silently dropped last chapter
        time.sleep(10)
    else:
        print(json.dumps({"status": "verification_failed", "cloud": state}, ensure_ascii=False))
        return 1

    (work / "manifest.json").write_text(
        json.dumps({"podcast": podcast["name"], "tonie": slug, "episodes": [{k: v for k, v in e.items() if k != "file"} for e in pick],
                    "verified_cloud": state}, ensure_ascii=False, indent=2)
    )
    if ledger is not None:
        for episode in pick:
            if episode["title"] not in ledger["used_titles"]:
                ledger["used_titles"].append(episode["title"])
        args.ledger.write_text(json.dumps(ledger, ensure_ascii=False, indent=2))
    else:
        save_history(args.history, load_history(args.history) + [e["title"] for e in pick])
    print("VERIFIED", json.dumps({"status": "ok", "tonie": slug, "titles": [e["title"] for e in pick],
                                  "appended": append_title, "total_sec": round(sum(s[1] for s in state)),
                                  "unused_left": len(pool) - len(pick)}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
