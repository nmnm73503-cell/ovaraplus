import json
import tempfile
import unittest
from pathlib import Path

from scripts.inventory_playlist_tags import inventory, write_inventory


class PlaylistInventoryTests(unittest.TestCase):
    def test_inventory_preserves_entries_and_only_tags_provided_groups(self):
        playlist = '''#EXTM3U
#EXTINF:-1 tvg-id="one" group-title="News",Channel One
https://example.test/one.m3u8
#EXTINF:-1,Channel Two
https://example.test/two.m3u8
#EXTINF:-1 group-title="Sports",No URL
#EXTINF:-1 group-title="Music",Channel Three
http://example.test/three
'''
        records = list(inventory(playlist))
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["tags"], [
            {"category": "playlist_group", "value": "News", "source": "playlist"},
        ])
        self.assertEqual(records[1]["tags"], [])
        self.assertNotIn("example.test", json.dumps(records))

    def test_empty_or_invalid_input_does_not_replace_existing_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "inventory.jsonl"
            output.write_text("existing")
            for text in ("invalid", "#EXTM3U\n"):
                with self.assertRaises(ValueError):
                    write_inventory(text, output)
                self.assertEqual(output.read_text(), "existing")


if __name__ == "__main__":
    unittest.main()
