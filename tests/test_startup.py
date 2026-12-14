import unittest
import reader_hook as hook


class InitialClip(unittest.TestCase):
    def test_swedish_speech_rules_are_independent_of_ui_language(self):
        self.assertEqual(hook.speech_text("t.ex. 3 × 5"), "till exempel 3 gånger 5.")
        self.assertEqual(hook.speech_text("s. 2–5"), "sidan 2 till 5.")

    def test_long_first_sentence(self):
        text = "Testing a long sentence that continues without a period " * 60
        parts = hook.split_text(text)
        self.assertLessEqual(len(parts[0]), 180)
        self.assertEqual(" ".join(parts), text.strip())
        self.assertLessEqual(len(parts[1]), 420)
        self.assertGreater(max(map(len, parts[2:])), 600)
