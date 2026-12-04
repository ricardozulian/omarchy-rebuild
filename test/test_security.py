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
                        "id": "acme.p",
                        "label": "acme.p",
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


def _point_mod(m, raw: Path):
    cfg = raw / "cfg"
    st = raw / "st"
    cfg.mkdir()
    st.mkdir()
    m.CONFIG_DIR = cfg
    m.STATE_DIR = st
    m.MANIFEST_PATH = cfg / "manifest.json"
    m.STATUS_PATH = st / "status.json"
    m.SCRIPT_PATH = cfg / "rebuild.sh"
    m.USER_CONFIG_PATH = cfg / "config.json"
    m.SYSTEMD_DIR = cfg / "systemd"
    return cfg, st


def _write_legacy_plugin(m, url: str, *, plugin_id: str = "acme.p", enabled: bool = True):
    import json

    dirty = {
        "ok": True,
        "hostname": "teal",
        "extra_count": 1,
        "commands": [f"omarchy plugin add {url}"],
        "items": [
            {
                "kind": "plugin",
                "id": plugin_id,
                "label": plugin_id,
                "detail": url,
                "enabled": enabled,
                "command": f"omarchy plugin add {url}",
            }
        ],
    }
    m.MANIFEST_PATH.write_text(json.dumps(dirty), encoding="utf-8")
    m.STATUS_PATH.write_text(json.dumps(dirty), encoding="utf-8")
    m.SCRIPT_PATH.write_text(
        f"#!/usr/bin/env bash\nomarchy plugin add {url}\n",
        encoding="utf-8",
    )
    os.chmod(m.SCRIPT_PATH, 0o700)


class LegacyCacheRequote(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()
        self.url = "https://github.com/acme/p.git;reboot"

    def _quoted_plugin_line(self, text: str) -> str:
        for line in text.splitlines():
            if line.startswith("omarchy plugin add"):
                argv = shlex.split(line)
                self.assertEqual(argv, ["omarchy", "plugin", "add", self.url])
                return line
        self.fail(f"no plugin add line in:\n{text}")

    def test_copy_quotes_legacy_remote(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            _write_legacy_plugin(self.m, self.url)
            with patch.object(self.m, "ensure_timer"), patch.object(
                self.m.subprocess, "run"
            ) as run:
                run.return_value = subprocess.CompletedProcess(
                    args=["wl-copy"], returncode=0
                )
                rc = self.m.cmd_copy()
            self.assertEqual(rc, 0)
            script = self.m.SCRIPT_PATH.read_text(encoding="utf-8")
            line = self._quoted_plugin_line(script)
            self.assertNotIn(f"add {self.url}", script)
            self.assertIn(line, script)
            copied = run.call_args.kwargs.get("input") or ""
            self._quoted_plugin_line(copied)

    def test_export_quotes_legacy_remote(self):
        with tempfile.TemporaryDirectory() as raw:
            cfg, _st = _point_mod(self.m, Path(raw))
            dest = Path(raw) / "export"
            dest.mkdir()
            self.m.USER_CONFIG_PATH.write_text(
                json_dumps({"export_dir": str(dest)}),
                encoding="utf-8",
            )
            _write_legacy_plugin(self.m, self.url)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            exported = dest / "rebuild.sh"
            self.assertTrue(exported.is_file())
            text = exported.read_text(encoding="utf-8")
            self._quoted_plugin_line(text)
            self.assertNotIn(f"add {self.url}", text)

    def test_copy_rescans_when_plugin_id_missing(self):
        import json

        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            dirty = {
                "ok": True,
                "commands": [f"omarchy plugin add {self.url}"],
                "items": [
                    {
                        "kind": "plugin",
                        "detail": self.url,
                        "command": f"omarchy plugin add {self.url}",
                    }
                ],
            }
            self.m.STATUS_PATH.write_text(json.dumps(dirty), encoding="utf-8")
            self.m.SCRIPT_PATH.write_text(
                f"omarchy plugin add {self.url}\n", encoding="utf-8"
            )

            def fake_scan():
                self.m.write_private(
                    self.m.SCRIPT_PATH,
                    "#!/usr/bin/env bash\necho scanned\n",
                    0o700,
                )
                return {"ok": True, "cached": False}

            with patch.object(self.m, "cmd_scan", side_effect=fake_scan), patch.object(
                self.m.subprocess, "run"
            ) as run:
                run.return_value = subprocess.CompletedProcess(
                    args=["wl-copy"], returncode=0
                )
                self.m.cmd_copy()
            text = self.m.SCRIPT_PATH.read_text(encoding="utf-8")
            self.assertIn("echo scanned", text)
            self.assertNotIn(";reboot", text)


def json_dumps(obj):
    import json

    return json.dumps(obj)


if __name__ == "__main__":
    unittest.main(verbosity=2)
