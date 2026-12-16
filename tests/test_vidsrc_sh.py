import unittest

import app


class CarryPlaylistTokenTests(unittest.TestCase):
    def test_token_is_appended_to_relative_child(self):
        base = "https://pool.example/plp/abc?token=jwt123"
        child = "https://pool.example/plp/def"
        self.assertEqual(
            app.carry_playlist_token(base, child),
            "https://pool.example/plp/def?token=jwt123",
        )

    def test_token_uses_ampersand_when_query_present(self):
        base = "https://pool.example/plp/abc?token=jwt123"
        child = "https://pool.example/staticp/x/y.jpg?quality=hd"
        self.assertEqual(
            app.carry_playlist_token(base, child),
            "https://pool.example/staticp/x/y.jpg?quality=hd&token=jwt123",
        )

    def test_child_that_already_has_token_is_untouched(self):
        base = "https://pool.example/plp/abc?token=jwt123"
        child = "https://pool.example/plp/def?token=other"
        self.assertEqual(app.carry_playlist_token(base, child), child)

    def test_base_without_token_leaves_child_alone(self):
        child = "https://cdn.example/seg/1.ts"
        self.assertEqual(app.carry_playlist_token("https://cdn.example/a.m3u8", child), child)


class StripJpegPrependedBytesTests(unittest.TestCase):
    code = "755f4f3af2bc771abc478b022c64280b"

    def target(self, hex_length):
        return (
            "https://pool.example/staticp/" + self.code
            + "/f2a0a2e3ac935bed168e40c6c28105d7/_APict21vIr5cSduU1YljA-"
            + hex_length + ".jpg?token=jwt"
        )

    def test_photo_prefix_is_removed(self):
        photo = b"\xff\xd8\xff\xfe" + b"\x00" * 96
        payload = b"\x47\x40\x00\x30" + b"\x00" * 64
        hex_length = format(int(self.code[:7], 16) + len(photo), "x")
        body = photo + payload
        self.assertEqual(app.strip_jpeg_prepended_bytes(self.target(hex_length), body), payload)

    def test_body_without_sync_byte_is_untouched(self):
        body = b"\xff\xd8\xff\xfe" + b"\x00" * 32
        self.assertEqual(app.strip_jpeg_prepended_bytes(self.target("758148d"), body), body)

    def test_non_staticp_target_is_untouched(self):
        body = b"\x47" + b"\x00" * 32
        self.assertEqual(app.strip_jpeg_prepended_bytes("https://cdn.example/1.ts", body), body)

    def test_offset_past_body_is_untouched(self):
        body = b"\x47" + b"\x00" * 8
        self.assertEqual(app.strip_jpeg_prepended_bytes(self.target("ffffff"), body), body)


if __name__ == "__main__":
    unittest.main()
