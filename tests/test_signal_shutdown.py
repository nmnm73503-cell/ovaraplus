import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class SignalShutdownTest(unittest.TestCase):
    """The server runs as PID 1 in the container, where SIGTERM is ignored by
    default. Without a handler docker waits out the grace period and SIGKILLs
    the process, which shows up as exit 137 on every deploy."""

    def test_sigterm_exits_cleanly(self):
        port = _free_port()
        with tempfile.TemporaryDirectory() as data_dir:
            env = {
                **os.environ,
                "OVARA_PORT": str(port),
                "OVARA_HOST": "127.0.0.1",
                "OVARA_DATA_DIR": data_dir,
                "OVARA_DEMO_MODE": "1",
                "OVARA_ADMIN_PASSWORD": "Test123456",
            }
            process = subprocess.Popen(
                [sys.executable, "app.py"],
                cwd=ROOT,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                deadline = time.time() + 30
                while time.time() < deadline:
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=1):
                            break
                    except OSError:
                        time.sleep(0.2)
                else:
                    self.fail("server never started listening")

                process.send_signal(signal.SIGTERM)
                code = process.wait(timeout=20)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)

        self.assertEqual(code, 0, "SIGTERM should exit 0, not be SIGKILLed")


if __name__ == "__main__":
    unittest.main()
