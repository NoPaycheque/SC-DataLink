"""AUDIT.md points auditors at code by `path::Name`. Check every reference and link still exists, so the map can't go
stale when code moves."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = (ROOT / "AUDIT.md").read_text(encoding="utf-8")


class AuditMapTests(unittest.TestCase):
    def test_code_references_exist(self):
        refs = re.findall(r"`((?:app|tests|tools)/[\w/.\-]+)(?:::([\w.]+))?`", AUDIT)
        self.assertGreater(len(refs), 40)
        for path, symbol in refs:
            with self.subTest(ref=f"{path}::{symbol}"):
                target = ROOT / path
                self.assertTrue(target.exists(), path)
                if not symbol:
                    continue
                src = target.read_text(encoding="utf-8")
                for part in symbol.split("."):     # Class.method: both must be defined
                    pat = (rf"\bfunction {part}\b" if path.endswith(".js")
                           else rf"(?m)^\s*(?:async\s+)?(?:def|class)\s+{part}\b")
                    self.assertRegex(src, pat, f"{part} not defined in {path}")

    def test_links_exist(self):
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", AUDIT):
            with self.subTest(link=link):
                self.assertTrue((ROOT / link).exists(), link)

    def test_named_tests_exist(self):
        src = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
        for cls, meth in re.findall(r"`(?:tests/[\w.]+::)?(\w+Tests?|GameTelemetryTerms)\.(test_\w+)`", AUDIT):
            with self.subTest(test=f"{cls}.{meth}"):
                self.assertIn(f"class {cls}", src)
                self.assertIn(f"def {meth}(", src)

    def test_linked_from_readme(self):
        self.assertIn("(AUDIT.md)", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
