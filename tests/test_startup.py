import unittest
import reader_hook as hook


class InitialClip(unittest.TestCase):
    def test_short_greeting_borrows_a_clause_from_a_long_sentence(self):
        greeting = ("Hi. The new reader can use two different languages on this computer, "
                    "and when the next part of your article is particularly long,")
        text = greeting + " the voice should stay smooth" * 10 + "."
        parts = hook.split_text(text)
        self.assertEqual(parts[0], greeting)
        self.assertEqual(" ".join(parts), text)

    def test_clips_grow_gradually_after_short_sentences(self):
        text = "Hej. " + "Ett kort stycke. " * 7 + "En lång mening utan punkt " * 120
        parts = hook.split_text(text)
        self.assertEqual(" ".join(parts), text.strip())
        self.assertTrue(parts[0].endswith("."))
        self.assertLessEqual(len(parts[1]), 181 + len(parts[0]))
        self.assertLessEqual(len(parts[2]), 182 + len(parts[0]) + len(parts[1]))
        self.assertGreater(max(map(len, parts)), 600)

    def test_split_retry_honors_smaller_limits(self):
        text = "One. Two. Three. " + "variable" * 20
        parts = hook.split_text(text, 45)
        self.assertTrue(all(0 < len(part) <= 45 for part in parts))
        self.assertEqual("".join(parts).replace(" ", ""), text.replace(" ", ""))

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
