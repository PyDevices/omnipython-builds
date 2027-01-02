# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for scripts/stage_firmware_page.py.

    PYTHONPATH=tests python3 -m unittest test_stage_firmware_page -v
"""
import json
import html
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_firmware as rf
import stage_firmware_page as sp
from test_release_firmware import fake_set

URL = "https://github.com/PyDevices/omnipython-builds/releases/download/firmware-2026.12.26/"
INTERP = {"tag": "v0.5.5", "files": {"micropython": {"sha256": "0" * 64, "size": 1, "platform": "linux-x86_64",
                                                     "version": "x"}}}
INTERP_REL = {"tag_name": "v0.5.5", "html_url": "https://github.com/PyDevices/omnipython/releases/tag/v0.5.5",
              "assets": [{"name": "micropython", "size": 1,
                          "browser_download_url": "https://example.invalid/v0.5.5/micropython"}]}


class Stage(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        indir = self.root / "in"
        indir.mkdir()
        fake_set(indir, version="v1.30.0", cp_version="11.0.0")
        self.fw = self.root / "fw"
        self.doc = rf.assemble(indir, self.fw, False, "firmware-2026.12.26", "https://run")
        self.page = self.root / "page"
        names = {f["name"]: f["size"] for b in self.doc["builds"] for f in b["files"]}
        self.release = {"tag_name": "firmware-2026.12.26", "name": "OmniPython firmware test", "draft": False,
                        "html_url": "https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-2026.12.26",
                        "assets": [{"name": n, "size": sz, "browser_download_url": URL + n}
                                   for n, sz in names.items()]}

    def test_the_page_links_every_image_on_the_release(self):
        page = sp.stage(self.doc, self.release, self.page)
        self.assertEqual((self.page / "index.html").read_text(), page)
        self.assertEqual(json.loads((self.page / "firmware.json").read_text()), self.doc)
        self.assertEqual(sorted(p.name for p in self.page.iterdir()), ["firmware.json", "index.html"])
        text = html.unescape(page)
        for b in self.doc["builds"]:
            self.assertIn(b["label"], text)
            for f in b["files"]:
                self.assertIn(URL + f["name"], text)
        self.assertIn('id="mp-p4-panel"', text)
        self.assertIn("<td>ESP32-P4 before revision 3 with C6 Wi-Fi, 32 MB flash (Waveshare ESP32-P4-WIFI6-Touch-LCD-4B)</td>", text)
        self.assertIn("https://github.com/PyDevices/omnipython/tree/main/board_configs", text)
        self.assertIn("docs/reference/boards.md#download-with-mcuctl", text)
        self.assertNotIn("esp32-p4-wifi6-touch-lcd-4b", text)
        self.assertIn("esptool --chip esp32p4 write-flash 0x2000 ", text)
        self.assertNotIn("--preview", text)
        self.assertIn("gh attestation verify", text)

    def test_the_giga_lists_its_three_images_in_order(self):
        text = html.unescape(sp.stage(self.doc, self.release, self.page))
        giga = next(b for b in self.doc["builds"] if b["id"] == "mp-giga-shield")
        order = [next(f["name"] for f in giga["files"] if f["role"] == r) for r in ("wifi", "romfs", "flash")]
        at = [text.index("-D " + n) for n in order]
        self.assertEqual(at, sorted(at))

    def test_the_generic_s3_flashes_romfs_inside_the_merged_image(self):
        text = html.unescape(sp.stage(self.doc, self.release, self.page))
        s3 = next(b for b in self.doc["builds"] if b["id"] == "mp-s3")
        flash = next(f["name"] for f in s3["files"] if f["role"] == "flash")
        romfs = next(f["name"] for f in s3["files"] if f["role"] == "romfs")
        self.assertEqual([f["name"] for f in sp.flash_files(s3)], [flash])
        self.assertIn("esptool --chip esp32s3 write-flash 0x0 " + flash, text)
        self.assertNotIn("write-flash " + s3["romfs_offset"] + " " + romfs, text)
        self.assertIn(URL + romfs, text)

    def test_a_draft_is_refused(self):
        self.release["draft"] = True
        with self.assertRaisesRegex(sp.Failed, "draft"):
            sp.stage(self.doc, self.release, self.page)
        self.assertFalse(self.page.exists())

    def test_a_file_missing_from_the_release_is_refused(self):
        self.release["assets"].pop()
        with self.assertRaisesRegex(sp.Failed, "is not on release"):
            sp.stage(self.doc, self.release, self.page)

    def test_a_file_of_another_size_is_refused(self):
        self.release["assets"][0]["size"] += 1
        with self.assertRaisesRegex(sp.Failed, "bytes on the release"):
            sp.stage(self.doc, self.release, self.page)

    def test_a_final_built_on_preview_interpreters_installs_without_the_flag(self):
        indir = self.root / "in-final"
        indir.mkdir()
        fake_set(indir)
        tag = "firmware-2026.12.28"
        doc = rf.assemble(indir, self.root / "fw-final", False, tag, "https://run", final=True)
        url = f"https://github.com/PyDevices/omnipython-builds/releases/download/{tag}/"
        rel = {"tag_name": tag, "name": f"OmniPython firmware {tag}", "draft": False, "prerelease": False,
               "html_url": f"https://github.com/PyDevices/omnipython-builds/releases/tag/{tag}",
               "assets": [{"name": f["name"], "size": f["size"], "browser_download_url": url + f["name"]}
                          for b in doc["builds"] for f in b["files"]]}
        text = html.unescape(sp.stage(doc, rel, self.page))
        self.assertIn("The interpreters underneath are previews", text)
        self.assertIn("MicroPython is v1.30.0-preview", text)
        self.assertNotIn("--preview", text)
        self.assertNotIn("mcuctl counts", text)

    def test_a_final_whose_firmware_json_says_preview_is_refused(self):
        for key in ("preview", "prerelease"):
            with self.subTest(key=key):
                self.release["prerelease"] = False
                with self.assertRaisesRegex(sp.Failed, "final_release"):
                    sp.stage(dict(self.doc, **{key: True}), self.release, self.page)
                self.assertFalse(self.page.exists())

    def test_a_prerelease_with_both_manifest_flags_false_is_refused(self):
        self.release["prerelease"] = True
        with self.assertRaisesRegex(sp.Failed, "firmware.json.*prerelease and preview"):
            sp.stage(self.doc, self.release, self.page)
        self.assertFalse(self.page.exists())

    def test_a_prerelease_whose_manifest_says_final_is_refused(self):
        self.release["prerelease"] = True
        self.doc["preview"] = True
        with self.assertRaisesRegex(sp.Failed, "firmware.json.*prerelease and preview"):
            sp.stage(self.doc, self.release, self.page)
        self.assertFalse(self.page.exists())

    def test_a_prerelease_with_final_interpreters_stages_with_preview_command(self):
        self.release["prerelease"] = True
        self.doc.update(prerelease=True, preview=True)
        text = html.unescape(sp.stage(self.doc, self.release, self.page))
        self.assertIn("marked as a pre-release", text)
        self.assertIn("--preview", text)
        self.assertNotIn("The interpreters underneath are previews", text)

    def test_a_preview_prerelease_and_numbered_date_tag_stage_with_banner(self):
        indir = self.root / "in-pre"
        indir.mkdir()
        fake_set(indir)
        tag = "firmware-2026.12.26.2"
        doc = rf.assemble(indir, self.root / "fw-pre", False, tag, "https://run")
        url = f"https://github.com/PyDevices/omnipython-builds/releases/download/{tag}/"
        rel = {"tag_name": tag, "name": f"OmniPython firmware {tag}", "draft": False, "prerelease": True,
               "html_url": f"https://github.com/PyDevices/omnipython-builds/releases/tag/{tag}",
               "assets": [{"name": f["name"], "size": f["size"], "browser_download_url": url + f["name"]}
                          for b in doc["builds"] for f in b["files"]]}
        text = html.unescape(sp.stage(doc, rel, self.page))
        self.assertIn("The interpreters underneath are previews", text)
        self.assertIn("MicroPython is v1.30.0-preview", text)
        self.assertIn("--preview", text)
        self.assertIn("omnipython-2026.12.26.2-", text)
        self.assertIn("OmniPython firmware 2026.12.26.2</strong>", text)
        self.assertNotIn("firmware firmware-", text)
        self.assertNotIn("marked as a pre-release", text)
        rel["draft"] = True
        with self.assertRaisesRegex(sp.Failed, "draft"):
            sp.stage(doc, rel, self.root / "page-draft")

    def test_a_release_without_a_date_firmware_tag_is_refused(self):
        for tag in ("staged-other", "firmware-1.0.0", "firmware-1.0.1rc1", "firmware-1.0.1.dev3",
                    "firmware-2026.1.5", "firmware-2026.12.26.1", "pngio-v1.0.0"):
            with self.subTest(tag=tag):
                self.release["tag_name"] = tag
                with self.assertRaisesRegex(sp.Failed, "must be a firmware date tag"):
                    sp.stage(self.doc, self.release, self.page)
        self.release["tag_name"] = "firmware-2026.02.30"
        with self.assertRaisesRegex(sp.Failed, "calendar date"):
            sp.stage(self.doc, self.release, self.page)
        self.assertFalse(self.page.exists())

    def test_another_release_is_refused(self):
        self.release["tag_name"] = "firmware-2026.12.27"
        with self.assertRaisesRegex(sp.Failed, "firmware.json names"):
            sp.stage(self.doc, self.release, self.page)

    def test_the_interpreters_are_linked_or_said_to_come_later(self):
        text = sp.stage(self.doc, self.release, self.page, INTERP, INTERP_REL)
        self.assertIn("https://example.invalid/v0.5.5/micropython", text)
        self.assertIn("Linux x86-64", text)
        text = sp.stage(self.doc, self.release, self.page)
        self.assertIn("arrive with the next OmniPython release", text)

    def test_newest_final_with_interpreters(self):
        asset = [{"name": "interpreters.json"}]
        rel = [{"tag_name": "v0.7.7.dev1", "prerelease": True, "assets": asset},
               {"tag_name": "v0.7.6", "assets": [{"name": "x.whl"}]},
               {"tag_name": "v0.7.5", "draft": True, "assets": asset},
               {"tag_name": "v0.5.5", "assets": asset},
               {"tag_name": "v0.5.4", "assets": asset}]
        self.assertEqual(sp.newest_final_with_interpreters(rel)["tag_name"], "v0.5.5")
        self.assertIsNone(sp.newest_final_with_interpreters(rel[:3]))


if __name__ == "__main__":
    unittest.main()
