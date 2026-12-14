import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import refresh_random as rr  # noqa: E402
import tonie_sync  # noqa: E402


def entry(title, seconds, url=None):
    return {"title": title, "itunes_duration": str(seconds), "enclosures": [{"href": url or f"https://x/{title}.mp3"}]}


class BuildPoolTest(unittest.TestCase):
    def test_excludes_used_prefix_short_later_parts_and_duplicates(self):
        entries = [
            entry("Koala - Bär oder Beuteltier?", 1650),
            entry("Schwimmbad – Lachanfall beim Rutsch-Rekord", 1968),
            entry("Gruß von Nico", 300),
            entry("Die Geschichte Teil 2", 1800),
            entry("Schwimmbad – Lachanfall beim Rutsch-Rekord", 1968, url="https://x/dup.mp3"),
            entry("Edelsteine", 2500),
        ]
        used = [rr.norm("Koala - Bär oder Beutel…")]
        pool = rr.build_pool(entries, used, min_sec=600)
        self.assertEqual([e["title"] for e in pool], ["Schwimmbad – Lachanfall beim Rutsch-Rekord", "Edelsteine"])

    def test_pipe_suffix_is_ignored_for_matching(self):
        used = [rr.norm("Pumuckl und Puwackl | Hörspiel ab 5 Jahren")]
        self.assertTrue(rr.is_used("Pumuckl und Puwackl", used))


class ChooseTest(unittest.TestCase):
    def test_respects_budget_and_count(self):
        pool = [{"title": str(i), "url": str(i), "seconds": s} for i, s in enumerate([3000, 3000, 1000])]
        pick = rr.choose(pool, 2, 5370, random.Random(1))
        self.assertIsNotNone(pick)
        self.assertLess(sum(e["seconds"] for e in pick), 5370)

    def test_returns_none_when_nothing_fits(self):
        pool = [{"title": str(i), "url": str(i), "seconds": 3000} for i in range(3)]
        self.assertIsNone(rr.choose(pool, 2, 5370, random.Random(1)))
        self.assertIsNone(rr.choose(pool[:1], 2, 5370, random.Random(1)))


