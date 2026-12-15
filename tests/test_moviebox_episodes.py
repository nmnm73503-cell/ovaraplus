import unittest
from unittest import mock

import providors


class MovieboxEpisodeTests(unittest.TestCase):
    def resolve(self, payload, strict_episode=True):
        with mock.patch.object(providors, "_api_bases", return_value=["https://wrapper.example"]), \
                mock.patch.object(providors, "_get", return_value=payload):
            return providors.resolve(
                "subject", 1, 2, detail="show", strict_episode=strict_episode,
            )

    def test_selected_episode_is_accepted(self):
        servers, _ = self.resolve({
            "se": 1, "ep": 2, "fell_back_to_movie": False,
            "sources": [{"url": "https://video.example/episode.mp4"}],
        })
        self.assertEqual(len(servers), 1)

    def test_other_episode_and_fallback_are_rejected(self):
        for payload in (
            {"se": 1, "ep": 1},
            {"se": 0, "ep": 0, "fell_back_to_movie": True},
            {"se": 1, "ep": 2, "fell_back_to_movie": True},
            {"se": "invalid", "ep": 2},
            {},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.resolve(payload)

    def test_movie_can_use_wrapper_movie_fallback(self):
        servers, _ = self.resolve({
            "se": 0, "ep": 0, "fell_back_to_movie": True,
            "sources": [{"url": "https://video.example/movie.mp4"}],
        }, strict_episode=False)
        self.assertEqual(len(servers), 1)


if __name__ == "__main__":
    unittest.main()
