import json
import os
import struct
import tempfile
import unittest

from dreamsort.rules.forge import (
    FORGE_ID, detect_forge, is_forge, rules_for_folder,
)
from dreamsort.rules.versions import satisfies


def lz4_literals(payload):
    # one final literal block, no match
    length = len(payload)
    out = bytearray()
    if length < 15:
        out.append(length << 4)
    else:
        out.append(0xF0)
        rest = length - 15
        while rest >= 255:
            out.append(255)
            rest -= 255
        out.append(rest)
    out += payload
    return bytes(out)


def craft_nso(ro_payload):
    # minimal NSO0, all segments LZ4 compressed like the real loader
    text_blob, rw_blob = b"text", b"rw"
    ro_stored = lz4_literals(ro_payload)
    header = bytearray(0x100)
    header[0:4] = b"NSO0"
    struct.pack_into("<I", header, 0x0C, 0x2)
    blobs = (text_blob, ro_stored, rw_blob)
    offset = len(header)
    for index, blob in enumerate(blobs):
        dsize = len(ro_payload) if index == 1 else len(blob)
        struct.pack_into("<IIII", header, 0x10 + index * 0x10,
                         offset, 0, dsize, 0)
        struct.pack_into("<I", header, 0x60 + index * 4, len(blob))
        offset += len(blob)
    return bytes(header) + b"".join(blobs)


class ForgeExceptionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name

    def layout(self, name="forge", loader=b"not an NSO"):
        mod_dir = os.path.join(self.root, name)
        os.makedirs(os.path.join(mod_dir, "exefs"))
        os.makedirs(os.path.join(mod_dir, "romfs", "nativeNX", "forge"))
        with open(os.path.join(mod_dir, "exefs", "subsdk9"), "wb") as h:
            h.write(loader)
        return mod_dir

    def test_presence_signature(self):
        mod_dir = self.layout()
        self.assertTrue(is_forge(mod_dir))
        os.remove(os.path.join(mod_dir, "exefs", "subsdk9"))
        self.assertFalse(is_forge(mod_dir))

    def test_embedded_version_from_compressed_nso(self):
        loader = craft_nso(b"About Forge\x002.0.0\x00")
        info = detect_forge(self.layout("forge", loader=loader))
        self.assertEqual(info["version"], "2.0.0")
        self.assertEqual(info["version_source"], "binary")

    def test_folder_name_version(self):
        info = detect_forge(self.layout("01_forge-v2.0.0"))
        self.assertEqual(info["version"], "2.0.0")
        self.assertEqual(info["version_source"], "folder")

    def test_placeholder_stamp_falls_back_to_folder(self):
        # CI builds carry 0.0.0-gunknown, so the release name must win
        loader = craft_nso(b"About Forge\x000.0.0-gunknown\x00")
        info = detect_forge(self.layout("01_forge-v1.0.0", loader=loader))
        self.assertEqual(info["version"], "1.0.0")
        self.assertEqual(info["version_source"], "folder")

    def test_sidecar_tag(self):
        # an old build installed with no version in its folder name
        mod_dir = self.layout("forge")
        with open(os.path.join(mod_dir, ".dreamsort.json"), "w") as h:
            json.dump({"github": {"tag": "v1.5.1"}}, h)
        info = detect_forge(mod_dir)
        self.assertEqual(info["version"], "1.5.1")
        self.assertEqual(info["version_source"], "github")

    def test_synthesized_rules_satisfy_requirements(self):
        rules = rules_for_folder(self.layout("01_forge-v2.0.0"))
        self.assertEqual(rules.mod_id, FORGE_ID)
        self.assertTrue(satisfies(rules.version, ">=2.0.0")[0])
        self.assertFalse(satisfies(rules.version, ">=2.1.0")[0])


if __name__ == "__main__":
    unittest.main()
