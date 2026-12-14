import unittest
from unittest.mock import Mock, patch

from test_support import gui


class CacheTests(unittest.TestCase):
    def test_unreadable_cache_does_not_stop_widget(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.side_effect = PermissionError("Simulated access error")
        player = gui["Player"]()
        with patch.dict(gui, AUDIO_CACHE=cache), patch.object(gui["reader_hook"], "log"):
            player.prefetch({}, ())
        self.assertEqual(player.status(), ("idle", None))

    def test_clean_stale_disk_cache_without_active_jobs(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.return_value = iter(["mock-cache"])
        player = gui["Player"]()
        with patch.dict(gui, AUDIO_CACHE=cache), patch.object(player, "_start_engine") as start_playback:
            player.prefetch({}, ())
        start_playback.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
