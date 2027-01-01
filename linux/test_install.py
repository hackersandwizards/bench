import hashlib
import io
import json
import os
import shlex
import socket
import subprocess as sp
import sys
import tarfile
import tempfile
import tomllib
import unittest
from configparser import ConfigParser
from ipaddress import IPv4Address
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import hub
import services
import strata
import system


class InstallTest(unittest.TestCase):
    def test_linux_installer_runs_opt_in_strata_before_t3_activation(self):
        script = (services.HERE / "install.sh").read_text()
        invocation = '"$REPO_ROOT/linux/bin/bench-install-strata" --from-config < "$settings"'
        self.assertIn(invocation, script, "Linux setup never invokes the opt-in Strata installer")
        self.assertLess(script.index(invocation), script.index('"$REPO_ROOT/linux/services.py" <'))

    def test_diverged_hub_stops_before_sync(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            source = home / "source"
            local = home / ".claude"
            env = {"HOME": str(home), "PATH": f"{home}:{os.environ['PATH']}"}
            git = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture"]

            def commit(repo, message):
                sp.run(
                    [*git, "commit", "-qm", message, "--allow-empty"],
                    cwd=repo,
                    env=env,
                    check=True,
                )

            sp.run([*git, "init", "-qb", "main", source], env=env, check=True)
            (source / "scripts").mkdir()
            (source / "scripts/sync-agent-config.sh").write_text(
                "touch ../synced\nexit 1\n"
            )
            sp.run(
                [*git, "add", "scripts/sync-agent-config.sh"],
                cwd=source,
                env=env,
                check=True,
            )
            commit(source, "base")
            sp.run([*git, "clone", "-q", source, local], env=env, check=True)
            commit(local, "local")
            commit(source, "remote")
            (home / "bun").symlink_to("/usr/bin/true")
            result = sp.run(
                [sys.executable, "-B", hub.__file__],
                env=env,
                cwd=home,
                text=True,
                input=json.dumps({"hub": str(source)}),
                capture_output=True,
                check=False,
            )
            self.assertFalse((home / "synced").exists(), "sync ran with a diverged hub")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("fast-forward", result.stderr)

    def test_discovery_and_trust_after_copy(self):
        with tempfile.TemporaryDirectory() as folder, patch("hub.run") as mise:
            home = Path(folder).resolve()
            project = home / 'dev/a "project"'
            new = home / "opt/second"
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            for repo, origin in (
                (project, "https://github.com/hackersandwizards/fixture.git"),
                (project / "node_modules/ignored", "git@github.com:hackersandwizards/ignored.git"),
                (home / "dev/third-party", "https://github.com/other/fixture.git"),
                (home / "opt/lookalike-host", "https://github.com.example.org/hackersandwizards/fixture.git"),
                (home / "opt/lookalike-org", "git@github.com:hackersandwizards-other/fixture.git"),
                (home / "opt/no-origin", None),
            ):
                sp.run(["git", "init", "-q", repo], check=True, env=env)
                if origin:
                    sp.run(["git", "-C", repo, "remote", "add", "origin", origin], check=True, env=env)
            (home / "dev/link").symlink_to(project)
            code = home / ".codex/config.toml"
            code.parent.mkdir()
            code.write_text("# custom\nmodel = 'existing'\n")
            self.assertEqual(list(hub.checkouts(home)), [project])
            hub.trust(home, set(hub.checkouts(home)))
            sp.run(["git", "init", "-q", new], check=True, env=env)
            sp.run(
                ["git", "-C", new, "remote", "add", "origin", "git@github.com:hackersandwizards/second.git"],
                check=True,
                env=env,
            )
            (new / "mise.toml").touch()
            (new / "broken/.git").mkdir(parents=True)
            with patch("sys.stderr", new_callable=io.StringIO) as warning:
                repos = set(hub.checkouts(home))
                self.assertIn("broken", warning.getvalue())
            self.assertEqual(repos, {new, project})
            hub.trust(home, repos)
            mise.assert_called_once_with("mise", "trust", str(new))
            claude = home / ".claude.json"
            pi = home / ".pi/agent/trust.json"
            agy = home / ".gemini/antigravity-cli/settings.json"
            files = [code, claude, pi, agy]
            stamps = [p.stat().st_mtime_ns for p in files]
            hub.trust(home, repos)
            self.assertEqual(stamps, [p.stat().st_mtime_ns for p in files])
            self.assertTrue(code.read_text().startswith("# custom\n"))
            for key in map(str, repos):
                self.assertEqual(
                    tomllib.loads(code.read_text())["projects"][key]["trust_level"],
                    "trusted",
                )
                self.assertTrue(
                    json.loads(claude.read_text())["projects"][key][
                        "hasTrustDialogAccepted"
                    ]
                )
                self.assertTrue(json.loads(pi.read_text())[key])
                self.assertEqual(
                    json.loads(agy.read_text())["trustedWorkspaces"].count(key), 1
                )

    def test_pending_link_is_not_replaced(self):
        with patch("services.sp.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '{"status":"pending"}'
            services.connect("fixture")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(
                run.call_args.args[0], ["t3", "connect", "request", "status", "--json"]
            )

    def test_qonto_installer(self):
        script = (services.HERE / "install.sh").read_text()
        vendor = script[script.index("install_vendor()"):script.index("step 'Shell startup'")]
        setup = """
            set -e -o pipefail
            have() { command -v "$1" >/dev/null; }
            ok() { :; }
            abort() { echo "$1"; exit 1; }
            curl() {
                [[ $* == *https://install.qonto.com/cli ]] || exit 1
                echo 'echo "$QONTO_INSTALL_DIR" >> "$HOME/installed"; touch "$QONTO_INSTALL_DIR/qonto"; chmod +x "$QONTO_INSTALL_DIR/qonto"'
            }
            timeout() { shift; "$@"; }
            step() { :; }
            claude() { :; }
            agy() { :; }
            t3() { :; }
            ANTIDOTE_SH="$HOME/installed"
            touch "$ANTIDOTE_SH"
        """
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            local = home / ".local/bin"
            local.mkdir(parents=True)
            env = {"HOME": folder, "PATH": f"{local}:/bin:/usr/bin"}
            for _ in range(2):
                sp.run(["bash", "-c", setup + vendor], check=True, env=env)
            self.assertEqual((home / "installed").read_text(), f"{local}\n")

    def test_service_files(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, XDG_CACHE_HOME=""),
        ):
            home = Path(folder)
            env = home / ".t3/service.env"
            env.parent.mkdir()
            env.write_text("OTHER=keep\nNODE_DISABLE_COMPILE_CACHE=0\n")
            self.assertEqual(services.configure(home), (True, True, True))
            self.assertEqual(services.configure(home), (False, False, False))
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            self.assertIn("OTHER=keep\nNODE_DISABLE_COMPILE_CACHE=1\n", env.read_text())
            self.assertIn(
                f'CHROME_MCP_SEED_COOKIES="{home}/.t3/userdata/server-browser/profiles/default/Default/Cookies"\n',
                env.read_text(),
            )
            self.assertIn("QONTO_CLI_STORE_CLEARTEXT=1\n", env.read_text())
            self.assertNotIn("\nPATH=", env.read_text())
            self.assertTrue((home / ".cache/claude-code-tmp").is_dir())
            path = (home / ".config/environment.d/90-bench.conf").read_text()
            self.assertIn(str(home / ".local/share/mise/shims"), path)
            self.assertIn(str(services.HERE.parent / "bin"), path)
            self.assertIn(":/usr/bin/core_perl", path)

    def test_codex_runtime_env(self):
        expected = {
            "NODE_DISABLE_COMPILE_CACHE": "1",
            "BUN_RUNTIME_TRANSPILER_CACHE_PATH": "0",
            "QONTO_CLI_STORE_CLEARTEXT": "1",
        }
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "config.toml"
            self.assertTrue(services.codex_env(config))
            self.assertEqual(tomllib.loads(config.read_text())["shell_environment_policy"]["set"], expected)
            config.write_text(
                '[shell_environment_policy.set]\nKEEP = "1"\n\n[projects."/x"]\ntrust_level = "trusted"\n'
            )
            self.assertTrue(services.codex_env(config))
            self.assertFalse(services.codex_env(config))
            data = tomllib.loads(config.read_text())
            self.assertEqual(data["shell_environment_policy"]["set"], {"KEEP": "1", **expected})
            self.assertEqual(data["projects"], {"/x": {"trust_level": "trusted"}})
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            config.write_text('[shell_environment_policy.set]\nNODE_DISABLE_COMPILE_CACHE = "0"\n')
            with self.assertRaises(SystemExit):
                services.codex_env(config)

    def test_fresh_linux_install_provisions_qonto_cleartext_for_t3_and_codex(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, XDG_CACHE_HOME=""),
        ):
            home = Path(folder)
            self.assertEqual(services.configure(home), (True, True, True))
            service_env = home / ".t3/service.env"
            codex_cfg = home / ".codex/config.toml"
            manager_env = home / ".config/environment.d/90-bench.conf"
            self.assertEqual(service_env.stat().st_mode & 0o777, 0o600)
            self.assertEqual(codex_cfg.stat().st_mode & 0o777, 0o600)
            self.assertIn("QONTO_CLI_STORE_CLEARTEXT=1\n", service_env.read_text())
            self.assertIn("T3CODE_TELEMETRY_ENABLED=false\n", service_env.read_text())
            self.assertIn("T3CODE_OTEL_SDK_DISABLED=true\n", service_env.read_text())
            self.assertIn("QONTO_CLI_STORE_CLEARTEXT=1\n", manager_env.read_text())
            self.assertEqual(
                tomllib.loads(codex_cfg.read_text())["shell_environment_policy"]["set"][
                    "QONTO_CLI_STORE_CLEARTEXT"
                ],
                "1",
            )
            doctor = services.HERE.parent / "bin/bench-doctor"
            lib = services.HERE.parent / "bin/_lib.sh"
            script = (
                f'OSTYPE=linux-gnu; HOME={folder!r}; '
                # A mise shim refuses to run under the temporary HOME.
                f'PATH={str(Path(sys.executable).parent)!r}:$PATH; '
                f'source {str(lib)!r}; '
                f'eval "$(awk \'/^check_runtime_env\\(\\)/,/^\\}}/\' {str(doctor)!r})"; '
                'check_runtime_env'
            )
            check = sp.run(["bash", "-c", script], capture_output=True, text=True, check=True)
            self.assertIn("service.env sets the runtime environment", check.stdout)
            self.assertIn("config.toml [shell_environment_policy.set] sets the runtime environment", check.stdout)
            self.assertNotIn("⚠", check.stdout)

    def test_codex_env_cli_mode_and_linux_installer_wiring(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with (
                patch.object(sys, "argv", ["services.py", "--codex-env"]),
                patch.object(Path, "home", return_value=home),
            ):
                services.main()
            config = home / ".codex/config.toml"
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                tomllib.loads(config.read_text())["shell_environment_policy"]["set"][
                    "QONTO_CLI_STORE_CLEARTEXT"
                ],
                "1",
            )
        installer = (services.HERE / "install.sh").read_text()
        self.assertIn('"$REPO_ROOT/linux/services.py" --codex-env', installer)
        self.assertIn('"$REPO_ROOT/bin/_pi_extensions.py" --seed', installer)

    def test_desktop_portal_setup_masks_the_gtk_backend(self):
        for is_failed, expected in (
            (
                0,
                [
                    call("systemctl", "--user", "mask", "--now", "xdg-desktop-portal-gtk.service"),
                    call("systemctl", "--user", "reset-failed", "xdg-desktop-portal-gtk.service"),
                ],
            ),
            (
                1,
                [
                    call("systemctl", "--user", "mask", "--now", "xdg-desktop-portal-gtk.service"),
                ],
            ),
        ):
            with (
                self.subTest(is_failed=is_failed),
                patch.object(sys, "argv", ["services.py", "--disable-desktop-portal"]),
                patch("sys.stdin", io.StringIO("{}")),
                patch("services.sp.call", return_value=is_failed),
                patch("services.run") as run,
            ):
                services.main()
            self.assertEqual(run.call_args_list, expected)

    def test_secret_service_setup_masks_and_stops_both_activation_paths(self):
        manager = ("systemctl", "--user")
        with (
            patch.object(sys, "argv", ["services.py", "--disable-secret-service"]),
            patch("sys.stdin", io.StringIO("{}")),
            patch("services.run") as run,
        ):
            services.main()
        self.assertEqual(run.call_args_list, [
            call(
                *manager, "mask", "--now",
                "gnome-keyring-daemon.socket", "gnome-keyring-daemon.service",
            ),
            call(*manager, "reload", "dbus.service"),
            call(*manager, "stop", "dbus-*-org.freedesktop.secrets@*.service"),
        ])

        override = (
            services.HERE / "home/.local/share/dbus-1/services/org.freedesktop.secrets.service"
        )
        self.assertEqual(
            override.read_text().splitlines(),
            ["[D-BUS Service]", "Name=org.freedesktop.secrets", "Exec=/usr/bin/false"],
        )

    def test_t3_provider_merge_creates_missing_provider_instances(self):
        merge = services.HERE.parent / "bin/t3-claude-provider.jaq"
        result = sp.run(
            ["jaq", "-f", str(merge)], input='{"local": true}',
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = json.loads(result.stdout)
        self.assertTrue(settings["local"])
        self.assertEqual(settings["providerInstances"]["claudeAgent"]["driver"], "claudeAgent")

    def test_t3_provider_merge_adds_claude_defense_only_with_its_directory(self):
        merge = services.HERE.parent / "bin/t3-claude-provider.jaq"
        favorite = {"provider": "claudeDefense", "model": "claude-opus-5-6"}

        def apply(settings, **extra):
            env = {k: v for k, v in os.environ.items() if k != "T3_CLAUDE_DEFENSE_DIR"}
            return json.loads(sp.run(
                ["jaq", "-f", str(merge)], input=json.dumps(settings), env={**env, **extra},
                capture_output=True, text=True, check=True,
            ).stdout)

        local = {
            "favorites": [{"provider": "codex", "model": "fixture"}],
            "providerInstances": {"claudeDefense": {
                "config": {"extra": True, "launchArgs": "--old"},
                "environment": [
                    {"name": "LOCAL", "value": "keep"},
                    {"name": "CLAUDE_SECURESTORAGE_CONFIG_DIR", "value": "~/.claude-defense", "sensitive": False},
                ],
            }},
            "providerModelPreferences": {"claudeAgent": {
                "hiddenModels": ["claude-old", "claude-sonnet-5-6", "claude-mythos-5-1", "claude-older"],
                "modelOrder": [],
            }},
        }
        for extra in ({}, {"T3_CLAUDE_DEFENSE_DIR": ""}):
            with self.subTest(extra=extra):
                untouched = apply(local, **extra)
                self.assertEqual(untouched["favorites"], local["favorites"])
                self.assertEqual(untouched["providerModelPreferences"], local["providerModelPreferences"])
                self.assertEqual(
                    untouched["providerInstances"]["claudeDefense"], local["providerInstances"]["claudeDefense"],
                )
                self.assertEqual(list(apply({}, **extra)["providerInstances"]), ["claudeAgent"])

        defense = {"T3_CLAUDE_DEFENSE_DIR": "/fixture/.claude-defense"}
        merged = apply(local, **defense)
        self.assertEqual(merged["providerInstances"]["claudeDefense"], {
            "driver": "claudeAgent",
            "displayName": "Claude Defense",
            "usageAccess": "allowed",
            "config": {"binaryPath": "claude", "extra": True, "launchArgs": "--mcp-config .mcp.json"},
            "environment": [
                {"name": "LOCAL", "value": "keep"},
                {"name": "CLAUDE_CONFIG_DIR", "value": "/fixture/.claude-defense", "sensitive": False},
            ],
        })
        self.assertEqual(
            merged["providerInstances"]["claudeAgent"], untouched["providerInstances"]["claudeAgent"],
        )
        self.assertEqual(merged["providerModelPreferences"], {
            **local["providerModelPreferences"],
            "claudeDefense": {
                "hiddenModels": [
                    "claude-old", "claude-sonnet-5-6", "claude-mythos-5-1", "claude-older", "claude-mythos-5-2",
                ],
                "modelOrder": ["claude-opus-5-6"],
            },
        })
        self.assertEqual(merged["favorites"], [*local["favorites"], favorite])
        self.assertEqual(apply(merged, **defense), merged)
        self.assertEqual(
            apply({}, **defense)["providerModelPreferences"]["claudeDefense"]["hiddenModels"],
            ["claude-sonnet-5-6", "claude-mythos-5-2", "claude-mythos-5-1"],
        )

    def test_t3_providers_include_claude_defense_only_with_its_profile(self):
        manager = ("systemctl", "--user")
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("services.run") as run,
            patch("services.require_outside_t3"),
            patch.dict(os.environ, {"T3_CLAUDE_DEFENSE_DIR": "/inherited"}),
        ):
            home = Path(folder).resolve()
            path = home / ".t3/userdata/settings.json"
            services.providers(manager, home)
            settings = json.loads(path.read_text())
            self.assertNotIn("claudeDefense", settings["providerInstances"])
            self.assertNotIn("claudeDefense", settings["providerModelPreferences"])

            defense = home / ".claude-defense"
            defense.mkdir()
            services.providers(manager, home)
            settings = json.loads(path.read_text())
            self.assertEqual(settings["providerInstances"]["claudeDefense"]["environment"], [
                {"name": "CLAUDE_CONFIG_DIR", "value": str(defense), "sensitive": False},
            ])
            hidden = settings["providerModelPreferences"]["claudeDefense"]["hiddenModels"]
            self.assertEqual(hidden, [
                *settings["providerModelPreferences"]["claudeAgent"]["hiddenModels"],
                "claude-sonnet-5-6", "claude-mythos-5-2", "claude-mythos-5-1",
            ])
            self.assertNotIn("claude-opus-5-6", hidden)
            self.assertEqual(
                settings["favorites"].count({"provider": "claudeDefense", "model": "claude-opus-5-6"}), 1,
            )
            run.reset_mock()
            services.providers(manager, home)
            run.assert_not_called()

    def test_standalone_claude_defense_keeps_other_t3_settings_and_the_service_state(self):
        favorite = {"provider": "claudeDefense", "model": "claude-opus-5-6"}
        other = {"provider": "codex", "model": "fixture"}
        local = {
            "favorites": [favorite, other, favorite, other],
            "providerInstances": {
                "pi": {"enabled": False},
                "claudeAgent": {"config": {"launchArgs": "--custom"}},
            },
            "providerModelPreferences": {
                "claudeAgent": {"hiddenModels": ["claude-opus-5-6", "claude-old"], "modelOrder": ["claude-old"]},
                "pi": {"hiddenModels": ["fixture"]},
            },
        }
        stop = call("systemctl", "--user", "stop", "t3code.service")
        start = call("systemctl", "--user", "start", "t3code.service")
        for state, expected in (
            ("active", [stop, start]),
            ("reloading", [stop, start]),
            ("inactive", []),
            ("failed", []),
            ("activating", [stop, start]),
        ):
            with (
                self.subTest(state=state), tempfile.TemporaryDirectory() as folder,
                patch.object(sys, "argv", ["services.py", "--claude-defense"]),
                patch("sys.stdin", io.StringIO("{}")), patch("services.require_outside_t3"),
                patch("services.run") as run,
            ):
                home = Path(folder).resolve()
                (home / ".claude-defense").mkdir()
                (home / "bin").mkdir()
                systemctl = home / "bin/systemctl"
                systemctl.write_text(f"#!/bin/sh\necho {state}\n")
                systemctl.chmod(0o755)
                path = home / ".t3/userdata/settings.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(local))
                bindings = path.with_name("keybindings.json")
                bindings.write_text("[]")

                def save_on_stop(*args, path=path):
                    if args[2] == "stop":
                        path.write_text(json.dumps({**json.loads(path.read_text()), "saved": "late"}))

                run.side_effect = save_on_stop
                with (
                    patch.dict(os.environ, {"PATH": f"{home / 'bin'}:{os.environ['PATH']}"}),
                    patch("services.Path.home", return_value=home),
                ):
                    services.main()
                    self.assertEqual(run.call_args_list, expected)
                    settings = json.loads(path.read_text())
                    self.assertEqual(settings.pop("saved", None), "late" if expected else None)
                    self.assertEqual(bindings.read_text(), "[]")
                    instance = settings["providerInstances"].pop("claudeDefense")
                    self.assertEqual(instance["displayName"], "Claude Defense")
                    self.assertEqual(settings["providerModelPreferences"].pop("claudeDefense"), {
                        "hiddenModels": ["claude-old", "claude-sonnet-5-6", "claude-mythos-5-2", "claude-mythos-5-1"],
                        "modelOrder": ["claude-opus-5-6"],
                    })
                    self.assertEqual(settings.pop("favorites"), [favorite, other, other])
                    self.assertEqual(settings, {key: local[key] for key in settings})
                    self.assertEqual(settings.keys(), local.keys() - {"favorites"})
                    run.reset_mock()
                    services.main()
                    run.assert_not_called()

        for label, script in (
            ("deactivating", "#!/bin/sh\necho deactivating\nexit 3\n"),
            ("failed query", "#!/bin/sh\necho 'Failed to connect to bus' >&2\nexit 1\n"),
        ):
            with (
                self.subTest(ambiguous=label), tempfile.TemporaryDirectory() as folder,
                patch.object(sys, "argv", ["services.py", "--claude-defense"]),
                patch("sys.stdin", io.StringIO("{}")), patch("services.require_outside_t3"),
                patch("services.run") as run,
            ):
                home = Path(folder).resolve()
                (home / ".claude-defense").mkdir()
                (home / "bin").mkdir()
                systemctl = home / "bin/systemctl"
                systemctl.write_text(script)
                systemctl.chmod(0o755)
                path = home / ".t3/userdata/settings.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(local))
                with (
                    patch.dict(os.environ, {"PATH": f"{home / 'bin'}:{os.environ['PATH']}"}),
                    patch("services.Path.home", return_value=home),
                    self.assertRaisesRegex(SystemExit, "Cannot change T3 settings"),
                ):
                    services.main()
                run.assert_not_called()
                self.assertEqual(json.loads(path.read_text()), local)

    def test_claude_defense_symlinks_stop_trust_and_provider_setup(self):
        manager = ("systemctl", "--user")
        for name in ("", ".credentials.json", ".claude.json", "sessions", "projects", "history.jsonl"):
            with (
                self.subTest(name=name), tempfile.TemporaryDirectory() as folder,
                patch("services.run"), patch("services.require_outside_t3"),
            ):
                home = Path(folder).resolve()
                shared = home / "shared"
                shared.mkdir()
                link = home / ".claude-defense" / name
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(shared)
                for action, *args in (
                    (hub.trust, home, {home / "dev/fixture"}),
                    (hub.trust_claude_defense, home),
                    (services.providers, manager, home),
                    (services.claude_defense_provider, manager, home),
                ):
                    with self.assertRaisesRegex(SystemExit, "real directory" if not name else "is a symlink"):
                        action(*args)
                self.assertEqual(list(shared.iterdir()), [])
                self.assertFalse((home / ".t3").exists())
                self.assertFalse((home / ".codex").exists())

    def test_claude_defense_path_matches_the_cli_through_a_linked_home(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("services.run"), patch("services.require_outside_t3"),
        ):
            root = Path(folder).resolve()
            (root / "real/.claude-defense").mkdir(parents=True)
            home = root / "linked"
            home.symlink_to("real")
            claude = root / "claude"
            claude.write_text('#!/bin/sh\necho "$CLAUDE_CONFIG_DIR|${CLAUDE_SECURESTORAGE_CONFIG_DIR-unset}"\n')
            claude.chmod(0o755)
            cli = sp.run(
                [services.HERE.parent / "bin/claude-defense"], cwd=root, capture_output=True, text=True, check=True,
                env={**os.environ, "HOME": str(home), "PATH": f"{root}:{os.environ['PATH']}"},
            ).stdout.strip()
            services.providers(("systemctl", "--user"), home)
            instance = json.loads((home / ".t3/userdata/settings.json").read_text())["providerInstances"]["claudeDefense"]
            physical = str(root / "real/.claude-defense")
            self.assertEqual({entry["value"] for entry in instance["environment"]}, {physical})
            self.assertEqual(cli, f"{physical}|unset")

    def test_hub_trust_covers_an_existing_claude_defense_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            repo = home / "dev/fixture"
            repo.mkdir(parents=True)
            hub.trust(home, {repo})
            self.assertFalse((home / ".claude-defense").exists())
            config = home / ".claude-defense/.claude.json"
            config.parent.mkdir()
            hub.trust(home, {repo})
            self.assertTrue(config.exists(), "hub.trust skipped ~/.claude-defense/.claude.json")
            self.assertEqual(
                json.loads(config.read_text()), {"projects": {str(repo): {"hasTrustDialogAccepted": True}}},
            )
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)

    def test_t3_settings_drift_never_stops_the_calling_service(self):
        read_text = Path.read_text
        with tempfile.TemporaryDirectory() as folder, patch("services.run") as run:
            home = Path(folder)
            with (
                patch.object(Path, "read_text", lambda p: (
                    "0::/user.slice/user@1000.service/app.slice/t3code.service\n"
                    if p == Path("/proc/self/cgroup") else read_text(p)
                )),
                self.assertRaisesRegex(SystemExit, "outside T3"),
            ):
                services.providers(("systemctl", "--user"), home)
            run.assert_not_called()
            self.assertFalse((home / ".t3/userdata/settings.json").exists())

    def test_t3_clean_install_sets_pi_model_order(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("services.run"),
            patch("services.require_outside_t3"),
        ):
            home = Path(folder)
            services.providers(("systemctl", "--user"), home)
            settings = json.loads((home / ".t3/userdata/settings.json").read_text())
            pi = settings["providerModelPreferences"]["pi"]
            self.assertEqual([model for model in pi["modelOrder"] if model not in pi["hiddenModels"]], [
                "anthropic/claude-opus-5-6",
                "anthropic/claude-sonnet-5-6",
                "openai-codex/gpt-6.3-astra",
                "openai-codex/gpt-6.2-sol",
                "google-ai-ultra/gemini-4-neon",
                "google-ai-ultra/gemini-helium",
                "workstation/qwen4-35b-a3b",
                "macbook/qwen4-35b-a3b",
                "openai-codex/gpt-6-luna",
            ])
            self.assertEqual(settings["defaultModelSelection"], {"instanceId": "claudeAgent", "model": "claude-opus-5-6"})
            self.assertEqual(settings["fallbackModelSelection"], {"instanceId": "antigravity", "model": "gemini-4-neon"})
            self.assertIn({"provider": "claudeAgent", "model": "claude-opus-5-6"}, settings["favorites"])
            self.assertIn({"provider": "claudeAgent", "model": "claude-sonnet-5-6"}, settings["favorites"])
            self.assertIn({"provider": "pi", "model": "anthropic/claude-opus-5-6"}, settings["favorites"])
            self.assertIn({"provider": "pi", "model": "anthropic/claude-sonnet-5-6"}, settings["favorites"])
            self.assertIn("claude-opus-5-5", settings["providerModelPreferences"]["claudeAgent"]["hiddenModels"])
            self.assertIn("claude-fable-5-2", settings["providerModelPreferences"]["claudeAgent"]["hiddenModels"])
            self.assertIn("claude-opus-5-5", settings["providerModelPreferences"]["antigravity"]["hiddenModels"])
            self.assertIn("anthropic/claude-opus-5-5", pi["hiddenModels"])
            self.assertIn("anthropic/claude-fable-5-2", pi["hiddenModels"])
            self.assertIn({"provider": "pi", "model": "workstation/qwen4-35b-a3b"}, settings["favorites"])
            self.assertIn({"provider": "pi", "model": "macbook/qwen4-35b-a3b"}, settings["favorites"])
            self.assertIn({"provider": "antigravity", "model": "gemini-helium"}, settings["favorites"])
            self.assertIn({"provider": "pi", "model": "google-ai-ultra/gemini-helium"}, settings["favorites"])
            self.assertNotIn("gemini-helium", settings["providerModelPreferences"]["antigravity"]["hiddenModels"])
            self.assertNotIn("google-ai-ultra/gemini-helium", pi["hiddenModels"])
            self.assertIn({"kind": "at", "day": "tomorrow", "time": "09:00"}, settings["snoozePresets"])

    def test_t3_preserves_explicit_local_pi_model_order(self):
        for order in (["example/model-b", "example/model-a"], []):
            with (
                self.subTest(order=order), tempfile.TemporaryDirectory() as folder,
                patch("services.run"), patch("services.require_outside_t3"),
            ):
                home = Path(folder)
                path = home / ".t3/userdata/settings.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"providerModelPreferences": {"pi": {"modelOrder": order}}}))
                services.providers(("systemctl", "--user"), home)
                settings = json.loads(path.read_text())
                self.assertEqual(settings["providerModelPreferences"]["pi"]["modelOrder"], order)

    def test_t3_baseline_preserves_local_settings_and_restarts_only_for_changes(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("services.run") as run,
            patch("services.require_outside_t3"),
        ):
            home = Path(folder)
            settings = home / ".t3/userdata/settings.json"
            bindings = settings.with_name("keybindings.json")
            settings.parent.mkdir(parents=True)
            local = {
                "other": {"keep": True},
                "compactIdleThreads": False,
                "providerInstances": {
                    "pi": {"enabled": False, "environment": {"LOCAL_SETTING": "keep"}},
                    "antigravity": {"enabled": True},
                    "claudeAgent": {
                        "usageAccess": "allowed",
                        "config": {"extra": True},
                        "environment": [{"name": "LOCAL", "value": "keep"}],
                    },
                    "local": {"enabled": False},
                },
            }
            settings.write_text(json.dumps(local))
            bindings.write_text("[]")
            manager = ("systemctl", "--user")
            restart = [
                call(*manager, "stop", "t3code.service"),
                call(*manager, "start", "t3code.service"),
            ]
            baseline = json.loads((services.HERE / "t3-settings.json").read_text())
            services.providers(manager, home)
            expected = {
                **local,
                **baseline,
                "providerInstances": {
                    "pi": {
                        "driver": "pi",
                        "displayName": "Pi",
                        "enabled": True,
                        "environment": {"LOCAL_SETTING": "keep"},
                    },
                    "antigravity": {"enabled": True},
                    "claudeAgent": {
                        "driver": "claudeAgent",
                        "usageAccess": "allowed",
                        "config": {
                            "extra": True,
                            "binaryPath": "claude",
                            "launchArgs": "--mcp-config .mcp.json",
                        },
                        "environment": [
                            {"name": "LOCAL", "value": "keep"},
                            {"name": "CLAUDE_CONFIG_DIR", "value": "~/.claude", "sensitive": False},
                            {"name": "CLAUDE_SECURESTORAGE_CONFIG_DIR", "value": "", "sensitive": False},
                        ],
                    },
                    "local": {"enabled": False},
                },
            }
            self.assertEqual(json.loads(settings.read_text()), expected)
            self.assertEqual(
                json.loads(bindings.read_text()),
                json.loads((services.HERE / "t3-keybindings.json").read_text()),
            )
            self.assertEqual(run.call_args_list, restart)
            stamps = [path.stat().st_mtime_ns for path in (settings, bindings)]
            run.reset_mock()
            services.providers(manager, home)
            run.assert_not_called()
            self.assertEqual([path.stat().st_mtime_ns for path in (settings, bindings)], stamps)

            bindings.write_text("[]")
            services.providers(manager, home)
            self.assertEqual(run.call_args_list, restart)
            self.assertEqual(settings.stat().st_mtime_ns, stamps[0])

    def test_limine_visible_entries(self):
        menu = "default_entry: 3\n/+Expanded\n  //Linux\n/Closed\n  //Hidden\n/Other\n"
        with patch("sys.stdout", new_callable=io.StringIO) as notice:
            self.assertTrue(system.limine(menu, 2).startswith("default_entry: 2\n"))
            self.assertIn("3", notice.getvalue())
        for entry in (1, 3, 5):
            with self.assertRaises(SystemExit):
                system.limine(menu, entry)

    def test_t3_lan_firewall_keeps_ipv4_and_rejects_ipv6(self):
        settings = {"lan": "192.168.10.0/24"}
        allow = "ufw allow from 192.168.10.0/24 to any port 3773 proto tcp"
        reject = "ufw reject from ::/0 to any port 3773 proto tcp comment bench-t3-ipv6"
        shown_reject = "ufw reject 3773/tcp comment 'bench-t3-ipv6'"
        for added, expected in (
            ("", [allow, reject]),
            (allow, [reject]),
            (f"{allow}\n{shown_reject}", []),
        ):
            with (
                self.subTest(added=added),
                patch("services.output", side_effect=["Status: active\nDefault: deny (incoming)", added]),
                patch("services.run") as run,
            ):
                services.configure_t3_firewall(system.lan_rule(settings))
                self.assertEqual(run.call_args_list, [call("sudo", "-n", *rule.split()) for rule in expected])

    def test_ufw_keeps_scoped_ssh_clients_connected(self):
        settings = {"lan": "192.168.10.0/24"}
        for env in (
            {"SSH_CONNECTION": "192.168.10.42 54321 192.168.10.2 22"},
            {"SSH_CLIENT": "100.80.1.2 54321 22"},
        ):
            with (
                self.subTest(env=env),
                patch.dict(os.environ, env, clear=True),
                patch("system.output", side_effect=["Status: active", "ufw allow 22", "ext4", *["enabled"] * 3]),
                patch("system.run") as run,
                patch("system.sp.call", return_value=0),
            ):
                system.activate(settings, set())
                self.assertEqual(
                    run.call_args_list,
                    [call(*rule.split()) for rule in system.ssh_rules(settings)]
                    + [call("ufw", "--force", "delete", "allow", "22"), call("ufw", "default", "deny", "incoming")],
                )

    def test_ufw_refuses_changes_that_can_lock_out_ssh(self):
        settings = {"lan": "192.168.10.0/24"}
        for env, status, added in (
            ({"SSH_CONNECTION": "192.168.11.42 54321 192.168.10.2 22"}, "Status: active", "ufw allow 22"),
            ({"SSH_CLIENT": "203.0.113.8 54321 22"}, "Status: active", ""),
            ({"SSH_CLIENT": "invalid"}, "Status: active\nDefault: deny (incoming)", "ufw allow 22"),
        ):
            with (
                self.subTest(env=env, added=added),
                patch.dict(os.environ, env, clear=True),
                patch("system.output", side_effect=[status, added, "ext4", *["enabled"] * 3]),
                patch("system.run") as run,
                patch("system.sp.call", return_value=0),
            ):
                with self.assertRaisesRegex(SystemExit, "SSH lockout"):
                    system.activate(settings, set())
                run.assert_not_called()

    def test_batch_slice_reserves_cpu_for_interactive_work(self):
        path = services.HERE / "home/.config/systemd/user/app-benchbatch.slice"
        config = ConfigParser(interpolation=None)
        self.assertEqual(config.read(path), [str(path)], "Stow the batch slice through linux/home")
        self.assertEqual(dict(config["Slice"]), {"cpuweight": "20", "cpuquota": "2400%"})

    def test_only_the_test_slice_is_ended_when_memory_runs_out(self):
        units = services.HERE / "home/.config/systemd/user"
        config = ConfigParser(interpolation=None)
        path = units / "app-benchtest.slice"
        self.assertEqual(config.read(path), [str(path)], "Stow the test slice through linux/home")
        self.assertEqual(dict(config["Slice"]), {
            "managedoomswap": "kill",
            "managedoommemorypressure": "kill",
            "managedoommemorypressurelimit": "40%",
            "managedoommemorypressuredurationsec": "10s",
        })
        # The name of CachyOS's generated drop-in: a file of that name here replaces it for every slice.
        mask = units / "slice.d/10-oomd-per-slice-defaults.conf"
        settings = [line for line in mask.read_text().splitlines() if line and not line.startswith("#")]
        self.assertEqual(settings, [])

    def test_bad_sshd_config_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder, patch("system.output") as check:
            path = Path(folder) / "key.conf"
            check.side_effect = sp.CalledProcessError(1, ["sshd", "-T"])
            with self.assertRaises(SystemExit):
                system.install_ssh(path, "new")
            self.assertFalse(path.exists())
            path.write_text("original")
            with self.assertRaises(SystemExit):
                system.install_ssh(path, "new")
            self.assertEqual(path.read_text(), "original")

    def test_system(self):
        before = "etc/ufw/before.rules"
        pac = "etc/pacman.conf"
        base = {before: "*filter\nCOMMIT\n", pac: "[options]\n#CheckSpace\n", system.DOCKER: "{}"}
        settings = {"router": str(IPv4Address(socket.INADDR_LOOPBACK))}
        files = system.files(settings, "fixture", base.__getitem__)
        self.assertEqual(files[pac], "[options]\nCheckSpace\n")
        self.assertIn("-p igmp", files[before])
        self.assertNotIn("etc/systemd/zram-generator.conf", files)
        self.assertFalse(any("sleep" in key or "wifi" in key for key in files))
        self.assertEqual(files, system.files(settings, "fixture", files.__getitem__))
        with self.assertRaises(ValueError):
            system.files({"router": "bad"}, "fixture", base.__getitem__)


class StrataTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.home / ".local/share/strata"
        self.env = self.home / ".config/strata/service.env"

    def test_config_is_opt_in_and_standalone_does_not_read_config(self):
        for config in ({}, {"local_llm": False}, {"local_llm": "strata"}, None):
            with (
                self.subTest(config=config),
                patch("sys.stdin", io.StringIO(json.dumps(config)) if config is not None else None),
                patch("sys.platform", "linux"),
                patch("strata.platform.machine", return_value="x86_64"),
                patch("strata.os.getuid", return_value=1000),
                patch("strata.pwd.getpwuid", return_value=SimpleNamespace(
                    pw_name="fixture", pw_dir=str(self.home),
                )),
                patch.dict(os.environ, {}, clear=True),
                patch("strata.setup_strata") as setup,
            ):
                strata.main(["--from-config"] if config is not None else [])
                if config is None or config == {"local_llm": "strata"}:
                    setup.assert_called_once_with("fixture", self.home, self.data)
                else:
                    setup.assert_not_called()
        with (
            patch("sys.stdin", io.StringIO('{"local_llm": true}')),
            patch("sys.stderr", new_callable=io.StringIO) as stderr,
            self.assertRaises(SystemExit),
        ):
            strata.main(["--from-config"])
        self.assertIn('set local_llm to false or "strata"', stderr.getvalue())

    def test_archive_sha256_before_extraction_and_rerun_skips_download(self):
        fixture = self.home / "fixture.tar.gz"
        with tarfile.open(fixture, "w:gz") as archive:
            executable = tarfile.TarInfo("bin/strata")
            executable.mode = 0o755
            executable.size = 3
            archive.addfile(executable, io.BytesIO(b"cli"))
        body = fixture.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        target = self.data / "terminal/fixture"
        asset = (strata.CONTROL[0], digest)

        def download(*args):
            self.assertEqual(args[-1], f"{strata.RELEASE}/{asset[0]}")
            Path(args[args.index("--output") + 1]).write_bytes(body)

        with patch("strata.run", side_effect=download) as curl:
            with self.assertRaisesRegex(SystemExit, "SHA256 mismatch"):
                strata.install_archive((asset[0], "0" * 64), target, "bin/strata")
            self.assertFalse(target.exists())
            strata.install_archive(asset, target, "bin/strata")
            strata.install_archive(asset, target, "bin/strata")
            self.assertEqual(curl.call_count, 2)
        self.assertEqual((target / "bin/strata").read_bytes(), b"cli")
        self.assertEqual((target / ".bench-sha256").read_text(), digest)
        self.assertTrue(os.access(target / "bin/strata", os.X_OK))

    def test_setup_only_installs_unit_adds_render_when_missing_and_preserves_env(self):
        units = []

        def system_call(*args):
            if args[2] == "install":
                units.append(Path(args[-2]).read_text())

        with (
            patch("strata.output", side_effect=["fixture video", "fixture video render"]) as groups,
            patch("strata.run", side_effect=system_call) as run,
            patch("strata.install_archive") as install,
        ):
            strata.setup_strata("fixture", self.home, self.data)
            self.assertEqual(self.env.read_text(), (
                "# Bash configuration, read as the service user.\n"
                "STRATA_PROFILE=\n"
                "STRATA_EXTRA_ARGS=(--parallel 1 --offline)\n"
            ))
            self.env.write_text("STRATA_PROFILE=fixture\n")
            strata.setup_strata("fixture", self.home, self.data)
        self.assertEqual(groups.call_args_list, [call("id", "-nG", "fixture")] * 2)
        self.assertEqual(install.call_args_list, [
            call(strata.CONTROL, self.data / "terminal/0.1.84", "bin/strata"),
            call(strata.ENGINE, self.data / "components/engine/0.1.84-linux-x86_64-hip-rx9070", "strata"),
        ] * 2)
        self.assertEqual((self.home / ".local/bin/strata").readlink(), self.data / "terminal/current/bin/strata")
        self.assertEqual((self.data / "terminal/current").readlink(), self.data / "terminal/0.1.84")
        self.assertEqual(self.env.read_text(), "STRATA_PROFILE=fixture\n")
        install_calls = [c.args for c in run.call_args_list if c.args[2] == "install"]
        self.assertEqual(len(install_calls), 2)
        for args in install_calls:
            self.assertEqual(args[:-2], ("sudo", "-n", "install", "-o", "root", "-g", "root", "-m", "0644"))
            self.assertEqual(args[-1], "/etc/systemd/system/strata.service")
        self.assertEqual([c for c in run.call_args_list if c.args[2] != "install"], [
            call("sudo", "-n", "usermod", "-aG", "render", "fixture"),
            call("sudo", "-n", "systemctl", "daemon-reload"),
            call("sudo", "-n", "systemctl", "daemon-reload"),
        ])
        self.assertEqual(units, [strata.service_unit("fixture", self.data)] * 2)

    def test_service_skips_blank_profile_and_locks_endpoint_after_extra_flags(self):
        unit = ConfigParser(interpolation=None)
        unit.read_string(strata.service_unit("fixture", self.data))
        service = unit["Service"]
        self.assertEqual(service["User"], "fixture")
        self.assertEqual(service["ManagedOOMPreference"], "avoid")
        self.assertEqual(service["Restart"], "on-failure")
        self.assertEqual(service["RestartSec"], "5")
        executable = self.data / "terminal/0.1.84/bin/strata"
        executable.parent.mkdir(parents=True)
        executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        executable.chmod(0o755)
        self.env.parent.mkdir(parents=True)
        launch = shlex.split(service["ExecStart"].removeprefix(":"))
        env = {"HOME": str(self.home), "BENCH_STRATA_DATA": str(self.data)}
        configured = (
            'STRATA_PROFILE="example model"\n'
            'STRATA_EXTRA_ARGS=(--host localhost --port 9000 --parallel 2)\n'
        )
        for config in (None, "STRATA_PROFILE=\n", configured):
            with self.subTest(config=config):
                if config is not None:
                    self.env.write_text(config)
                result = sp.run(launch, env=env, text=True, capture_output=True, check=True)
                if config and "example model" in config:
                    self.assertEqual(result.stdout.splitlines(), [
                        "serve", "--host", "localhost", "--port", "9000", "--parallel", "2",
                        "--profile", "example model", "--host", "127.0.0.1", "--port", "8002",
                    ])
                else:
                    self.assertIn("Set STRATA_PROFILE", result.stdout)


class SystemPolicyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.rtw89 = self.root / "etc/modprobe.d/rtw89.conf"
        self.nm = self.root / "etc/NetworkManager/conf.d/90-wifi-powersave-off.conf"
        (self.root / "sys/class/net/wlan0").mkdir(parents=True)
        (self.root / "etc/ufw").mkdir(parents=True)
        (self.root / "etc/ufw/before.rules").write_text("*filter\nCOMMIT\n")
        (self.root / "etc/pacman.conf").write_text("[options]\n#CheckSpace\n")

    def apply_policy(self, **settings):
        config = {"system": True, "router": "192.0.2.1", **settings}
        with (
            patch.dict(os.environ, SUDO_USER="fixture"),
            patch("sys.stdin", io.StringIO(json.dumps(config))),
            patch("system.run"),
            patch("system.pwd.getpwnam") as user,
        ):
            user.return_value.pw_shell = "/usr/bin/zsh"
            system.main(self.root)

    def test_docker_log_driver_merges_and_is_idempotent(self):
        path = self.root / "etc/docker/daemon.json"
        path.parent.mkdir()
        path.write_text('{"storage-driver":"overlay2","log-driver":"json-file"}')
        path.chmod(0o600)
        self.apply_policy()
        self.assertEqual(json.loads(path.read_text()), {
            "storage-driver": "overlay2", "log-driver": "local",
        })
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        before = path.stat()
        self.apply_policy()
        self.assertEqual(path.stat().st_ino, before.st_ino)

    def test_invalid_docker_config_is_not_overwritten(self):
        path = self.root / system.DOCKER
        path.parent.mkdir()
        path.write_text("[1, 2]")
        with self.assertRaisesRegex(SystemExit, "Expected a JSON object"):
            self.apply_policy()
        self.assertEqual(path.read_text(), "[1, 2]")

    def test_optional_settings_reject_invalid_values(self):
        share = {"name": "Media", "path": "/srv/media", "user": "media"}
        for settings, field in (
            ({"media_share": {**share, "name": "[global]"}}, "media_share"),
            ({"media_share": {**share, "path": "/srv/../etc"}}, "media_share"),
            ({"media_share": {**share, "path": "/srv/media\nread only = no"}}, "media_share"),
            ({"media_share": {**share, "user": "-root"}}, "media_share"),
            ({"media_share": {**share, "interface": "lan lo"}}, "media_share"),
            ({"remote_clients": ["client;command"]}, "remote_clients"),
            ({"backup": {"repo": ""}}, "backup"),
            ({"backup": {"repo": "sftp:fixture:/backup", "password_file": "/fixture", "excludes": [1]}}, "backup"),
            ({"backup": {"repo": "sftp:fixture:/backup", "password_file": "/fixture", "schedule": "daily\n[Service]"}}, "backup"),
        ):
            with self.subTest(field=field, settings=settings), self.assertRaisesRegex(SystemExit, field):
                self.apply_policy(**settings)

    def test_media_path_must_be_a_nested_directory(self):
        for folder in ("/", "/srv", "/home", "/etc", "/usr", "/var", "/opt", "/root", "/tmp", "/mnt"):
            with self.subTest(path=folder), self.assertRaisesRegex(SystemExit, "media_share.path"):
                self.apply_policy(media_share={"name": "Media", "path": folder, "user": "media"})

    def test_media_config_and_firewall(self):
        share = {"name": "Media", "path": "/srv/media", "user": "media"}
        settings = {"lan": "10.0.0.0/24", "media_share": share}
        with patch("system.output", return_value='[{"dev":"eth0"}]') as output:
            config = system.samba_config(settings)
        output.assert_called_once_with("ip", "-j", "-4", "route", "show", "default")
        for line in ("interfaces = lo eth0", "hosts allow = 127.0.0.1 10.0.0.0/24",
                     "server min protocol = SMB3_00", "map to guest = Never",
                     "hosts deny = ALL", "smb ports = 445",
                     "[Media]", "path = /srv/media", "valid users = media",
                     "read only = yes", "guest ok = no"):
            self.assertIn(line, config.splitlines())
        self.assertIn("interfaces = lo lan0", system.samba_config({
            **settings, "media_share": {**share, "interface": "lan0"},
        }).splitlines())
        self.assertEqual(system.samba_rules(settings), (
            "ufw allow from 10.0.0.0/24 to any port 445 proto tcp",
            "ufw reject 445/tcp comment 'bench-smb-ipv6'",
        ))

    def test_samba_provision_firewall_and_service_are_idempotent(self):
        share = {"name": "Media", "path": "/srv/media", "user": "media", "interface": "wlan0"}
        config = {"system": True, "router": "192.0.2.1", "lan": "10.0.0.0/24", "media_share": share}
        (self.root / "run/systemd/system").mkdir(parents=True)
        allowed = list(system.ssh_rules(config))
        ssh = ("port 22\nauthenticationmethods publickey\npubkeyauthentication yes\n"
               "passwordauthentication no\nkbdinteractiveauthentication no\npermitrootlogin no")
        answers = {("sshd", "-T"): ssh, ("ufw", "status", "verbose"): "Status: active\nDefault: deny (incoming)",
                   ("findmnt", "-n", "-o", "FSTYPE", "/"): "ext4"}
        installed = False

        def output(*args):
            if args == ("ufw", "show", "added"):
                return "\n".join(allowed)
            if args[:2] == ("systemctl", "show"):
                return "disabled" if args[-1] == "smb.service" and not installed else "enabled"
            return answers[args]

        media = self.root / "srv/media"
        smb = self.root / system.SAMBA
        with (
            patch.dict(os.environ, SUDO_USER="fixture"),
            patch("system.output", side_effect=output),
            patch("system.run") as run,
            patch("system.sp.call", return_value=0),
            patch("system.sp.run") as probe,
            patch("system.shutil.which", return_value="/usr/bin/testparm"),
            patch("system.os.chown") as chown,
            patch("system.grp.getgrnam", return_value=SimpleNamespace(gr_gid=os.getgid(), gr_mem=[])),
            patch("system.pwd.getpwnam") as user,
        ):
            owner = SimpleNamespace(pw_shell="/usr/bin/zsh", pw_uid=os.getuid())
            account = SimpleNamespace(pw_gid=os.getgid())
            user.side_effect = [KeyError("media"), account, owner, owner]
            probe.return_value.returncode = 1
            with patch("sys.stdin", io.StringIO(json.dumps(config))):
                system.main(self.root)
            self.assertIn(call("pacman", "-S", "--needed", "--noconfirm", "samba"), run.call_args_list)
            self.assertIn(call("useradd", "--system", "--no-create-home", "--shell", "/usr/bin/nologin", "media"), run.call_args_list)
            self.assertIn(call(*system.samba_rules(config)[0].split()), run.call_args_list)
            self.assertIn(call(*system.SMB_IPV6), run.call_args_list)
            self.assertIn(call("systemctl", "enable", "--now", "smb.service"), run.call_args_list)
            self.assertTrue(any(c.args[:2] == ("testparm", "-s") for c in run.call_args_list))
            self.assertEqual(media.stat().st_mode & 0o777, 0o750)
            self.assertEqual(smb.stat().st_mode & 0o777, 0o644)
            chown.assert_not_called()
            self.assertFalse(any(c.args[0] == "chattr" for c in run.call_args_list))

            installed = True
            probe.return_value.returncode = 0
            allowed.extend(system.samba_rules(config))
            user.side_effect = lambda name: account if name == "media" else owner
            run.reset_mock()
            before = smb.stat()
            with patch("sys.stdin", io.StringIO(json.dumps(config))):
                system.main(self.root)
            run.assert_not_called()
            self.assertEqual(smb.stat().st_ino, before.st_ino)

            installed = False  # Active but disabled: enabling alone would not load the new config.
            config["media_share"]["name"] = "ReadOnly"
            with patch("sys.stdin", io.StringIO(json.dumps(config))):
                system.main(self.root)
            self.assertIn(call("systemctl", "reload-or-restart", "smb.service"), run.call_args_list)
            self.assertIn("[ReadOnly]", smb.read_text())

    def test_backup_units_are_independent_of_t3_and_idempotent(self):
        settings = {"backup": {"repo": "/backup", "password_file": "/fixture"}}
        with (
            patch("sys.stdin", io.StringIO(json.dumps(settings))),
            patch("sys.argv", ["services.py"]),
            patch("services.Path.home", return_value=self.root),
            patch("services.run") as run,
            patch("services.sp.call", side_effect=lambda argv, **_: int(argv[0] != "systemd-analyze")),
        ):
            services.main()
        units = self.root / ".config/systemd/user"
        service = (units / "bench-backup.service").read_text()
        self.assertIn("Nice=15\nIOSchedulingClass=idle", service)
        self.assertIn("TimeoutStartSec=2h", service)
        self.assertIn(f'ExecStart="{services.HERE / "bin/bench-backup"}" run', service)
        timer = units / "bench-backup.timer"
        self.assertIn("OnCalendar=*-*-* 03:15:00\nPersistent=true\nRandomizedDelaySec=15m", timer.read_text())
        before = timer.stat()
        with patch("services.run") as rerun, patch("services.sp.call", return_value=0):
            services.configure_backup(self.root, settings["backup"], online=True)
        self.assertEqual(timer.stat().st_ino, before.st_ino)
        rerun.assert_not_called()
        if Path("/run/systemd/system").is_dir():
            self.assertIn(call("systemctl", "--user", "enable", "--now", "bench-backup.timer"), run.call_args_list)
        with patch("services.run") as rerun, patch("services.sp.call", return_value=0):
            services.configure_backup(self.root, {**settings["backup"], "schedule": "weekly"}, online=True)
        self.assertIn("OnCalendar=weekly", timer.read_text())
        self.assertEqual(rerun.call_args_list, [
            call("systemctl", "--user", "daemon-reload"),
            call("systemctl", "--user", "restart", "bench-backup.timer"),
        ])

    def test_telemetry_defaults_keep_existing_override(self):
        env = self.root / ".t3/service.env"
        env.parent.mkdir()
        env.write_text("export T3CODE_TELEMETRY_ENABLED=true\n")
        services.configure(self.root)
        self.assertIn("export T3CODE_TELEMETRY_ENABLED=true", env.read_text().splitlines())
        self.assertIn("T3CODE_OTEL_SDK_DISABLED=true", env.read_text().splitlines())
        before = env.stat()
        services.configure(self.root)
        self.assertEqual(env.stat().st_ino, before.st_ino)

    def test_power_profile_validation(self):
        for profile in ("performance", "balanced", "power-saver", None):
            with self.subTest(profile=profile):
                self.apply_policy(power_profile=profile)
        for profile in ("turbo", "", True, 1, [], {}):
            with self.subTest(profile=profile), self.assertRaisesRegex(SystemExit, "Set power_profile"):
                self.apply_policy(power_profile=profile)

    def test_power_profile_only_writes_when_different(self):
        service = "org.freedesktop.UPower.PowerProfiles"
        target = (service, "/org/freedesktop/UPower/PowerProfiles", service, "ActiveProfile")
        for current in ("balanced", "performance"):
            with (
                self.subTest(current=current),
                patch("system.sp.check_output", return_value=f's "{current}"\n') as get,
                patch("system.run") as run,
            ):
                system.apply_power_profile({"power_profile": "performance"})
                get.assert_called_once_with(("busctl", "get-property", *target), text=True, stderr=sp.PIPE)
                if current == "performance":
                    run.assert_not_called()
                else:
                    run.assert_called_once_with("busctl", "set-property", *target, "s", "performance")

    def test_power_profile_skips_unset_and_null(self):
        for settings in ({}, {"power_profile": None}):
            with self.subTest(settings=settings), patch("system.sp.check_output") as get, patch("system.run") as run:
                system.apply_power_profile(settings)
                get.assert_not_called()
                run.assert_not_called()

    def test_power_profile_falls_back_to_legacy_service(self):
        unavailable = sp.CalledProcessError(1, "busctl")
        legacy = "net.hadess.PowerProfiles"
        target = (legacy, "/net/hadess/PowerProfiles", legacy, "ActiveProfile")
        with (
            patch("system.sp.check_output", side_effect=[unavailable, 's "balanced"\n']) as get,
            patch("system.run") as run,
        ):
            system.apply_power_profile({"power_profile": "power-saver"})
        self.assertEqual(get.call_count, 2)
        self.assertEqual(get.call_args.args[0], ("busctl", "get-property", *target))
        run.assert_called_once_with("busctl", "set-property", *target, "s", "power-saver")

    def test_power_profile_reports_unavailable_daemon(self):
        with (
            patch("system.sp.check_output", side_effect=sp.CalledProcessError(1, "busctl")),
            patch("system.run") as run,
            self.assertRaisesRegex(SystemExit, "power-profiles-daemon"),
        ):
            system.apply_power_profile({"power_profile": "performance"})
        run.assert_not_called()

    def test_coredump_limits_and_permissions_are_idempotent(self):
        path = self.root / "etc/systemd/coredump.conf.d/bench.conf"
        previous_umask = os.umask(0o077)
        try:
            self.apply_policy()
        finally:
            os.umask(previous_umask)
        self.assertTrue(path.is_file(), "system policy did not install the coredump drop-in")
        self.assertEqual(path.read_bytes(), b"[Coredump]\nMaxUse=64M\nExternalSizeMax=64M\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o755)
        before = path.stat()
        self.apply_policy()
        after = path.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))

    def test_system_services_are_not_ended_when_memory_runs_out(self):
        self.apply_policy()
        path = self.root / "etc/systemd/system/system.slice.d/10-oomd-per-slice-defaults.conf"
        self.assertTrue(path.is_file(), "system policy did not replace the vendor's system.slice drop-in")
        self.assertEqual(path.read_text(), "[Slice]\nManagedOOMSwap=auto\nManagedOOMMemoryPressure=auto\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_replaced_oom_policy_is_loaded_once(self):
        for changed, reloads in (({system.OOM}, 1), (set(), 0)):
            with (
                self.subTest(changed=changed),
                patch("system.output", return_value="Status: active\nDefault: deny (incoming)"),
                patch("system.run") as run,
                patch("system.sp.call", return_value=0),
            ):
                system.activate({"lan": "192.168.0.0/24"}, changed)
                self.assertEqual(run.mock_calls.count(call("systemctl", "daemon-reload")), reloads)

    def test_rtw89_wifi_policy_writes_exact_config_and_is_idempotent(self):
        for driver in ("sys/module/rtw89_pci", "sys/bus/pci/drivers/rtw89_8922ae"):
            with self.subTest(driver=driver):
                present = self.root / driver
                present.mkdir(parents=True)
                self.apply_policy(wifi_interface="wlan0")
                self.assertTrue(self.rtw89.is_file(), "rtw89 module options were not written")
                self.assertEqual(self.rtw89.read_bytes(), (
                    b"options rtw89_pci disable_aspm_l1=y disable_aspm_l1ss=y disable_clkreq=y\n"
                    b"options rtw89_core disable_ps_mode=y\n"
                ))
                self.assertEqual(self.rtw89.stat().st_mode & 0o777, 0o644)
                original = self.rtw89.stat()
                self.apply_policy(wifi_interface="wlan0")
                current = self.rtw89.stat()
                self.assertEqual((current.st_ino, current.st_mtime_ns),
                                 (original.st_ino, original.st_mtime_ns))
                self.rtw89.chmod(0o600)
                self.apply_policy(wifi_interface="wlan0")
                self.assertEqual(self.rtw89.stat().st_mode & 0o777, 0o644)
                self.rtw89.unlink()
                present.rmdir()

    def test_wifi_policy_skips_rtw89_options_without_driver(self):
        (self.root / "sys/bus/pci/drivers/iwlwifi").mkdir(parents=True)
        self.apply_policy(wifi_interface="wlan0")
        self.assertEqual(self.nm.read_bytes(), b"[connection]\nwifi.powersave = 2\n")
        self.assertFalse(self.rtw89.exists())

    def test_wifi_policy_skips_both_files_when_not_enabled(self):
        (self.root / "sys/module/rtw89_pci").mkdir(parents=True)
        for settings in ({}, {"wifi_interface": ""}):
            with self.subTest(settings=settings):
                self.apply_policy(**settings)
                self.assertFalse(self.nm.exists())
                self.assertFalse(self.rtw89.exists())


if __name__ == "__main__":
    unittest.main()
