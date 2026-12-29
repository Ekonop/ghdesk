"""Unit tests for ghdesk pure URL/target helpers (no GTK display required)."""

import ast
import re
import unittest
import urllib.parse
from pathlib import Path

SOURCE_PATH = Path(__file__).resolve().parent.parent / "ghdesk.py"


def _load_helpers():
    """Load pure helper functions and constants from ghdesk.py without importing gi."""
    tree = ast.parse(SOURCE_PATH.read_text(encoding="utf-8"), filename=str(SOURCE_PATH))
    want_funcs = {"is_github_url", "normalize_target", "api_url_to_web_url"}
    want_assigns = {"DEFAULT_URL", "ALLOWED_SUFFIXES"}

    ns = {"re": re, "urllib": urllib}
    body = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id in want_assigns for t in node.targets):
                body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in want_funcs:
            body.append(node)

    mod = ast.Module(body=body, type_ignores=[])
    exec(compile(mod, str(SOURCE_PATH), "exec"), ns)
    return ns


H = _load_helpers()
is_github_url = H["is_github_url"]
normalize_target = H["normalize_target"]
api_url_to_web_url = H["api_url_to_web_url"]


class TestGhdeskHelpers(unittest.TestCase):
    def test_is_github_url(self):
        self.assertTrue(is_github_url("https://github.com/Ekonop/ghdesk"))
        self.assertTrue(is_github_url("https://gist.github.com/abc"))
        self.assertTrue(is_github_url("https://raw.githubusercontent.com/a/b/main/c"))
        self.assertTrue(is_github_url("https://docs.github.com/en"))
        self.assertTrue(is_github_url("about:blank"))
        self.assertFalse(is_github_url("https://example.com"))
        self.assertFalse(is_github_url("https://evilgithub.com"))
        self.assertFalse(is_github_url("https://github.com.evil.example"))
        self.assertFalse(is_github_url("mailto:test@example.com"))

    def test_normalize_target(self):
        self.assertEqual(normalize_target(""), "https://github.com")
        self.assertEqual(normalize_target("Ekonop/ghdesk"), "https://github.com/Ekonop/ghdesk")
        self.assertEqual(normalize_target("https://github.com/pulls"), "https://github.com/pulls")
        self.assertEqual(normalize_target("github.com/issues"), "https://github.com/issues")
        self.assertEqual(
            normalize_target("webkit2gtk python"),
            "https://github.com/search?q=webkit2gtk%20python",
        )

    def test_api_url_to_web_url(self):
        self.assertEqual(
            api_url_to_web_url("https://api.github.com/repos/Ekonop/Kithub/pulls/1"),
            "https://github.com/Ekonop/Kithub/pull/1",
        )
        self.assertEqual(
            api_url_to_web_url("https://api.github.com/repos/Ekonop/Kithub/issues/42"),
            "https://github.com/Ekonop/Kithub/issues/42",
        )
        self.assertEqual(
            api_url_to_web_url("https://api.github.com/repos/Ekonop/Kithub/commits/abc123def"),
            "https://github.com/Ekonop/Kithub/commit/abc123def",
        )
        self.assertEqual(
            api_url_to_web_url("https://api.github.com/repos/Ekonop/Kithub/releases/9"),
            "https://github.com/Ekonop/Kithub/releases",
        )
        self.assertEqual(api_url_to_web_url(""), "https://github.com/notifications")


if __name__ == "__main__":
    unittest.main()
