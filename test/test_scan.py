#!/usr/bin/env python3
"""ISO baseline is the live channel; package rows carry real metadata."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "omarchy-rebuild"


def load_mod():
    loader = SourceFileLoader("omarchy_rebuild_scan", str(CLI))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class IsoPackagesLiveChannel(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_live_tree_wins_over_packaged_iso(self):
        with tempfile.TemporaryDirectory() as raw:
            live = Path(raw) / "live"
            pkgd = Path(raw) / "pkg"
            (live / "install").mkdir(parents=True)
            (pkgd / "install").mkdir(parents=True)
            (live / "install" / "omarchy-base.packages").write_text(
                "folio\nfoot\n", encoding="utf-8"
            )
            (pkgd / "install" / "omarchy-base.packages").write_text(
                "nautilus\nnautilus-python\nsushi\nfoot\n", encoding="utf-8"
            )
            with patch.object(self.m, "omarchy_path", return_value=live), patch.object(
                self.m, "PACKAGED_OMARCHY", pkgd
            ):
                names = self.m.iso_packages()
            self.assertIn("folio", names)
            self.assertIn("foot", names)
            self.assertNotIn("nautilus", names)
            self.assertNotIn("sushi", names)

    def test_falls_back_to_packaged_when_live_has_no_lists(self):
        with tempfile.TemporaryDirectory() as raw:
            live = Path(raw) / "live"
            pkgd = Path(raw) / "pkg"
            (live / "install").mkdir(parents=True)
            (pkgd / "install").mkdir(parents=True)
            (pkgd / "install" / "omarchy-base.packages").write_text(
                "nautilus\n", encoding="utf-8"
            )
            with patch.object(self.m, "omarchy_path", return_value=live), patch.object(
                self.m, "PACKAGED_OMARCHY", pkgd
            ):
                names = self.m.iso_packages()
            self.assertEqual(names, {"nautilus"})


class PackageDetail(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_description_origin_version(self):
        self.assertEqual(
            self.m.format_package_detail("repo", "51.1-1", "Default file manager for GNOME"),
            "Default file manager for GNOME · Arch 51.1-1",
        )
        self.assertEqual(
            self.m.format_package_detail("aur", "13.1.2.11-1", "Veeam Agent for Linux"),
            "Veeam Agent for Linux · AUR/local 13.1.2.11-1",
        )

    def test_never_says_extra_package(self):
        self.assertEqual(self.m.format_package_detail("repo", "1-1", ""), "Arch 1-1")
        self.assertNotIn("extra package", self.m.format_package_detail("repo", "", ""))
        self.assertNotIn("AUR or local package", self.m.format_package_detail("aur", "", ""))

    def test_clips_long_description(self):
        long = "word " * 80
        out = self.m.format_package_detail("repo", "1-1", long)
        self.assertLessEqual(len(out), self.m.DESC_MAX + 40)
        self.assertIn("...", out)

    def test_parse_qi(self):
        text = (
            "Name            : nautilus\n"
            "Version         : 51.1-1\n"
            "Description     : Default file manager for GNOME\n"
            "Architecture    : x86_64\n"
            "Name            : sushi\n"
            "Version         : 51.2-1\n"
            "Description     : A quick previewer\n"
            "                 for Nautilus\n"
        )
        rec = self.m._parse_qi(text)
        self.assertEqual(rec["nautilus"]["version"], "51.1-1")
        self.assertEqual(rec["nautilus"]["description"], "Default file manager for GNOME")
        self.assertEqual(rec["sushi"]["description"], "A quick previewer for Nautilus")


class DailyTimer(unittest.TestCase):
    def setUp(self):
        self.m = load_mod()

    def test_default_is_0400(self):
        self.assertEqual(self.m.DEFAULT_SCHEDULE, "*-*-* 04:00:00")
        self.assertIn("OnCalendar=*-*-* 04:00:00", self.m.timer_unit_text())
        self.assertIn("Persistent=true", self.m.timer_unit_text())
        self.assertEqual(self.m.schedule_display(), "04:00")

    def test_config_schedule(self):
        with patch.object(self.m, "load_user_config", return_value={"schedule": "*-*-* 22:30:00"}):
            self.assertEqual(self.m.schedule(), "*-*-* 22:30:00")
            self.assertEqual(self.m.schedule_display(), "22:30")
            self.assertIn("OnCalendar=*-*-* 22:30:00", self.m.timer_unit_text())

    def test_rejects_newlines_in_schedule(self):
        with patch.object(
            self.m, "load_user_config", return_value={"schedule": "*-*-* 04:00:00\nExecStart=/bin/true"}
        ):
            self.assertEqual(self.m.schedule(), self.m.DEFAULT_SCHEDULE)

    def test_write_unit_skips_unchanged(self):
        with tempfile.TemporaryDirectory() as raw:
            self.m.SYSTEMD_DIR = Path(raw)
            first = self.m.write_unit("omarchy-rebuild.timer", self.m.timer_unit_text())
            second = self.m.write_unit("omarchy-rebuild.timer", self.m.timer_unit_text())
            self.assertTrue(first)
            self.assertFalse(second)
            text = (Path(raw) / "omarchy-rebuild.timer").read_text(encoding="utf-8")
            self.assertIn("OnCalendar=*-*-* 04:00:00", text)

    def test_ensure_timer_enables_unit(self):
        with tempfile.TemporaryDirectory() as raw:
            self.m.SYSTEMD_DIR = Path(raw)
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                class R:
                    returncode = 0
                    stdout = b""
                    stderr = b""
                return R()

            with patch.object(self.m.subprocess, "run", side_effect=fake_run):
                self.m.ensure_timer()
            self.assertTrue((Path(raw) / "omarchy-rebuild.timer").is_file())
            self.assertTrue((Path(raw) / "omarchy-rebuild.service").is_file())
            self.assertTrue(any(cmd[:3] == ["systemctl", "--user", "daemon-reload"] for cmd in calls))
            self.assertTrue(
                any(cmd[:4] == ["systemctl", "--user", "enable", "--now"] for cmd in calls)
            )
            service = (Path(raw) / "omarchy-rebuild.service").read_text(encoding="utf-8")
            self.assertIn("scan --json", service)

    def test_install_writes_and_enables(self):
        with tempfile.TemporaryDirectory() as raw:
            self.m.SYSTEMD_DIR = Path(raw)
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                class R:
                    returncode = 0
                    stdout = b""
                    stderr = b""
                return R()

            with patch.object(self.m.subprocess, "run", side_effect=fake_run):
                rc = self.m.cmd_install()
            self.assertEqual(rc, 0)
            self.assertTrue((Path(raw) / "omarchy-rebuild.timer").is_file())
            self.assertTrue((Path(raw) / "omarchy-rebuild.service").is_file())
            self.assertTrue(
                any(cmd[:4] == ["systemctl", "--user", "enable", "--now"] for cmd in calls)
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
