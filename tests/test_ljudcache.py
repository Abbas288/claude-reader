import unittest
from unittest.mock import Mock, patch

from provstod import gui


class Cacheprov(unittest.TestCase):
    def test_olasbar_cache_stoppar_inte_widgeten(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.side_effect = PermissionError("Påhittat åtkomstfel")
        spelare = gui["Spelare"]()
        with patch.dict(gui, LJUDCACHE=cache), patch.object(gui["las_upp"], "logga"):
            spelare.forbered({}, ())
        self.assertEqual(spelare.status(), ("tyst", None))

    def test_kvarvarande_diskcache_stadas_aven_utan_aktiva_jobb(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.return_value = iter(["påhittad-cachemapp"])
        spelare = gui["Spelare"]()
        with patch.dict(gui, LJUDCACHE=cache), patch.object(spelare, "_starta_motor") as starta:
            spelare.forbered({}, ())
        starta.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
