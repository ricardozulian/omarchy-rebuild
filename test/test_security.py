#!/usr/bin/env python3
"""Export symlink safety, git URL redaction, owner-only recipe files."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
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
    home = raw / "home"
    home.mkdir(parents=True, exist_ok=True)
    cfg = raw / "cfg"
    st = raw / "st"
    cfg.mkdir(parents=True, exist_ok=True)
    st.mkdir(parents=True, exist_ok=True)
    m.HOME = home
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
            subs = [
                p for p in dest.iterdir()
                if p.is_dir() and p.name.startswith("omarchy-rebuild-")
            ]
            self.assertEqual(len(subs), 1)
            exported = subs[0] / "rebuild.sh"
            self.assertTrue(exported.is_file())
            text = exported.read_text(encoding="utf-8")
            self._quoted_plugin_line(text)
            self.assertNotIn(f"add {self.url}", text)

    def test_copy_skips_when_plugin_id_missing(self):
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

            with patch.object(
                self.m, "cmd_scan", side_effect=AssertionError("should not rescan")
            ), patch.object(self.m, "ensure_timer"), patch.object(
                self.m.subprocess, "run"
            ) as run:
                run.return_value = subprocess.CompletedProcess(
                    args=["wl-copy"], returncode=0
                )
                rc = self.m.cmd_copy()
            self.assertEqual(rc, 0)
            text = self.m.SCRIPT_PATH.read_text(encoding="utf-8")
            self.assertNotIn(";reboot", text)
            self.assertNotIn("omarchy plugin add", text)
            self.assertIn("skipped invalid plugin", text)


def json_dumps(obj):
    return json.dumps(obj)


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u0085\u2028\u2029]")

HOSTILE = [
    "\nrm -rf ~",
    "\r\ntouch MARKER",
    "\x1b[201~",
    "\u2028",
    "\x85",
]


def _install_stub_omarchy(tmp: Path) -> Path:
    bindir = tmp / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    stub = bindir / "omarchy"
    stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    os.chmod(stub, 0o755)
    return bindir


def _script_commands(script: str) -> list[str]:
    out: list[str] = []
    for line in script.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s == "set -euo pipefail" or s.startswith("echo "):
            continue
        out.append(s)
    return out


def _assert_safe_script(test: unittest.TestCase, script: str, tmp: Path) -> None:
    for line in script.splitlines():
        test.assertEqual(line.count("\n"), 0)
        if line.startswith("#"):
            test.assertTrue(line.startswith("#"))
    for line in _script_commands(script):
        test.assertTrue(line.startswith("omarchy "), line)
        test.assertNotIn("\n", line)
        test.assertNotIn("\r", line)
    tmp.mkdir(parents=True, exist_ok=True)
    script_path = tmp / "rebuild.sh"
    script_path.write_text(script, encoding="utf-8")
    os.chmod(script_path, 0o700)
    proc = subprocess.run(
        ["bash", "-n", str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    test.assertEqual(proc.returncode, 0, proc.stderr)
    stub = _install_stub_omarchy(tmp)
    env = os.environ.copy()
    env["HOME"] = str(tmp / "home")
    (tmp / "home").mkdir(exist_ok=True)
    env["PATH"] = f"{stub}:/usr/bin:/bin"
    env.pop("OMARCHY_PATH", None)
    marker = tmp / "MARKER"
    if marker.exists():
        marker.unlink()
    ran = subprocess.run(
        ["bash", str(script_path)],
        cwd=str(tmp),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    test.assertEqual(ran.returncode, 0, ran.stderr)
    test.assertFalse(marker.exists(), "stub omarchy run created MARKER")
    test.assertFalse((tmp / "home" / "MARKER").exists())


class CommentInjection(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def _scan_script(self, tmp: Path, **fields) -> str:
        _point_mod(self.m, tmp)
        plugins = fields.get("plugins") or [
            {"id": fields.get("plugin_id", "acme.ok"), "name": "acme", "enabled": False}
        ]
        with patch.object(self.m, "explicit_packages", return_value=[]), patch.object(
            self.m, "foreign_packages", return_value=set()
        ), patch.object(self.m, "installed_set", return_value=set()), patch.object(
            self.m, "iso_packages", return_value=set()
        ), patch.object(
            self.m, "iso_install_dir", return_value=Path("/usr/share/omarchy/install")
        ), patch.object(self.m, "plugin_list", return_value=plugins), patch.object(
            self.m, "plugin_git_url", return_value=""
        ), patch.object(
            self.m, "current_channel", return_value=fields.get("channel", "stable")
        ), patch.object(
            self.m, "current_version", return_value=fields.get("version", "1.0")
        ), patch.object(
            self.m, "current_theme", return_value=fields.get("theme", "tokyo")
        ), patch.object(
            self.m,
            "omarchy_path",
            return_value=Path(fields.get("omarchy_path", "/usr/share/omarchy")),
        ), patch.object(
            self.m.os,
            "uname",
            return_value=SimpleNamespace(nodename=fields.get("hostname", "teal")),
        ), patch.object(self.m, "schedule", return_value=self.m.DEFAULT_SCHEDULE):
            payload = self.m.build_scan()
            if "scanned_at" in fields:
                payload["scanned_at"] = fields["scanned_at"]
            return self.m.render_script(payload)

    def _cache_script(self, tmp: Path, **fields) -> str:
        _point_mod(self.m, tmp)
        payload = {
            "ok": True,
            "hostname": fields.get("hostname", "teal"),
            "scanned_at": fields.get("scanned_at", "now"),
            "omarchy_version": fields.get("version", "1.0"),
            "channel": fields.get("channel", "stable"),
            "omarchy_path": fields.get("omarchy_path", "/tmp/linked"),
            "theme": fields.get("theme", "tokyo"),
            "items": [
                {
                    "kind": "plugin",
                    "id": fields.get("plugin_id", "acme.ok"),
                    "detail": "no git remote",
                    "enabled": False,
                }
            ],
            "commands": [],
        }
        with patch.object(
            self.m, "current_channel", return_value=fields.get("channel", "stable")
        ), patch.object(
            self.m, "current_version", return_value=fields.get("version", "1.0")
        ), patch.object(
            self.m, "current_theme", return_value=fields.get("theme", "tokyo")
        ), patch.object(
            self.m,
            "omarchy_path",
            return_value=Path(fields.get("omarchy_path", "/tmp/linked")),
        ), patch.object(
            self.m.os,
            "uname",
            return_value=SimpleNamespace(nodename=fields.get("hostname", "teal")),
        ):
            rebuilt = self.m.rebuild_recipe(payload)
            self.assertIsNotNone(rebuilt)
            return self.m.render_script(rebuilt)

    def test_hostile_metadata_fresh_and_cache(self):
        keys = ("hostname", "scanned_at", "version", "channel", "omarchy_path", "theme", "plugin_id")
        for needle in HOSTILE:
            for key in keys:
                with self.subTest(key=key, needle=repr(needle)), tempfile.TemporaryDirectory() as raw:
                    tmp = Path(raw)
                    value = f"ok{needle}x"
                    fields = {key: value}
                    if key == "omarchy_path":
                        fields[key] = f"/tmp/omarchy{needle}checkout"
                    fresh = self._scan_script(tmp / "fresh", **fields)
                    cached = self._cache_script(tmp / "cache", **fields)
                    for script in (fresh, cached):
                        for line in script.splitlines():
                            if line.startswith("#"):
                                self.assertEqual(line, "#" if line == "#" else line)
                                self.assertFalse(_CONTROL.search(line[1:]))
                        _assert_safe_script(self, script, tmp / "run")
                        for cmd in _script_commands(script):
                            self.assertTrue(cmd.startswith("omarchy "))


class ArgumentInjection(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def _both_paths(self, tmp: Path, *, packages=None, theme="", channel="", plugin_id=""):
        _point_mod(self.m, tmp)
        plugins = []
        if plugin_id:
            plugins = [{"id": plugin_id, "name": plugin_id, "enabled": True}]
        with patch.object(
            self.m, "explicit_packages", return_value=packages or []
        ), patch.object(self.m, "foreign_packages", return_value=set()), patch.object(
            self.m, "installed_set", return_value=set(packages or [])
        ), patch.object(self.m, "iso_packages", return_value=set()), patch.object(
            self.m, "iso_install_dir", return_value=Path("/usr/share/omarchy/install")
        ), patch.object(self.m, "plugin_list", return_value=plugins), patch.object(
            self.m, "plugin_git_url", return_value="https://github.com/acme/p.git"
        ), patch.object(self.m, "current_channel", return_value=channel or "unknown"), patch.object(
            self.m, "current_version", return_value="1"
        ), patch.object(self.m, "current_theme", return_value=theme), patch.object(
            self.m, "omarchy_path", return_value=Path("/usr/share/omarchy")
        ), patch.object(self.m, "schedule", return_value=self.m.DEFAULT_SCHEDULE), patch.object(
            self.m.os, "uname", return_value=SimpleNamespace(nodename="teal")
        ):
            fresh = self.m.render_script(self.m.build_scan())
        items = []
        if channel:
            items.append({"kind": "channel", "detail": channel})
        if theme:
            items.append({"kind": "theme", "detail": theme})
        if packages:
            items.append({"kind": "package", "id": packages[0], "origin": "repo"})
        if plugin_id:
            items.append(
                {
                    "kind": "plugin",
                    "id": plugin_id,
                    "detail": "https://github.com/acme/p.git",
                    "enabled": True,
                }
            )
        rebuilt = self.m.rebuild_recipe({"items": items, "commands": ["should-ignore"]})
        cached = self.m.render_script(rebuilt)
        return fresh, cached

    def test_leading_dash_and_traversal_produce_no_command(self):
        cases = [
            {"packages": ["-Syu"]},
            {"theme": "--help"},
            {"plugin_id": "-f"},
            {"plugin_id": "../x"},
            {"channel": "-x"},
        ]
        for fields in cases:
            with self.subTest(**fields), tempfile.TemporaryDirectory() as raw:
                fresh, cached = self._both_paths(Path(raw), **fields)
                for script in (fresh, cached):
                    cmds = _script_commands(script)
                    self.assertEqual(cmds, [], script)
                    self.assertNotIn("-Syu", "\n".join(cmds))
                    self.assertNotIn("--help", "\n".join(cmds))


class RemoteAllowlist(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_rejects_helpers_and_file_and_bad_port(self):
        s = self.m.sanitize_git_url
        self.assertEqual(s("--upload-pack=x"), "")
        self.assertEqual(s("-oProxyCommand=x"), "")
        self.assertEqual(s("ext::sh -c id"), "")
        self.assertEqual(s("file:///etc/passwd"), "")
        try:
            got = s("https://h:abc/x")
        except Exception as exc:  # pragma: no cover
            self.fail(f"sanitize_git_url raised {exc}")
        self.assertEqual(got, "")

    def test_strips_query_and_fragment(self):
        self.assertEqual(
            self.m.sanitize_git_url("https://h/r.git?token=S#f"),
            "https://h/r.git",
        )

    def test_valid_remotes_round_trip(self):
        s = self.m.sanitize_git_url
        self.assertEqual(s("https://github.com/acme/p.git"), "https://github.com/acme/p.git")
        self.assertEqual(
            s("ssh://git@github.com/acme/p.git"),
            "ssh://git@github.com/acme/p.git",
        )
        self.assertEqual(s("git@github.com:acme/p.git"), "git@github.com:acme/p.git")


class PluginIdTraversal(unittest.TestCase):
    def test_id_never_reads_outside_plugins_dir(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw) / "home"
            plugins = home / ".config" / "omarchy" / "plugins"
            plugins.mkdir(parents=True)
            victim = Path(raw) / "victim"
            victim.mkdir()
            (victim / ".git").mkdir()
            subprocess.run(["git", "init"], cwd=victim, check=True, capture_output=True)
            subprocess.run(
                ["git", "remote", "add", "origin", "https://github.com/acme/victim.git"],
                cwd=victim,
                check=True,
                capture_output=True,
            )
            m.HOME = home
            self.assertEqual(m.plugin_git_url("../../victim"), "")
            self.assertEqual(m.plugin_git_url(".."), "")
            self.assertEqual(m.plugin_git_url("foo/bar"), "")
            link = plugins / "evil"
            link.symlink_to(victim)
            self.assertEqual(m.plugin_git_url("evil"), "")


class UnitInjection(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_omarchy_path_newline_omitted(self):
        evil = Path("/tmp/omarchy\nExecStartPre=/usr/bin/true")
        with patch.object(self.m, "omarchy_path", return_value=evil):
            text = self.m.service_unit_text()
        self.assertNotIn("ExecStartPre", text)
        self.assertNotIn("OMARCHY_PATH=", text)
        self.assertIn("NoNewPrivileges=yes", text)
        self.assertIn("PrivateTmp=yes", text)
        self.assertIn("LockPersonality=yes", text)
        self.assertIn("RestrictSUIDSGID=yes", text)

    def test_omarchy_path_spaces_quotes_percent(self):
        p = Path('/tmp/oma "x"%y')
        with patch.object(self.m, "omarchy_path", return_value=p), patch.object(
            self.m, "PACKAGED_OMARCHY", Path("/usr/share/omarchy")
        ):
            text = self.m.service_unit_text()
        self.assertIn('Environment="OMARCHY_PATH=', text)
        self.assertIn('\\"', text)
        self.assertIn("%%y", text)
        self.assertNotIn("\nExecStartPre", text)
        self.assertIn("/usr/local/bin:/usr/bin:/bin", text)

    def test_plugin_cli_space(self):
        self.m.PLUGIN_CLI = Path("/tmp/my plugin/omarchy-rebuild")
        text = self.m.service_unit_text()
        exec_lines = [ln for ln in text.splitlines() if ln.startswith("ExecStart=")]
        self.assertEqual(
            exec_lines,
            ['ExecStart="/tmp/my plugin/omarchy-rebuild" scan --json'],
        )

    def test_schedule_backslash_and_percent(self):
        with patch.object(self.m, "load_user_config", return_value={"schedule": "daily\\"}):
            self.assertEqual(self.m.schedule(), self.m.DEFAULT_SCHEDULE)
            text = self.m.timer_unit_text()
            self.assertIn(f"OnCalendar={self.m.DEFAULT_SCHEDULE}", text)
            self.assertNotIn("daily\\", text)
        with patch.object(self.m, "load_user_config", return_value={"schedule": "%h"}):
            self.assertEqual(self.m.schedule(), self.m.DEFAULT_SCHEDULE)
            text = self.m.timer_unit_text()
            self.assertNotIn("%h", text)
            self.assertIn(f"OnCalendar={self.m.DEFAULT_SCHEDULE}", text)


class CacheValidation(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_non_string_types_are_skipped(self):
        rebuilt = self.m.rebuild_recipe(
            {
                "items": [
                    {"kind": "package", "id": 1, "origin": "repo"},
                    {"kind": "theme", "detail": ["x"]},
                    {"kind": "channel", "detail": {"x": 1}},
                    "not-a-dict",
                ]
            }
        )
        self.assertIsNotNone(rebuilt)
        cmds = rebuilt["commands"]
        self.assertTrue(all(isinstance(c, str) and c.startswith("#") for c in cmds))
        self.assertFalse(any(c.startswith("omarchy ") for c in cmds))

    def test_deeply_nested_json_does_not_crash(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            blob = "{}"
            for _ in range(4000):
                blob = '{"a":' + blob + "}"
            self.m.STATUS_PATH.write_text(blob, encoding="utf-8")
            try:
                got = self.m.load_status()
            except RecursionError:
                self.fail("load_status raised RecursionError")
            self.assertTrue(got is None or isinstance(got, dict))

    def test_oversized_file_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            self.m.STATUS_PATH.write_bytes(b"{" + b"a" * (5 * 1024 * 1024) + b"}")
            self.assertIsNone(self.m.load_status())
            self.m.USER_CONFIG_PATH.write_bytes(b"{" + b"a" * (5 * 1024 * 1024) + b"}")
            self.assertEqual(self.m.load_user_config(), {})


def _systemctl_mutators(calls: list[list[str]]) -> list[list[str]]:
    out = []
    for cmd in calls:
        if not cmd or cmd[0] != "systemctl":
            continue
        if any(part in ("enable", "disable", "daemon-reload", "start", "stop") for part in cmd):
            out.append(cmd)
    return out


def _unit_files(m) -> list[Path]:
    found = []
    for name in (m.TIMER_UNIT, m.SERVICE_UNIT):
        path = m.SYSTEMD_DIR / name
        if path.exists() or path.is_symlink():
            found.append(path)
    return found


class StatusPoll(unittest.TestCase):
    def test_second_status_makes_no_enable_call(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(m, Path(raw))
            payload = {"ok": True, "items": [], "commands": []}
            m.STATUS_PATH.write_text(json.dumps(payload), encoding="utf-8")
            m.MANIFEST_PATH.write_text(json.dumps(payload), encoding="utf-8")
            m.SCRIPT_PATH.write_text("#!/usr/bin/env bash\nset -euo pipefail\n", encoding="utf-8")
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                class R:
                    returncode = 1
                    stdout = b"disabled\n"
                    stderr = b""

                return R()

            with patch.object(m.subprocess, "run", side_effect=fake_run), patch.object(
                m, "current_channel", return_value="stable"
            ), patch.object(m, "current_version", return_value="1"), patch.object(
                m, "current_theme", return_value="tokyo"
            ), patch.object(m, "omarchy_path", return_value=Path("/usr/share/omarchy")):
                first = m.cmd_status()
                self.assertEqual(_systemctl_mutators(calls), [])
                self.assertEqual(_unit_files(m), [])
                self.assertIn("timer_enabled", first)
                n = len(calls)
                second = m.cmd_status()
                self.assertEqual(_systemctl_mutators(calls[n:]), [])
                self.assertEqual(_unit_files(m), [])
                self.assertIn("timer_enabled", second)

    def test_status_without_cache_falls_back_to_scan_without_units(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(m, Path(raw))
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                text = bool(kwargs.get("text"))
                class R:
                    returncode = 1
                    stdout = "" if text else b""
                    stderr = "" if text else b""

                return R()

            with patch.object(m.subprocess, "run", side_effect=fake_run), patch.object(
                m, "explicit_packages", return_value=[]
            ), patch.object(m, "foreign_packages", return_value=set()), patch.object(
                m, "installed_set", return_value=set()
            ), patch.object(m, "iso_packages", return_value=set()), patch.object(
                m, "iso_install_dir", return_value=Path("/usr/share/omarchy/install")
            ), patch.object(m, "plugin_list", return_value=[]), patch.object(
                m, "current_channel", return_value="stable"
            ), patch.object(m, "current_version", return_value="1"), patch.object(
                m, "current_theme", return_value="tokyo"
            ), patch.object(m, "omarchy_path", return_value=Path("/usr/share/omarchy")):
                out = m.cmd_status()
            self.assertTrue(out.get("ok"))
            self.assertFalse(out.get("cached"))
            self.assertEqual(_systemctl_mutators(calls), [])
            self.assertEqual(_unit_files(m), [])
            self.assertFalse(m.SYSTEMD_DIR.exists())

    def test_scan_makes_no_unit_writes_or_enable_calls(self):
        m = load_mod()
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(m, Path(raw))
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                text = bool(kwargs.get("text"))
                class R:
                    returncode = 1
                    stdout = "" if text else b""
                    stderr = "" if text else b""

                return R()

            with patch.object(m.subprocess, "run", side_effect=fake_run), patch.object(
                m, "explicit_packages", return_value=[]
            ), patch.object(m, "foreign_packages", return_value=set()), patch.object(
                m, "installed_set", return_value=set()
            ), patch.object(m, "iso_packages", return_value=set()), patch.object(
                m, "iso_install_dir", return_value=Path("/usr/share/omarchy/install")
            ), patch.object(m, "plugin_list", return_value=[]), patch.object(
                m, "current_channel", return_value="stable"
            ), patch.object(m, "current_version", return_value="1"), patch.object(
                m, "current_theme", return_value="tokyo"
            ), patch.object(m, "omarchy_path", return_value=Path("/usr/share/omarchy")):
                out = m.cmd_scan()
            self.assertTrue(out.get("ok"))
            self.assertEqual(_systemctl_mutators(calls), [])
            self.assertEqual(_unit_files(m), [])
            self.assertFalse((m.SYSTEMD_DIR / m.TIMER_UNIT).exists())
            self.assertFalse((m.SYSTEMD_DIR / m.SERVICE_UNIT).exists())


class TimerLifecycle(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_install_writes_and_enables(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                class R:
                    returncode = 0
                    stdout = b""
                    stderr = b""

                return R()

            with patch.object(self.m.subprocess, "run", side_effect=fake_run):
                rc = self.m.cmd_install()
            self.assertEqual(rc, 0)
            self.assertTrue((self.m.SYSTEMD_DIR / self.m.TIMER_UNIT).is_file())
            self.assertTrue((self.m.SYSTEMD_DIR / self.m.SERVICE_UNIT).is_file())
            self.assertTrue(
                any(c[:3] == ["systemctl", "--user", "daemon-reload"] for c in calls)
            )
            self.assertTrue(
                any(c[:4] == ["systemctl", "--user", "enable", "--now"] for c in calls)
            )

    def test_uninstall_disables_removes_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            self.m.SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
            (self.m.SYSTEMD_DIR / self.m.TIMER_UNIT).write_text("timer\n", encoding="utf-8")
            (self.m.SYSTEMD_DIR / self.m.SERVICE_UNIT).write_text("service\n", encoding="utf-8")
            calls: list[list[str]] = []

            def fake_systemctl(*args: str):
                calls.append(["systemctl", "--user", *args])
                class R:
                    returncode = 0
                    stdout = b""
                    stderr = b""

                return R()

            with patch.object(self.m, "_systemctl", side_effect=fake_systemctl):
                rc = self.m.cmd_uninstall()
                self.assertEqual(rc, 0)
                self.assertFalse((self.m.SYSTEMD_DIR / self.m.TIMER_UNIT).exists())
                self.assertFalse((self.m.SYSTEMD_DIR / self.m.SERVICE_UNIT).exists())
                self.assertTrue(
                    any(c[:4] == ["systemctl", "--user", "disable", "--now"] for c in calls)
                )
                self.assertTrue(
                    any(c[:3] == ["systemctl", "--user", "daemon-reload"] for c in calls)
                )
                n = len(calls)
                rc2 = self.m.cmd_uninstall()
            self.assertEqual(rc2, 0)
            self.assertFalse((self.m.SYSTEMD_DIR / self.m.TIMER_UNIT).exists())
            self.assertFalse((self.m.SYSTEMD_DIR / self.m.SERVICE_UNIT).exists())
            self.assertTrue(
                any(c[:4] == ["systemctl", "--user", "disable", "--now"] for c in calls[n:])
            )

    def test_timer_status_is_read_only(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            self.m.SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
            timer = self.m.SYSTEMD_DIR / self.m.TIMER_UNIT
            service = self.m.SYSTEMD_DIR / self.m.SERVICE_UNIT
            timer.write_text("keep-timer\n", encoding="utf-8")
            service.write_text("keep-service\n", encoding="utf-8")
            before = {
                timer: timer.read_text(encoding="utf-8"),
                service: service.read_text(encoding="utf-8"),
            }
            calls: list[list[str]] = []

            def fake_systemctl(*args: str):
                calls.append(["systemctl", "--user", *args])
                class R:
                    returncode = 0 if args[:1] == ("is-enabled",) else 1
                    stdout = b"enabled\n"
                    stderr = b""

                return R()

            with patch.object(self.m, "_systemctl", side_effect=fake_systemctl):
                self.assertTrue(self.m.timer_is_enabled())
                rc = self.m.cmd_timer_status(False)
            self.assertEqual(rc, 0)
            self.assertEqual(timer.read_text(encoding="utf-8"), before[timer])
            self.assertEqual(service.read_text(encoding="utf-8"), before[service])
            self.assertEqual(_systemctl_mutators(calls), [])
            self.assertTrue(all(c[2] == "is-enabled" for c in calls))

            def fake_disabled(*args: str):
                calls.append(["systemctl", "--user", *args])
                class R:
                    returncode = 1
                    stdout = b"disabled\n"
                    stderr = b""

                return R()

            calls.clear()
            with patch.object(self.m, "_systemctl", side_effect=fake_disabled):
                self.assertFalse(self.m.timer_is_enabled())
            self.assertEqual(_systemctl_mutators(calls), [])
            self.assertEqual(timer.read_text(encoding="utf-8"), "keep-timer\n")

            with patch.object(self.m, "_systemctl", return_value=None):
                self.assertFalse(self.m.timer_is_enabled())


class ExportDirValidation(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_relative_path_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            self.m.USER_CONFIG_PATH.write_text(
                json.dumps({"export_dir": "relative/out"}), encoding="utf-8"
            )
            payload = {"ok": True, "items": [], "commands": []}
            self.m.STATUS_PATH.write_text(json.dumps(payload), encoding="utf-8")
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)

    def test_control_chars_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            self.m.USER_CONFIG_PATH.write_text(
                json.dumps({"export_dir": "/tmp/ex\nport"}), encoding="utf-8"
            )
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)

    def test_world_writable_without_sticky_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            dest = Path(raw) / "export"
            dest.mkdir()
            os.chmod(dest, 0o777)
            self.m.USER_CONFIG_PATH.write_text(
                json.dumps({"export_dir": str(dest)}), encoding="utf-8"
            )
            payload = {"ok": True, "items": [], "commands": []}
            self.m.STATUS_PATH.write_text(json.dumps(payload), encoding="utf-8")
            self.m.MANIFEST_PATH.write_text(json.dumps(payload), encoding="utf-8")
            self.m.SCRIPT_PATH.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertFalse((dest / "rebuild.sh").exists())


def _seed_recipe(m):
    payload = {"ok": True, "items": [], "commands": []}
    m.STATUS_PATH.write_text(json.dumps(payload), encoding="utf-8")
    m.MANIFEST_PATH.write_text(json.dumps(payload), encoding="utf-8")
    m.SCRIPT_PATH.write_text("#!/usr/bin/env bash\nset -euo pipefail\n", encoding="utf-8")


def _export_subs(dest: Path) -> list[Path]:
    if not dest.is_dir():
        return []
    return [
        p for p in dest.iterdir()
        if p.name.startswith("omarchy-rebuild-")
    ]


class ExportDirPrivacy(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def _setup(self, raw: Path):
        _point_mod(self.m, raw)
        dest = raw / "export"
        dest.mkdir()
        self.m.USER_CONFIG_PATH.write_text(
            json.dumps({"export_dir": str(dest)}), encoding="utf-8"
        )
        _seed_recipe(self.m)
        return dest

    def test_group_writable_parent_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o775)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertEqual(_export_subs(dest), [])
            self.assertFalse((dest / "rebuild.sh").exists())
            self.assertFalse((dest / "README.txt").exists())

    def test_world_writable_without_sticky_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o777)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertEqual(_export_subs(dest), [])

    def test_sticky_world_writable_writes_private_subdir(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o1777)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            subs = _export_subs(dest)
            self.assertEqual(len(subs), 1)
            sub = subs[0]
            self.assertTrue(sub.is_dir())
            self.assertFalse(sub.is_symlink())
            self.assertEqual(stat.S_IMODE(sub.stat().st_mode), 0o700)
            self.assertEqual(sub.stat().st_uid, os.getuid())
            script = sub / "rebuild.sh"
            readme = sub / "README.txt"
            self.assertEqual(stat.S_IMODE(script.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(readme.stat().st_mode), 0o600)
            self.assertEqual(script.stat().st_uid, os.getuid())
            self.assertEqual(readme.stat().st_uid, os.getuid())
            text = readme.read_text(encoding="utf-8")
            self.assertIn("ls -ld", text)
            self.assertIn(shlex.quote(str(script.resolve())), text)
            self.assertIn(shlex.quote(str(sub.resolve())), text)

    def test_parent_owned_by_other_uid_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o755)
            real_fstat = self.m.os.fstat
            dest_st = os.stat(dest)

            def fake_fstat(fd):
                st = real_fstat(fd)
                if st.st_dev == dest_st.st_dev and st.st_ino == dest_st.st_ino:
                    seq = list(st)
                    seq[4] = st.st_uid + 1
                    return os.stat_result(seq)
                return st

            with patch.object(self.m.os, "fstat", side_effect=fake_fstat), patch.object(
                self.m, "ensure_timer"
            ):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertEqual(_export_subs(dest), [])
            self.assertFalse((dest / "rebuild.sh").exists())

    def test_owner_modes_on_private_subdir(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o755)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            sub = _export_subs(dest)[0]
            self.assertEqual(stat.S_IMODE(sub.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((sub / "rebuild.sh").stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((sub / "README.txt").stat().st_mode), 0o600)
            self.assertEqual(sub.stat().st_uid, os.getuid())

    def test_preexisting_symlink_not_followed_or_reused(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o755)
            name = "omarchy-rebuild-fixed"
            victim = Path(raw) / "victim"
            victim.mkdir()
            (victim / "rebuild.sh").write_text("KEEP", encoding="utf-8")
            os.symlink(victim, dest / name)
            with patch.object(self.m, "_export_subdir_name", return_value=name), patch.object(
                self.m, "ensure_timer"
            ):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertTrue((dest / name).is_symlink())
            self.assertEqual((victim / "rebuild.sh").read_text(encoding="utf-8"), "KEEP")
            self.assertFalse((dest / "rebuild.sh").exists())

    def test_preexisting_dir_not_reused(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o755)
            name = "omarchy-rebuild-fixed"
            existing = dest / name
            existing.mkdir(mode=0o700)
            (existing / "rebuild.sh").write_text("OLD", encoding="utf-8")
            with patch.object(self.m, "_export_subdir_name", return_value=name), patch.object(
                self.m, "ensure_timer"
            ):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 1)
            self.assertEqual((existing / "rebuild.sh").read_text(encoding="utf-8"), "OLD")
            self.assertFalse((existing / "README.txt").exists())

    def test_readme_references_private_subdir(self):
        with tempfile.TemporaryDirectory() as raw:
            dest = self._setup(Path(raw))
            os.chmod(dest, 0o755)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            sub = _export_subs(dest)[0]
            script = sub / "rebuild.sh"
            text = (sub / "README.txt").read_text(encoding="utf-8")
            script_line = next(ln for ln in text.splitlines() if ln.startswith("Script: "))
            advertised = script_line.split(" ", 1)[1]
            self.assertTrue(advertised.startswith("/"))
            st_adv = os.lstat(advertised)
            st_real = script.stat()
            self.assertEqual((st_adv.st_dev, st_adv.st_ino), (st_real.st_dev, st_real.st_ino))
            self.assertIn(f"ls -ld {shlex.quote(str(sub.resolve()))}", text)
            self.assertIn(shlex.quote(str(script.resolve())), text)
            self.assertNotEqual(sub, dest)

    def test_readme_quotes_paths_with_spaces(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            dest = Path(raw) / "export dir"
            dest.mkdir()
            os.chmod(dest, 0o755)
            self.m.USER_CONFIG_PATH.write_text(
                json.dumps({"export_dir": str(dest)}), encoding="utf-8"
            )
            _seed_recipe(self.m)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            sub = _export_subs(dest)[0]
            script = (sub / "rebuild.sh").resolve()
            text = (sub / "README.txt").read_text(encoding="utf-8")
            ls_line = next(ln for ln in text.splitlines() if "ls -ld" in ln)
            self.assertIn(shlex.quote(str(script)), ls_line)
            self.assertIn(shlex.quote(str(sub.resolve())), ls_line)
            self.assertNotIn(f"ls -ld {sub}", ls_line.replace(shlex.quote(str(sub.resolve())), ""))

    def test_symlink_parent_advertises_target_inode(self):
        with tempfile.TemporaryDirectory() as raw:
            _point_mod(self.m, Path(raw))
            real = Path(raw) / "real-export"
            real.mkdir()
            os.chmod(real, 0o755)
            link = Path(raw) / "link-export"
            os.symlink(real, link)
            self.m.USER_CONFIG_PATH.write_text(
                json.dumps({"export_dir": str(link)}), encoding="utf-8"
            )
            _seed_recipe(self.m)
            with patch.object(self.m, "ensure_timer"):
                rc = self.m.cmd_export()
            self.assertEqual(rc, 0)
            subs = _export_subs(real)
            self.assertEqual(len(subs), 1)
            sub = subs[0]
            script = sub / "rebuild.sh"
            text = (sub / "README.txt").read_text(encoding="utf-8")
            dir_line = next(ln for ln in text.splitlines() if ln.startswith("Recipe directory: "))
            advertised_dir = dir_line.split(": ", 1)[1]
            self.assertFalse(os.path.islink(advertised_dir))
            st_adv = os.lstat(advertised_dir)
            st_real = sub.stat()
            self.assertEqual((st_adv.st_dev, st_adv.st_ino), (st_real.st_dev, st_real.st_ino))
            ls_line = next(ln for ln in text.splitlines() if "ls -ld" in ln)
            self.assertIn(shlex.quote(advertised_dir), ls_line)
            self.assertIn(shlex.quote(str(script.resolve())), ls_line)


def _run_exported(script: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(script)],
        capture_output=True,
        text=True,
        check=False,
    )


class ExportRuntimeCheck(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def _export(self, raw: Path) -> tuple[Path, Path, Path]:
        _point_mod(self.m, raw)
        dest = raw / "export"
        dest.mkdir()
        os.chmod(dest, 0o755)
        self.m.USER_CONFIG_PATH.write_text(
            json.dumps({"export_dir": str(dest)}), encoding="utf-8"
        )
        _seed_recipe(self.m)
        with patch.object(self.m, "ensure_timer"):
            rc = self.m.cmd_export()
        self.assertEqual(rc, 0)
        sub = _export_subs(dest)[0]
        script = sub / "rebuild.sh"
        self.assertTrue(script.is_file())
        return dest, sub, script

    def test_untouched_export_runs(self):
        with tempfile.TemporaryDirectory() as raw:
            _dest, _sub, script = self._export(Path(raw))
            syn = subprocess.run(
                ["bash", "-n", str(script)], capture_output=True, text=True
            )
            self.assertEqual(syn.returncode, 0, syn.stderr)
            ran = _run_exported(script)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertIn("Nothing extra to install", ran.stdout)

    def test_refuses_when_ancestor_is_symlink(self):
        with tempfile.TemporaryDirectory() as raw:
            dest, _sub, script = self._export(Path(raw))
            advertised = str(script.resolve())
            moved = dest.parent / "export.real"
            dest.rename(moved)
            os.symlink(moved, dest)
            ran = _run_exported(Path(advertised))
            self.assertNotEqual(ran.returncode, 0)
            self.assertIn("refused to run", ran.stderr)

    def test_refuses_when_ancestor_is_group_writable(self):
        with tempfile.TemporaryDirectory() as raw:
            dest, _sub, script = self._export(Path(raw))
            os.chmod(dest, 0o775)
            ran = _run_exported(script)
            self.assertNotEqual(ran.returncode, 0)
            self.assertIn("refused to run", ran.stderr)
            self.assertIn("writable", ran.stderr)

    def test_refuses_when_script_is_moved(self):
        with tempfile.TemporaryDirectory() as raw:
            _dest, _sub, script = self._export(Path(raw))
            other = Path(raw) / "elsewhere"
            other.mkdir()
            moved = other / "rebuild.sh"
            os.rename(script, moved)
            os.chmod(moved, 0o700)
            ran = _run_exported(moved)
            self.assertNotEqual(ran.returncode, 0)
            self.assertIn("refused to run", ran.stderr)

    def test_readme_mentions_runtime_checks(self):
        with tempfile.TemporaryDirectory() as raw:
            _dest, sub, _script = self._export(Path(raw))
            text = (sub / "README.txt").read_text(encoding="utf-8")
            self.assertIn("checks that it is still at this path", text)
            self.assertIn("ls -ld", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
