"""Remote browser checks with loopback/Unix sockets and stub programs."""

import contextlib
import hashlib
import io
import json
import os
import runpy
import select
import signal
import socket
import subprocess as sp
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

CLI = Path(__file__).resolve().parent / "bin/bench-remote-browser"

STUB = r"""
import ctypes, json, os, pathlib, signal, socket, sys, time
name = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ['COMMAND_LOG'], 'a') as log:
    print(json.dumps([name, *args]), file=log)
if name == 'xauth':
    pathlib.Path(args[1]).write_text(sys.stdin.read())
    sys.exit(0)
if name == 'xprop':
    sys.exit(0)
if name == 'Xvnc':
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(args[args.index('-rfbunixpath') + 1])
    sock.listen()
if name == 'websockify':
    if sys.platform.startswith("linux"):
        parent_death_signal = ctypes.c_int()
        if ctypes.CDLL(None).prctl(2, ctypes.byref(parent_death_signal), 0, 0, 0):
            sys.exit(6)
        pathlib.Path(os.environ["HOME"], "parent-death-signal").write_text(str(parent_death_signal.value))
    # Chrome starts first but may run later: become ready only after its log entry, never if it fails.
    while os.environ.get('CHROME_FAIL') or '"google-chrome-stable"' not in pathlib.Path(os.environ['COMMAND_LOG']).read_text():
        time.sleep(0.01)
    address, port = args[-1].split(':')
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((address, int(port)))
    sock.listen()
if name == 'google-chrome-stable' and os.environ.get('CHROME_FAIL'):
    sys.exit(5)
if name == 'openbox' and os.environ.get('IGNORE_TERM'):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if name == 'websockify':
    while True:
        peer, _ = sock.accept()
        with peer:
            peer.settimeout(1)
            if peer.recv(4096):
                peer.sendall(b"HTTP/1.0 200 OK\r\nContent-Length: 0\r\n\r\n")
else:
    while True:
        time.sleep(1)
"""


class AssetTest(unittest.TestCase):
    def setUp(self):
        self.module = runpy.run_path(str(CLI))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def archive(self, name="noVNC-1.7.0/vnc.html", kind=tarfile.REGTYPE):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                entry.linkname = "../../outside"
                archive.addfile(entry)
            else:
                entry.size = 4
                archive.addfile(entry, io.BytesIO(b"test"))
        return stream.getvalue()

    def install(self, data, digest):
        install = self.module["install_novnc"]
        with (
            patch.dict(install.__globals__, {"NOVNC_SHA256": digest}),
            patch("urllib.request.urlopen", return_value=io.BytesIO(data)),
        ):
            return install(self.root)

    def test_pinned_release_and_hash(self):
        self.assertEqual(
            self.module["NOVNC_URL"],
            "https://github.com/novnc/noVNC/archive/refs/tags/v1.7.0.tar.gz",
        )
        self.assertEqual(
            self.module["NOVNC_SHA256"],
            "b1003a11b6e6e8d8f7f5e5586daae7f8ca651d8aee0aa155ff9ac841c48f52c6",
        )
        data = self.archive()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.install(data, "0" * 64)
        self.assertEqual(list(self.root.iterdir()), [])
        installed = self.install(data, hashlib.sha256(data).hexdigest())
        self.assertEqual(installed, self.root / "novnc-1.7.0")
        self.assertEqual((installed / "vnc.html").read_bytes(), b"test")
        self.assertEqual(self.module["install_novnc"](self.root), installed)

    def test_tar_rejects_traversal_absolute_and_links(self):
        for name, kind in (
            ("noVNC-1.7.0/../../outside", tarfile.REGTYPE),
            ("/outside", tarfile.REGTYPE),
            ("noVNC-1.7.0/vnc.html", tarfile.SYMTYPE),
            ("noVNC-1.7.0/vnc.html", tarfile.LNKTYPE),
        ):
            with self.subTest(name=name, kind=kind):
                data = self.archive(name, kind)
                with self.assertRaisesRegex(ValueError, "unsafe noVNC archive entry"):
                    self.install(data, hashlib.sha256(data).hexdigest())
                self.assertEqual(list(self.root.iterdir()), [])


class BrowserTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(
            self.enterContext(tempfile.TemporaryDirectory(prefix="brb-", dir="/tmp"))
        ).resolve()
        self.assets = self.root / "novnc"
        self.assets.mkdir()
        (self.assets / "vnc.html").touch()
        self.shims = self.root / "bin"
        self.shims.mkdir()
        stub = self.shims / "stub"
        stub.write_text(f"#!{sys.executable}\n" + STUB)
        stub.chmod(0o755)
        for name in (
            "Xvnc",
            "xauth",
            "xprop",
            "openbox",
            "google-chrome-stable",
            "websockify",
        ):
            (self.shims / name).symlink_to(stub)
        self.log = self.root / "commands"
        self.state = self.root / "state/bench-remote-browser"
        self.env = dict(
            os.environ,
            HOME=str(self.root),
            XDG_RUNTIME_DIR=str(self.root),
            XDG_STATE_HOME=str(self.root / "state"),
            XDG_DATA_HOME=str(self.root / "data"),
            BENCH_REMOTE_BROWSER_NOVNC_DIR=str(self.assets),
            COMMAND_LOG=str(self.log),
            PATH=f"{self.shims}:{os.environ['PATH']}",
        )

    def cli(self, *args):
        return sp.run(
            [sys.executable, CLI, *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def available_port(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def test_invalid_args_and_nonphysical_profile(self):
        (self.root / "linked").symlink_to(self.assets)
        for args, message in (
            (["--profile", ".."], "profile name"),
            (["--profile", "a/b"], "profile name"),
            (["--port", "1023"], "1024..65535"),
            (["--port", "65536"], "1024..65535"),
            (["--geometry", "640X480"], "WIDTHxHEIGHT"),
            (["--geometry", "0x480"], "WIDTHxHEIGHT"),
            (["--url=--no-sandbox"], "HTTP(S) URL"),
            (["--profile-dir", str(self.root / "linked")], "physical directory"),
        ):
            with self.subTest(args=args):
                result = self.cli("start", *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
        self.assertFalse(self.log.exists())

    def test_stopped_status_does_not_create_or_remove_state(self):
        before = sorted(self.root.rglob("*"))
        result = self.cli("status", "--profile", "fixture")
        self.assertEqual((result.returncode, result.stdout), (1, "stopped: fixture\n"))
        self.assertEqual(sorted(self.root.rglob("*")), before, "status created state")

        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)
        stale = self.state / "fixture.json"
        stale.write_text("{}")
        lockfile = self.state / "fixture.lock"
        lockfile.unlink(missing_ok=True)
        self.assertEqual(self.cli("status", "--profile", "fixture").returncode, 1)
        self.assertFalse(lockfile.exists(), "status created a profile lock")
        lockfile.touch()
        self.assertEqual(self.cli("status", "--profile", "fixture").returncode, 1)
        self.assertEqual(stale.read_text(), "{}", "status removed stale state")

    def test_background_readiness_status_and_stop(self):
        port = self.available_port()
        self.env["IGNORE_TERM"] = "1"
        args = ("--profile", "fixture")
        self.addCleanup(self.cli, "stop", *args)
        self.assertEqual(self.cli("status", *args).returncode, 1)
        self.success(self.cli("start", *args, "--port", str(port), "--background"))
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
        out = self.success(self.cli("status", *args))
        self.assertIn("running", out)
        self.assertIn(f"127.0.0.1:{port}/vnc.html?autoconnect=1&resize=scale", out)
        state = self.state / "fixture.json"
        data = json.loads(state.read_text())
        if sys.platform.startswith("linux"):
            self.assertEqual((self.root / "parent-death-signal").read_text(), str(signal.SIGTERM))
            self.assertEqual(os.getpgid(data["pids"]["websockify"]), data["pids"]["websockify"])
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        profile = Path(data["profile"])
        runtime = Path(data["runtime_dir"])
        self.assertEqual(profile, self.state / "profiles/fixture")
        self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
        self.assertEqual(runtime.stat().st_mode & 0o777, 0o700)
        self.assertEqual((runtime / "Xauthority").stat().st_mode & 0o777, 0o600)
        self.assertRegex(
            (runtime / "Xauthority").read_text(), r" MIT-MAGIC-COOKIE-1 [0-9a-f]{32}"
        )
        commands = {
            name: argv
            for name, *argv in map(json.loads, self.log.read_text().splitlines())
        }
        xvnc = commands["Xvnc"]
        for flag, value in (
            ("-nolisten", "tcp"),
            ("-rfbport", "-1"),
            ("-rfbunixmode", "0600"),
            ("-SecurityTypes", "None"),
            ("-AcceptCutText=1", None),
            ("-SendCutText=0", None),
        ):
            self.assertIn(flag, xvnc)
            if value is not None:
                self.assertEqual(xvnc[xvnc.index(flag) + 1], value)
        self.assertEqual(xvnc[0], data["display"])
        self.assertEqual(commands["google-chrome-stable"][-1], "about:blank")
        proxy = commands["websockify"]
        self.assertEqual(proxy[-1], f"127.0.0.1:{port}")
        self.assertIn("--file-only", proxy)
        self.assertEqual(
            proxy[proxy.index("--unix-target") + 1],
            xvnc[xvnc.index("-rfbunixpath") + 1],
        )
        self.assertEqual(
            proxy[proxy.index("--auth-source") + 1], f"http://127.0.0.1:{port}"
        )
        self.assertIn(
            "already running", self.cli("start", *args, "--background").stderr
        )
        self.success(self.cli("stop", *args))
        self.assertEqual(self.cli("status", *args).returncode, 1)
        self.assertFalse(runtime.exists())
        self.assertFalse(state.exists())
        self.assertTrue(profile.is_dir())
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1)
        for pid in data["pids"].values():
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_sighup_cleans_up_foreground_custom_profile(self):
        port = self.available_port()
        profile = self.root / "custom"
        with sp.Popen(
            [
                sys.executable,
                CLI,
                "start",
                "--profile-dir",
                profile,
                "--port",
                str(port),
                "--geometry",
                "800x600",
                "--url",
                "https://example.test/",
            ],
            env=self.env,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            text=True,
        ) as proc:
            pids = []
            state = self.state / "default.json"
            try:
                self.assertTrue(
                    select.select([proc.stdout], [], [], 12)[0], "foreground readiness"
                )
                self.assertIn("running", proc.stdout.readline())
                self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
                pids = list(json.loads(state.read_text())["pids"].values())
                proc.send_signal(signal.SIGHUP)
                self.assertEqual(proc.wait(timeout=10), 0, "SIGHUP did not shut down cleanly")
                self.assertFalse(state.exists())
                self.assertEqual(list(self.root.glob("bench-brb-*")), [])
                for pid in pids:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=10)
                if proc.returncode:
                    for pid in pids:
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(pid, signal.SIGKILL)
        self.assertEqual(self.cli("status").returncode, 1)

    def test_failed_background_start_leaves_no_runtime(self):
        self.env["CHROME_FAIL"] = "1"
        result = self.cli("start", "--port", str(self.available_port()), "--background")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("google-chrome-stable exited", result.stderr)
        self.assertEqual(self.cli("status").returncode, 1)
        self.assertEqual(list(self.root.glob("bench-brb-*")), [])


if __name__ == "__main__":
    unittest.main()
