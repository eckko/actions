import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import subject_input as si  # noqa: E402


class Resolve(unittest.TestCase):
    def test_typed_wins_over_list(self):
        self.assertEqual(si.resolve(" Habit ", "skill"), "habit")

    def test_list_is_the_fallback(self):
        self.assertEqual(si.resolve("", "skill"), "skill")
        self.assertEqual(si.resolve("   ", "skill"), "skill")

    def test_choose_alone_is_rejected(self):
        for typed, chosen in (("", "choose"), ("", ""), ("  ", "Choose")):
            with self.assertRaises(ValueError):
                si.resolve(typed, chosen)

    def test_typed_choose_is_rejected(self):
        with self.assertRaises(ValueError):
            si.resolve("choose", "skill")

    def test_typed_owner_prefix_is_dropped(self):
        self.assertEqual(si.resolve("eckko/habit", "choose", owner="eckko"), "habit")

    def test_bad_names(self):
        for bad in ("a b", "x/y", "-x", "a;b"):
            with self.assertRaises(ValueError):
                si.resolve(bad, "choose")

    def test_no_change(self):
        self.assertEqual(si.resolve("", "no change", allow_keep=True), "KEEP")
        self.assertEqual(si.resolve("no change", "skill", allow_keep=True), "KEEP")
        with self.assertRaises(ValueError):
            si.resolve("", "no change")


class Verify(unittest.TestCase):
    def test_ok(self):
        si.verify("habit", {"name": "habit", "topics": ["subject", "x"]})

    def test_missing_repo(self):
        with self.assertRaises(ValueError) as e:
            si.verify("nope", {}, ["habit", "skill"])
        self.assertIn("habit, skill", str(e.exception))

    def test_no_topic(self):
        with self.assertRaises(ValueError) as e:
            si.verify("habit", {"name": "habit", "topics": ["book"]}, [])
        self.assertIn("topic 'subject'", str(e.exception))

    def test_name_must_match(self):
        with self.assertRaises(ValueError):
            si.verify("habit", {"name": "other", "topics": ["subject"]})


if __name__ == "__main__":
    unittest.main()
