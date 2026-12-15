import http.client
import json
import threading
import unittest
from contextlib import closing

import app


class CatalogPaginationValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.OvaraHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(timeout=5)
        cls.server.server_close()

    def test_invalid_pagination_returns_json_error(self):
        paths = (
            "/api/catalog?offset=abc",
            "/api/catalog?offset=-1",
            "/api/catalog?limit=0",
            "/api/recommendations/movies?page=abc",
            "/api/recommendations/series?page=0",
            "/api/recommendations/movies?limit=-1",
        )
        for path in paths:
            with self.subTest(path=path), closing(
                http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            ) as client:
                client.request("GET", path)
                response = client.getresponse()
                self.assertEqual(response.status, 400)
                self.assertTrue(json.loads(response.read())["error"])


if __name__ == "__main__":
    unittest.main()
