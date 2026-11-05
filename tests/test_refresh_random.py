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


class HistoryTest(unittest.TestCase):
    def test_save_dedupes_and_round_trips(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "used-titles.json"
            self.assertEqual(rr.load_history(path), [])
            rr.save_history(path, ["A", "B", "A", ""])
            self.assertEqual(rr.load_history(path), ["A", "B"])


class CatalogTest(unittest.TestCase):
    def test_household_aliases_resolve(self):
        for alias, slug in [("alle gegen nico", "alle-gegen-nico"), ("Nico", "alle-gegen-nico"),
                            ("tigerentenclub", "tigerenten-club"), ("anna", "anna-und-die-wilden-tiere"),
                            ("lachlabor", "lachlabor"), ("pumuckl", "pumuckl")]:
            self.assertEqual(tonie_sync.resolve_podcast(alias)["slug"], slug)


if __name__ == "__main__":
    unittest.main()
