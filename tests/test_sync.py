import json
import plistlib
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync
from permissions import macho_entitlements

def asset(i=1, name="Test.ipa"):
    return {"id": i, "name": name, "state": "uploaded", "updated_at": "2026-01-01T00:00:00Z",
            "size": 100, "browser_download_url": "https://github.com/example/app/releases/download/v1/" + name}

def release(i=1, prerelease=False, assets=None):
    return {"id": i, "draft": False, "prerelease": prerelease,
            "published_at": f"2026-01-{i:02d}T00:00:00Z", "assets": assets or [asset(i)], "body": "notes"}

def macho(keys):
    payload = plistlib.dumps({k: True for k in keys})
    ent = struct.pack(">II", 0xFADE7171, len(payload) + 8) + payload
    signature = struct.pack(">IIIII", 0xFADE0CC0, len(ent) + 20, 1, 5, 20) + ent
    header = struct.pack("<8I", 0xFEEDFACF, 0x100000C, 0, 2, 1, 16, 0, 0)
    return header + struct.pack("<4I", 0x1D, 16, 48, len(signature)) + signature

class SideFeedTests(unittest.TestCase):
    def test_channels_and_ambiguity(self):
        self.assertEqual(sync.select_release([release(2, True), release()], "*.ipa", "stable")[1]["id"], 1)
        self.assertEqual(sync.select_release([release(2, True), release()], "*.ipa", "all")[1]["id"], 2)
        with self.assertRaises(ValueError):
            sync.select_release([release(assets=[asset(), asset(2, "Other.ipa")])], "*.ipa", "stable")

    def test_macho_and_ipa(self):
        self.assertEqual(macho_entitlements(macho(["get-task-allow"])), {"get-task-allow"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.ipa"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("Payload/Test.app/Info.plist", plistlib.dumps({
                    "CFBundleIdentifier": "com.example.test", "CFBundleShortVersionString": "1.0",
                    "CFBundleVersion": "7", "CFBundleExecutable": "Test", "NSCameraUsageDescription": "Camera"
                }))
                z.writestr("Payload/Test.app/Test", macho(["get-task-allow", "application-identifier"]))
                z.writestr("Payload/Test.app/PlugIns/Share.appex/Info.plist", plistlib.dumps({
                    "CFBundleExecutable": "Share", "NSMicrophoneUsageDescription": "Microphone"
                }))
                z.writestr("Payload/Test.app/PlugIns/Share.appex/Share", macho(["com.apple.security.application-groups"]))
            info, icon = sync.inspect_ipa(path)
            self.assertEqual(info["buildVersion"], "7")
            self.assertIsNone(icon)
            self.assertEqual(info["_permissions"]["entitlements"], ["com.apple.security.application-groups", "get-task-allow"])
            self.assertEqual(info["_permissions"]["privacy"], {"NSCameraUsageDescription": "Camera", "NSMicrophoneUsageDescription": "Microphone"})

    def test_incremental_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {"source": {"name": "SideFeed", "baseURL": "https://example.com/"},
                      "apps": [{"repository": "example/app"}], "historyLimit": 2}
            sync.write_json(root / "config.json", config)
            meta = {"owner": {"login": "example", "avatar_url": "https://example.com/avatar.png"},
                    "html_url": "https://github.com/example/app", "description": "Example", "private": False}
            info = {"bundleIdentifier": "com.example.test", "name": "Example", "version": "1", "buildVersion": "1",
                    "_permissions": {"entitlements": [], "privacy": {}}}
            with patch.object(sync, "api", side_effect=lambda path: [release()] if "/releases?" in path else meta), \
                 patch.object(sync, "download_ipa", return_value=(info, None, "abc")) as download:
                self.assertEqual(sync.run(root), [])
                initial = (root / "source.json").read_bytes()
                self.assertEqual(sync.run(root), [])
                self.assertEqual(download.call_count, 1)
                self.assertEqual((root / "source.json").read_bytes(), initial)
            with patch.object(sync, "api", side_effect=OSError("network")):
                self.assertEqual(len(sync.run(root)), 1)
                self.assertEqual((root / "source.json").read_bytes(), initial)
            app = json.loads(initial)["apps"][0]
            self.assertEqual(app["appPermissions"], {"entitlements": [], "privacy": {}})
            self.assertNotIn("_permissions", app["versions"][0])

if __name__ == "__main__":
    unittest.main()
