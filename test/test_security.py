#!/usr/bin/env python3
"""Export symlink safety, git URL redaction, owner-only recipe files."""
from __future__ import annotations

import importlib.util
import os
import shlex
import stat
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "omarchy-rebuild"


def load_mod():
    loader = SourceFileLoader("omarchy_rebuild", str(CLI))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class SanitizeGitUrl(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_strips_https_userinfo(self):
        s = self.m.sanitize_git_url
        self.assertEqual(
            s("https://ghp_SECRET@github.com/acme/p.git"),
            "https://github.com/acme/p.git",
        )
        self.assertEqual(
            s("https://user:token@github.com/acme/p.git"),
            "https://github.com/acme/p.git",
        )
        self.assertEqual(
            s("https://github.com/acme/p.git"),
            "https://github.com/acme/p.git",
        )

    def test_keeps_scp_and_ssh_user(self):
        s = self.m.sanitize_git_url
        self.assertEqual(s("git@github.com:acme/p.git"), "git@github.com:acme/p.git")
        self.assertEqual(
            s("ssh://git@github.com/acme/p.git"),
            "ssh://git@github.com/acme/p.git",
        )

    def test_drops_ssh_password(self):
        s = self.m.sanitize_git_url
        self.assertEqual(
            s("ssh://git:hunter2@example.com/acme/p.git"),
            "ssh://example.com/acme/p.git",
        )


class ShellQuotedRecipe(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_plugin_url_with_metacharacters_is_one_argument(self):
        url = "https://github.com/acme/p.git;reboot"
        line = self.m.shell_join(["omarchy", "plugin", "add", url])
        self.assertEqual(shlex.split(line), ["omarchy", "plugin", "add", url])
        script = self.m.render_script({"commands": [line], "hostname": "teal"})
        self.assertNotIn("add https://github.com/acme/p.git;reboot", script)
        self.assertIn(line, script)

    def test_scp_url_and_dollar_paren_stay_data(self):
        url = "git@github.com:acme/p.git$(id)"
        line = self.m.shell_join(["omarchy", "plugin", "add", url])
        self.assertEqual(shlex.split(line), ["omarchy", "plugin", "add", url])

    def test_package_names_quoted_in_batch_add(self):
        line = self.m.shell_join(["omarchy", "pkg", "add", "nautilus", "foo;bar"])
        self.assertEqual(
            shlex.split(line),
            ["omarchy", "pkg", "add", "nautilus", "foo;bar"],
        )


class GitRemoteNoRewrite(unittest.TestCase):
    def test_config_get_not_insteadof(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            plugin = home / ".config" / "omarchy" / "plugins" / "acme.demo"
            plugin.mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=plugin, check=True, capture_output=True)
            subprocess.run(
                ["git", "remote", "add", "origin", "https://github.com/acme/demo.git"],
                cwd=plugin,
                check=True,
                capture_output=True,
            )
            gitconfig = home / "gitconfig"
            gitconfig.write_text(
                '[url "https://ghp_SECRET@github.com/"]\n'
                "\tinsteadOf = https://github.com/\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["GIT_CONFIG_GLOBAL"] = str(gitconfig)
            env["GIT_CONFIG_SYSTEM"] = "/dev/null"
            expanded = subprocess.run(
                ["git", "-C", str(plugin), "remote", "get-url", "origin"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            ).stdout.strip()
            self.assertIn("ghp_SECRET", expanded)
            m.HOME = home
            old_global = os.environ.get("GIT_CONFIG_GLOBAL")
            old_system = os.environ.get("GIT_CONFIG_SYSTEM")
            os.environ["GIT_CONFIG_GLOBAL"] = str(gitconfig)
            os.environ["GIT_CONFIG_SYSTEM"] = "/dev/null"
            try:
                got = m.plugin_git_url("acme.demo")
            finally:
                if old_global is None:
                    os.environ.pop("GIT_CONFIG_GLOBAL", None)
                else:
                    os.environ["GIT_CONFIG_GLOBAL"] = old_global
                if old_system is None:
                    os.environ.pop("GIT_CONFIG_SYSTEM", None)
                else:
                    os.environ["GIT_CONFIG_SYSTEM"] = old_system
            self.assertNotIn("ghp_SECRET", got)
            self.assertEqual(got, "https://github.com/acme/demo.git")


class WriteNoFollow(unittest.TestCase):
    def test_replace_does_not_follow_dest_symlink(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw)
            dest = base / "export"
            dest.mkdir()
            victim = base / "victim"
            victim.write_text("KEEP", encoding="utf-8")
            os.chmod(victim, 0o600)
            os.symlink(victim, dest / "manifest.json")
            dirfd = m.open_dir(dest)
            try:
                m.write_in_dir(dirfd, "manifest.json", b"exported\n", 0o600)
            finally:
                os.close(dirfd)
            self.assertEqual(victim.read_text(encoding="utf-8"), "KEEP")
            out = dest / "manifest.json"
            self.assertFalse(out.is_symlink())
            self.assertEqual(out.read_bytes(), b"exported\n")
            mode = stat.S_IMODE(out.stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_write_private_owner_only_dir_and_file(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "priv" / "recipe.json"
            m.write_private(path, '{"ok": true}\n', mode=0o600)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)


class StaleCacheHarden(unittest.TestCase):
    def test_status_hardens_without_scan(self):
        import json

        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            cfg = Path(raw) / "cfg"
            st = Path(raw) / "st"
            cfg.mkdir()
            st.mkdir()
            os.chmod(cfg, 0o755)
            os.chmod(st, 0o755)
            dirty = {
                "ok": True,
                "extra_count": 1,
                "commands": [
                    "omarchy plugin add https://ghp_SECRET@github.com/acme/p.git"
                ],
                "items": [
                    {
                        "kind": "plugin",
                        "command": "omarchy plugin add https://ghp_SECRET@github.com/acme/p.git",
                        "detail": "https://ghp_SECRET@github.com/acme/p.git",
                    }
                ],
            }
            man = cfg / "manifest.json"
            sta = st / "status.json"
            script = cfg / "rebuild.sh"
            man.write_text(json.dumps(dirty), encoding="utf-8")
            sta.write_text(json.dumps(dirty), encoding="utf-8")
            script.write_text(
                "omarchy plugin add https://ghp_SECRET@github.com/acme/p.git\n",
                encoding="utf-8",
            )
            os.chmod(man, 0o644)
            os.chmod(sta, 0o644)
            os.chmod(script, 0o755)
            m.CONFIG_DIR = cfg
            m.STATE_DIR = st
            m.MANIFEST_PATH = man
            m.STATUS_PATH = sta
            m.SCRIPT_PATH = script
            m.USER_CONFIG_PATH = cfg / "config.json"
            m.SYSTEMD_DIR = cfg / "systemd"
            with patch.object(m, "ensure_timer"):
                out = m.cmd_status()
            blob = json.dumps(out)
            self.assertNotIn("ghp_SECRET", blob)
            self.assertNotIn("ghp_SECRET", man.read_text(encoding="utf-8"))
            self.assertNotIn("ghp_SECRET", sta.read_text(encoding="utf-8"))
            self.assertNotIn("ghp_SECRET", script.read_text(encoding="utf-8"))
            self.assertTrue(out.get("cached"))
            self.assertEqual(stat.S_IMODE(cfg.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(st.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(man.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(sta.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(script.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
