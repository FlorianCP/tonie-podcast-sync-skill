import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import prune_cache as pc  # noqa: E402


def run(cache, name, tonie=None, previous=False):
    d = cache / name
    d.mkdir(parents=True)
    (d / "1.mp3").write_bytes(b"x" * 10)
    if tonie:
        (d / "manifest.json").write_text(json.dumps({"tonie": tonie}))
    if previous:
        p = cache / f"{name}-previous"
        p.mkdir()
        (p / "previous-1.mp3").write_bytes(b"y" * 10)
    return d


class PruneCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_keeps_newest_runs_per_tonie_with_previous_and_prepared(self):
        for day in range(1, 6):
            run(self.cache, f"pumuckl-benjamin-2026120{day}-100000", "benjamin", previous=True)
        run(self.cache, "lachlabor-karoline-20261101-100000", "karoline", previous=True)
        (self.cache / "prepared").mkdir()
        (self.cache / "prepared" / "01-x.mp3").write_bytes(b"p")
        count, size = pc.prune(self.cache, keep_runs=3)
        self.assertEqual((count, size), (4, 40))  # runs of day 1 and 2 plus their -previous
        for day in (1, 2):
            self.assertFalse(list((self.cache / f"pumuckl-benjamin-2026120{day}-100000").glob("*.mp3")))
            self.assertTrue((self.cache / f"pumuckl-benjamin-2026120{day}-100000" / "manifest.json").exists())
        for day in (3, 4, 5):
            self.assertTrue((self.cache / f"pumuckl-benjamin-2026120{day}-100000-previous" / "previous-1.mp3").exists())
        self.assertTrue((self.cache / "lachlabor-karoline-20261101-100000" / "1.mp3").exists())
        self.assertTrue((self.cache / "prepared" / "01-x.mp3").exists())

    def test_irregular_and_orphaned_dirs_lose_audio_but_keep_metadata(self):
        legacy = self.cache / "pumuckl-full-20261013-172708"
        legacy.mkdir()
        (legacy / "a.mp3").write_bytes(b"1")
        (legacy / "benjamin-verified.json").write_text("{}")
        orphan = self.cache / "x-benjamin-20261128-201134-previous"
        orphan.mkdir()
        (orphan / "previous-1.mp3").write_bytes(b"1")
        self.assertEqual(pc.prune(self.cache)[0], 2)
        self.assertTrue((legacy / "benjamin-verified.json").exists())

    def test_pending_only_when_old(self):
        old = self.cache / ".pending" / "a-benjamin-20261101-100000"
        new = self.cache / ".pending" / "a-benjamin-20261214-100000"
        for d in (old, new):
            d.mkdir(parents=True)
            (d / "1.mp3").write_bytes(b"1")
        past = time.time() - 30 * 86400
        os.utime(old, (past, past))
        self.assertEqual(pc.prune(self.cache, pending_days=14)[0], 1)
        self.assertTrue((new / "1.mp3").exists())

    def test_dry_run_deletes_nothing(self):
        run(self.cache, "a-benjamin-20261101-100000")
        self.assertEqual(pc.prune(self.cache, dry_run=True)[0], 1)
        self.assertTrue((self.cache / "a-benjamin-20261101-100000" / "1.mp3").exists())


if __name__ == "__main__":
    unittest.main()
