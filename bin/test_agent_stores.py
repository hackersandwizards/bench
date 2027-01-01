"""Exercise the agent-store cleanup through bench-clean."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parent


class AgentStoresTest(unittest.TestCase):
    def test_prunes_only_gone_project_paths_and_old_probes(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            live = home / "repo-with-dash" / ".worktree_1"
            live.mkdir(parents=True)
            gone = home / "removed"
            tmp = home / "tmp" / f"claude-{os.getuid()}"
            roots = [home / ".claude/projects", home / ".claude-defense/projects", home / ".cache/claude-cli-nodejs", tmp]
            encode = lambda path: re.sub(r"[^a-zA-Z0-9]", "-", str(path))
            for root in roots:
                (root / encode(live)).mkdir(parents=True)
                (root / encode(gone)).mkdir()
            old_probe, fresh_probe = tmp / "fswatch-probe-old", tmp / "fswatch-probe-fresh"
            for probe in (old_probe, fresh_probe):
                probe.mkdir()
            old = time.time() - 86401
            os.utime(old_probe, (old, old))
            configs = [home / ".claude.json", home / ".claude/.claude.json",
                       home / ".claude-defense/.claude.json"]
            original = {"projects": {str(live): {}, str(gone): {}}, "unrelated": True}
            for config in configs:
                config.write_text(json.dumps(original))
                config.chmod(0o644)
            codex = home / ".codex/config.toml"
            codex.parent.mkdir()
            kept_toml = f'# retained\n[projects."{live}"]\ntrust_level = "trusted"\n'
            codex.write_text(kept_toml + f'[projects."{gone}"]\ntrust_level = "trusted"\n')
            # Resolve tools before swapping HOME, which changes mise's trust context.
            # `mise which` knows only configured tools, not those `mise exec` puts on PATH.
            direct = os.pathsep.join(entry for entry in os.environ["PATH"].split(os.pathsep)
                                     if Path(entry).name != "shims")
            jaq = Path(shutil.which("jaq", path=direct) or
                       subprocess.check_output(["mise", "which", "jaq"], text=True).strip())
            env = {
                **os.environ,
                "HOME": folder,
                "CLAUDE_CODE_TMPDIR": str(tmp.parent),
                "PATH": os.pathsep.join((str(jaq.parent), str(Path(sys.executable).parent),
                                         os.environ["PATH"])),
            }

            def cleanup(*args):
                return subprocess.run(
                    [BIN / "bench-clean", "--agent-stores-only", *args],
                    env=env, capture_output=True, text=True, check=False,
                )

            preview = cleanup("--dry-run")
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.assertEqual(preview.stdout.count("would remove 1"), 9)
            self.assertEqual(json.loads(configs[0].read_text()), original)
            self.assertTrue(old_probe.is_dir())
            result = cleanup()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.count("removed 1"), 9)
            for config in configs:
                self.assertEqual(json.loads(config.read_text()), {
                    "projects": {str(live): {}}, "unrelated": True,
                })
                self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(codex.read_text(), kept_toml)
            for root in roots:
                self.assertEqual(list(root.iterdir()) if root != tmp else
                                 sorted(root.iterdir()),
                                 [root / encode(live)] if root != tmp else
                                 sorted([root / encode(live), fresh_probe]))
            self.assertEqual(cleanup("--dry-run").stdout.count("would remove 0"), 9)


if __name__ == "__main__":
    unittest.main()