class ListeningHistoryTest(unittest.TestCase):
    def test_missing_file_is_empty_and_invalid_file_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(rr.load_listening(Path(tmp) / "missing.json", allow_missing=True)["lists"], {})
            bad = Path(tmp) / "bad.json"
            bad.write_text("[]")
            with self.assertRaises(SystemExit):
                rr.load_listening(bad)

    def test_lists_are_per_child_and_series(self):
        data = rr.load_listening(Path("/nonexistent/listening.json"), allow_missing=True)
        rr.record_heard(data, "benjamin", "anna", ["Emus", "Maulwürfe"])
        rr.record_heard(data, "benjamin", "checker-tobi", ["Brot"])
        self.assertEqual(rr.heard_titles(data, "benjamin", "anna"), ["Emus", "Maulwürfe"])
        self.assertEqual(rr.heard_titles(data, "karoline", "anna"), [])  # siblings never block each other
        self.assertEqual(sorted(data["lists"]), ["benjamin+anna", "benjamin+checker-tobi"])

    def test_record_dedupes_shortened_titles(self):
        data = rr.load_listening(Path("/nonexistent/listening.json"), allow_missing=True)
        rr.record_heard(data, "karoline", "pumuckl", ["Pumuckl und Puwackl | Hörspiel ab 5 Jahren", ""])
        rr.record_heard(data, "karoline", "pumuckl", ["Pumuckl und Puwackl"])
        self.assertEqual(len(rr.heard_titles(data, "karoline", "pumuckl")), 1)

    def test_reset_archives_cycle_and_round_trips(self):
        import tempfile

        data = rr.load_listening(Path("/nonexistent/listening.json"), allow_missing=True)
        rr.record_heard(data, "karoline", "pumuckl", ["A", "B"])
        rr.reset_cycle(data, "karoline", "pumuckl")
        entry = data["lists"]["karoline+pumuckl"]
        self.assertEqual(entry["heard"], [])
        self.assertEqual([h["title"] for h in entry["past_cycles"][0]["heard"]], ["A", "B"])
        rr.reset_cycle(data, "karoline", "pumuckl")  # an empty cycle is not archived again
        self.assertEqual(len(entry["past_cycles"]), 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "listening.json"
            rr.write_json_atomic(path, data)
            self.assertEqual(rr.load_listening(path), data)


class SafetyHelpersTest(unittest.TestCase):
    def test_matches_requires_settled_positive_durations(self):
        self.assertTrue(rr.matches([("A", 100.0), ("B", 50.0)], ["A", "B"], [101, 49]))
        self.assertFalse(rr.matches([("A", 0.0)], ["A"], [5]))
        self.assertFalse(rr.matches([("A", 100.0)], ["A", "B"], [100, 50]))
        self.assertFalse(rr.matches([("B", 100.0), ("A", 50.0)], ["A", "B"], [100, 50]))


class ReviewFixesTest(unittest.TestCase):
    def test_catalog_feed_url_resolves_to_its_slug(self):
        feed = tonie_sync.PODCASTS["pumuckl"]["feed"]
        for value in [feed, feed.upper().replace("HTTPS", "https"), " " + feed + "/ "]:
            self.assertEqual(tonie_sync.resolve_podcast(value)["slug"], "pumuckl")
        self.assertIsNone(tonie_sync.resolve_podcast("https://example.com/other.xml")["slug"])

    def test_missing_history_file_fails_closed_unless_initialised(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "listening.json"
            with self.assertRaises(SystemExit):
                rr.load_listening(missing, allow_missing=False)
            self.assertEqual(rr.load_listening(missing, allow_missing=True)["lists"], {})

    def test_parser_rejects_abbreviated_old_flag(self):
        with self.assertRaises(SystemExit):
            rr.build_parser().parse_args(["--tonie", "x", "--podcast", "y", "--history", "/tmp/h.json"])

    def test_commit_applies_reset_and_record_together_under_lock(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "listening.json"
            data = rr.load_listening(path, allow_missing=True)
            rr.record_heard(data, "karoline", "pumuckl", ["A", "B"])
            rr.write_json_atomic(path, data)
            rr.commit_history(path, "karoline", "pumuckl", ["C"], reset=True)
            entry = rr.load_listening(path)["lists"]["karoline+pumuckl"]
            self.assertEqual([h["title"] for h in entry["heard"]], ["C"])
            self.assertEqual([h["title"] for h in entry["past_cycles"][0]["heard"]], ["A", "B"])
            rr.commit_history(path, "benjamin", "anna", ["X"], reset=False)  # other key untouched
            self.assertEqual(len(rr.load_listening(path)["lists"]), 2)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["listening.json", "listening.json.lock"])

    def test_failed_commit_leaves_a_pending_sidecar(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "listening.json"
            path.write_text("not json")
            sidecar = rr.record_or_park(path, "karoline", "pumuckl", ["C"], reset=False, run_name="run1")
            self.assertIsNotNone(sidecar)
            parked = __import__("json").loads(sidecar.read_text())
            self.assertEqual((parked["key"], parked["titles"]), ("karoline+pumuckl", ["C"]))


class CatalogTest(unittest.TestCase):
    def test_household_aliases_resolve(self):
        for alias, slug in [("alle gegen nico", "alle-gegen-nico"), ("Nico", "alle-gegen-nico"),
                            ("tigerentenclub", "tigerenten-club"), ("anna", "anna-und-die-wilden-tiere"),
                            ("lachlabor", "lachlabor"), ("pumuckl", "pumuckl")]:
            self.assertEqual(tonie_sync.resolve_podcast(alias)["slug"], slug)


if __name__ == "__main__":
    unittest.main()
