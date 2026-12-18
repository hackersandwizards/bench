"""Exercise Linux-to-Linux migration with two fixture homes and no network."""

import json
import os
import shlex
import shutil
import sqlite3
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path

import _cookies as C

BIN = Path(__file__).resolve().parent
LINUX_PYTHON = "import sys; sys.platform = 'linux'; "


class MigrationTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.alice, self.bob, self.shims = (root / p for p in ("alice", "bob", "bin"))
        for p in (self.alice, self.bob, self.shims):
            p.mkdir()
        self.ssh_log = root / "ssh.log"
        self.env = dict(
            os.environ, HOME=str(self.alice), PATH=f"{self.shims}:{os.environ['PATH']}"
        )
        # Execute remote Python with a Linux platform and separate HOME. rsync's
        # protocol stays on stdout; the same binary runs on each fixture end.
        self.script(
            "ssh",
            f"""
            [ "$1" != -T ] || shift
            [ "$1" = fixture-host ] || exit 9
            shift
            echo called >> {shlex.quote(str(self.ssh_log))}
            export HOME={shlex.quote(str(self.bob))}
            case "$1" in
                'python3 -I -c '*) eval "set -- $1"; shift 3
                    exec {shlex.quote(sys.executable)} -I -c "{LINUX_PYTHON}exec(sys.argv.pop(1))" "$@" ;;
                *) exec "$@" ;;
            esac
        """,
        )

    def script(self, name, body):
        path = self.shims / name
        path.write_text("#!/bin/bash\n" + body)
        path.chmod(0o755)

    def migrate(self, *args, target=True):
        code = (
            LINUX_PYTHON
            + "import runpy; sys.path.insert(0, sys.argv[1]); sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        cmd = [
            sys.executable,
            "-B",
            "-c",
            code,
            str(BIN),
            str(BIN / "bench-migrate"),
            *args,
        ]
        if target:
            cmd += ["--target", "fixture-host"]
        return sp.run(cmd, env=self.env, text=True, capture_output=True, check=False)

    def success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_gws_streams_privately_with_backup(self):
        self.script(
            "gws",
            """[ "$*" = "auth export --unmasked" ] || exit 10
printf '%s\\n' '{"fixture":"new dummy"}'
echo 'dummy diagnostic' >&2
""",
        )
        credentials = self.bob / ".config/gws/credentials.json"
        credentials.parent.mkdir(parents=True)
        credentials.write_text('{"fixture":"old dummy"}\n')
        credentials.chmod(0o644)
        result = self.migrate("gws")
        self.assertEqual(self.success(result) + result.stderr, "")
        backup = credentials.with_suffix(".json.bak")
        self.assertEqual(json.loads(credentials.read_text()), {"fixture": "new dummy"})
        self.assertEqual(json.loads(backup.read_text()), {"fixture": "old dummy"})
        self.assertEqual(
            [p.stat().st_mode & 0o777 for p in (credentials, backup)], [0o600, 0o600]
        )
        self.assertCountEqual(credentials.parent.iterdir(), [credentials, backup])

    def test_gws_failed_export_cannot_replace_target(self):
        self.script("gws", 'echo \'{"fixture":"partial output"}\'; exit 3\n')
        credentials = self.bob / ".config/gws/credentials.json"
        credentials.parent.mkdir(parents=True)
        credentials.write_text("original")
        result = self.migrate("gws")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.ssh_log.is_file(), "fixture export must reach SSH")
        self.assertEqual(credentials.read_text(), "original")
        self.assertNotIn("partial output", result.stdout + result.stderr)
        self.assertEqual(list(credentials.parent.iterdir()), [credentials])

    def test_gws_rejects_local(self):
        result = self.migrate("gws", "--target", "local", target=False)
        self.assertIn("gws requires an SSH target", result.stderr)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.ssh_log.exists())

    def cookie_db(self, path, rows):
        path.parent.mkdir(parents=True)
        with sqlite3.connect(path) as db:
            C._init_empty_cookies_db(db)
            rks = C.derive_chromium_rks(C.LINUX_MOCK_PASSWORD, C.LINUX_ITERATIONS)
            for i, (domain, name, value) in enumerate(rows):
                row = dict(
                    C.COLUMN_DEFAULTS,
                    creation_utc=i + 1,
                    host_key=domain,
                    name=name,
                    encrypted_value=C.encrypt_chromium_v24(domain, value, rks),
                    path="/",
                )
                db.execute(
                    f"INSERT INTO cookies ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                    tuple(row.values()),
                )

    def test_cookies_dry_run_and_chrome_priority(self):
        src = C.default_t3_profile(self.alice) / "Default/Cookies"
        chrome = self.alice / ".config/google-chrome/Default/Cookies"
        dst = C.default_t3_profile(self.bob) / "Default/Cookies"
        self.cookie_db(
            src,
            [
                (".sub.example.test", "shared", "dummy-t3"),
                (".unrelated.test", "other", "dummy-exclude"),
            ],
        )
        self.cookie_db(
            chrome,
            [
                (".sub.example.test", "shared", "dummy-chrome"),
                (".example.test", "chrome", "dummy-extra"),
            ],
        )
        original = [p.read_bytes() for p in (src, chrome)]
        args = ("cookies", "--only-target", "remote-t3", "--domains", "example.test")
        out = self.success(self.migrate(*args, "--dry-run", "--restart-browser"))
        self.assertIn("target remote-t3 (dry-run", out)
        self.assertIn("inserted=2", out)
        self.assertFalse(dst.exists())
        out = self.success(self.migrate(*args))
        self.assertNotIn("dummy-", out)
        self.assertEqual([p.read_bytes() for p in (src, chrome)], original)
        cookies, _ = C.read_chromium_cookies(
            dst, C.LINUX_MOCK_PASSWORD, C.LINUX_ITERATIONS, "verify"
        )
        self.assertEqual(
            {row["name"]: row["value"] for row in cookies},
            {"shared": "dummy-chrome", "chrome": "dummy-extra"},
        )

    def test_cookies_require_explicit_remote_target_and_domains(self):
        for args, target, reason in (
            ([], False, "remote profiles need explicit"),
            (["--domains", "example.test"], True, "remote profiles need explicit"),
            (
                ["--only-target", "remote-t3", "--domains", "example.test"],
                False,
                "remote profiles need explicit",
            ),
            (["--only-target", "remote-t3"], True, "remote profiles need explicit"),
            (
                ["--only-target", "remote-t3", "--domains", ""],
                True,
                "allowlist of full DNS domains",
            ),
            (
                ["--only-target", "mac-t3", "--domains", "example.test"],
                True,
                "mac-t3 is only available on macOS",
            ),
        ):
            with self.subTest(args=args, target=target):
                result = self.migrate("cookies", *args, target=target)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr)
        self.assertFalse(self.ssh_log.exists())

    def test_claude_maps_home_paths(self):
        src = self.alice / ".claude/.claude.json"
        dst = self.bob / ".claude/.claude.json"
        src.parent.mkdir()
        dst.parent.mkdir()
        project = self.bob / "dev/work"
        project.mkdir(parents=True)
        src.write_text(
            json.dumps(
                {
                    "theme": "light",
                    "projects": {
                        str(self.alice / "dev/work"): {
                            "disabledMcpServers": ["fixture"],
                            "lastCost": 3,
                        }
                    },
                }
            )
        )
        dst.write_text(json.dumps({"userID": "target only"}))
        self.success(self.migrate("claude"))
        self.assertEqual(
            json.loads(dst.read_text()),
            {
                "theme": "light",
                "userID": "target only",
                "projects": {str(project): {"disabledMcpServers": ["fixture"]}},
            },
        )

    def test_default_copy_excludes_ignored_bench_host_config(self):
        src, dst = (home / "dev/bench" for home in (self.alice, self.bob))
        src.mkdir(parents=True)
        dst.mkdir(parents=True)
        sp.run(["git", "init", "-q", src], env=self.env, check=True)
        names = (".bench-linux", ".bench-migrate", ".bench-profile")
        (src / ".gitignore").write_text("".join(f"/{name}\n" for name in names))
        for name in names:
            (src / name).write_text("source host\n")
        (dst / ".bench-linux").write_text("target host\n")

        self.success(self.migrate("copy", "--folder", "~/dev", "~/dev", "default", "rw"))
        self.assertTrue((dst / ".gitignore").is_file(), "the checkout was not copied")
        self.assertEqual((dst / ".bench-linux").read_text(), "target host\n")
        self.assertEqual([name for name in names[1:] if (dst / name).exists()], [])

    def test_folder_worktree_without_iconv(self):
        root = self.alice / "tree"
        repo = root / "repo"
        linked = root / "linked"
        repo.mkdir(parents=True)

        def git(cwd, *args):
            return sp.check_output(
                ["git", "-C", cwd, *args], env=self.env, text=True
            ).strip()

        git(repo, "init", "-q")
        (repo / ".gitignore").write_text(
            "/__pycache__/\n/.pytest_cache/\n/keep/__pycache__/\n"
        )
        (repo / "keep/__pycache__").mkdir(parents=True)
        (repo / "keep/__pycache__/tracked").touch()
        git(repo, "add", ".gitignore")
        git(repo, "add", "-f", "keep/__pycache__/tracked")
        git(
            repo,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "initial",
        )
        git(repo, "worktree", "add", "-qb", "linked", str(linked))
        for sub in (
            "repo/__pycache__",
            "repo/.pytest_cache",
            "repo/visible/.pytest_cache",
            "__pycache__",
        ):
            (root / sub).mkdir(parents=True)
            (root / sub / "fixture").touch()
        rsync = shlex.quote(shutil.which("rsync"))
        self.script(
            "rsync",
            f"""
            for arg; do case "$arg" in --iconv*|--version) exit 11;; esac; done
            exec {rsync} "$@"
        """,
        )
        flags = ("--folder", "~/tree", "~/target", "default", "rw")
        target = self.bob / "target"
        self.assertIn("checkout", self.success(self.migrate("plan", *flags)))
        self.assertFalse((target / "repo/.git").exists())
        self.success(self.migrate("copy", *flags))
        self.success(self.migrate("verify", *flags))
        self.success(self.migrate("repair", *flags))
        self.assertEqual(
            git(target / "linked", "rev-parse", "--absolute-git-dir"),
            str(target / "repo/.git/worktrees/linked"),
        )
        self.assertEqual(
            git(linked, "rev-parse", "--absolute-git-dir"),
            str(repo / ".git/worktrees/linked"),
        )
        self.assertTrue((target / "repo/keep/__pycache__/tracked").is_file())
        self.assertTrue((target / "repo/visible/.pytest_cache/fixture").is_file())
        self.assertTrue((target / "__pycache__/fixture").is_file())
        for cache in ("__pycache__", ".pytest_cache"):
            self.assertFalse((target / "repo" / cache).exists(), cache)


if __name__ == "__main__":
    unittest.main()
