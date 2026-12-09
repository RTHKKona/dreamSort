# A missing comma between manifest members is the one JSON mistake the
# reader repairs; everything else still fails as before.

import unittest

from dreamsort.rules.manifest import (
    MAX_MISSING_COMMAS, load_manifest_json, parse_manifest_text,
)

ROKK_RELEASED = """{
  "manifest_version": 3,
  "id": "morerokk/partial-arc-support",
  "version": "1.0.0",
  "name": "Partial Arc Support",
  "authors": ["morerokk"],
  "description": "Allows emulators to load partial/trimmed .arc files as made by ArcBarber.",
  "gamebananalink": "https://gamebanana.com/mods/752016",
  "requires": {
    "fexty12573/forge": { "version": ">=2.0.0", "targets": ["game"] }
  },
  "conflicts": {}
  "load": {
    "after": ["fexty12573/forge"],
    "before": []
  }
}
"""


class MissingCommaTests(unittest.TestCase):
    def test_between_members(self):
        data, warnings = parse_manifest_text(
            '{"manifest_version": 3, "id": "tester/mod", '
            '"name": "x" "authors": ["a"]}', "manifest.json")
        self.assertEqual(data["authors"], ("a",))
        self.assertEqual(warnings,
                         ["manifest.json is missing a comma at line 1; "
                          "parsed anyway"])

    def test_rokk_manifest_is_read_with_a_warning(self):
        data, warnings = parse_manifest_text(ROKK_RELEASED, "manifest.json")
        self.assertIsNotNone(data)
        self.assertEqual(data["id"], "morerokk/partial-arc-support")
        self.assertEqual(data["load_after"], ("fexty12573/forge",))
        self.assertEqual(warnings,
                         ["manifest.json is missing a comma at line 13; "
                          "parsed anyway"])

    def test_after_a_nested_object(self):
        text = '{"manifest_version": 3, "id": "tester/mod", ' \
               '"requires": {"a": 1, "b": 2} "name": "x"}'
        data = load_manifest_json(text)
        self.assertEqual(data["requires"], {"a": 1, "b": 2})

    def test_in_an_array(self):
        data = load_manifest_json(
            '{"manifest_version": 3, "values": [1 2 "three"]}')
        self.assertEqual(data["values"], [1, 2, "three"])

    def test_several_on_one_line(self):
        data = load_manifest_json(
            '{"manifest_version": 3, "id": "tester/mod", '
            '"a": 1 "b": 2 "c": 3}')
        self.assertEqual((data["a"], data["b"], data["c"]), (1, 2, 3))
        _data, warnings = parse_manifest_text(
            '{"manifest_version": 3, "id": "tester/mod", '
            '"requires": {} "conflicts": {} "load": {}}', "manifest.json")
        self.assertEqual(warnings,
                         ["manifest.json is missing commas at line 1; "
                          "parsed anyway"])

    def test_several_lines_are_all_listed(self):
        text = ('{\n  "manifest_version": 3\n'
                '  "id": "tester/mod"\n  "name": "x"\n}')
        data, warnings = parse_manifest_text(text, "manifest.json")
        self.assertEqual(data["id"], "tester/mod")
        self.assertEqual(warnings,
                         ["manifest.json is missing commas at lines 3, 4; "
                          "parsed anyway"])

    def test_comment_between_the_members(self):
        text = ('{\n  "manifest_version": 3, // current\n'
                '  "id": "tester/mod"\n  "name": "x"\n}')
        data, warnings = parse_manifest_text(text, "manifest.json")
        self.assertEqual(data["id"], "tester/mod")
        self.assertIn("line 4", warnings[0])

    def test_block_comment_newlines_keep_the_line_number(self):
        text = ('{\n/* one\ntwo */\n'
                '  "manifest_version": 3,\n'
                '  "id": "tester/mod"\n'
                '  "name": "x"\n}')
        data, warnings = parse_manifest_text(text, "manifest.json")
        self.assertEqual(data["id"], "tester/mod")
        self.assertIn("line 6", warnings[0])

    def test_a_valid_file_gets_no_warning(self):
        _data, warnings = parse_manifest_text(
            '{"manifest_version": 3, "id": "tester/mod", '
            '"description": "a, } {"}', "manifest.json")
        self.assertEqual(warnings, [])


class StillStrictTests(unittest.TestCase):
    def _invalid(self, text):
        data, warnings = parse_manifest_text(text, "manifest.json")
        self.assertIsNone(data)
        self.assertEqual(warnings, ["manifest.json has invalid json"])

    def test_missing_colon(self):
        self._invalid('{"manifest_version": 3, "id" "tester/mod"}')

    def test_trailing_comma(self):
        self._invalid('{"manifest_version": 3, "id": "tester/mod",}')

    def test_wrong_value_where_a_member_belongs(self):
        # inserting a comma would only move the error, so the file stays invalid
        self._invalid('{"manifest_version": 3, "id": "tester/mod" 2}')

    def test_too_many_missing_commas(self):
        numbers = " ".join(str(number)
                           for number in range(MAX_MISSING_COMMAS + 3))
        with self.assertRaises(ValueError):
            load_manifest_json("[" + numbers + "]")


if __name__ == "__main__":
    unittest.main()
