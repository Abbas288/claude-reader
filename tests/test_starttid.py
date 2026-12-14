import unittest
import las_upp as hook


class Startklipp(unittest.TestCase):
    def test_lang_forsta_mening(self):
        text = "Vi testar en lång mening som fortsätter utan punkt " * 60
        delar = hook.dela_upp(text)
        self.assertLessEqual(len(delar[0]), 180)
        self.assertEqual(" ".join(delar), text.strip())
        self.assertLessEqual(len(delar[1]), 420)
        self.assertGreater(max(map(len, delar[2:])), 600)
