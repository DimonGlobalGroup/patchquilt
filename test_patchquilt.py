#!/usr/bin/env python3
"""Tests for patchquilt.py — stdlib unittest, subprocess-driven."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "patchquilt.py"

CLEAN = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,3 @@
 keep
-old
+new
 tail
"""

MISMATCH = """diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1,3 +1,3 @@
 one
-two
"""

UNSAFE = """--- a/ok.txt
+++ b/../evil.txt
@@ -1,1 +1,1 @@
-x
+y
"""

CONFLICT = """--- a/a.txt
+++ b/a.txt
@@ -1,1 +1,2 @@
 base
+<<<<<<< HEAD
"""

DUPLICATE = """--- a/a.txt
+++ b/a.txt
@@ -1,1 +1,1 @@
-x
+y
--- a/a.txt
+++ b/a.txt
@@ -1,1 +1,1 @@
-p
+q
"""

MISSING_HUNK = """--- a/a.txt
+++ b/a.txt
"""

ORPHAN = """@@ -1,1 +1,1 @@
-x
+y
"""

BAD_HEADER = """--- a/a.txt
+++ b/a.txt
@@ nonsense @@
-x
"""

EMPTY_SECTION = """diff --git a/a.txt b/a.txt
"""

MODE_CHANGE = """diff --git a/run.sh b/run.sh
old mode 100644
new mode 100755
"""

BINARY = """diff --git a/logo.png b/logo.png
Binary files a/logo.png and b/logo.png differ
"""

NEW_FILE = """diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,1 @@
+hello
"""

NO_NEWLINE = (
    "--- a/a.txt\n"
    "+++ b/a.txt\n"
    "@@ -1 +1 @@\n"
    "-old\n"
    "\\ No newline at end of file\n"
    "+new\n"
    "\\ No newline at end of file\n"
)


def run(args, cwd):
    return subprocess.run(
        [sys.executable, str(TOOL)] + args,
        capture_output=True, text=True, cwd=cwd)


class PatchQuiltTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_clean_patch_passes(self):
        f = self.write("clean.patch", CLEAN)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 sections found, 1 hunks found, 0 findings",
                      r.stdout)

    def test_hunk_count_mismatch(self):
        f = self.write("bad.patch", MISMATCH)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("hunk-count-mismatch", r.stdout)
        self.assertIn("declares -3 +3", r.stdout)

    def test_unsafe_path(self):
        f = self.write("unsafe.patch", UNSAFE)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("unsafe-path", r.stdout)

    def test_conflict_marker(self):
        f = self.write("conflict.patch", CONFLICT)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("conflict-marker", r.stdout)

    def test_duplicate_file(self):
        f = self.write("dup.patch", DUPLICATE)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("duplicate-file", r.stdout)

    def test_missing_hunk(self):
        f = self.write("mh.patch", MISSING_HUNK)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing-hunk", r.stdout)

    def test_orphan_hunk(self):
        f = self.write("orphan.patch", ORPHAN)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("orphan-hunk", r.stdout)

    def test_bad_hunk_header(self):
        f = self.write("bh.patch", BAD_HEADER)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("bad-hunk-header", r.stdout)

    def test_no_files(self):
        f = self.write("empty.patch", "just some prose\nnothing here\n")
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no-files", r.stdout)

    def test_empty_section_is_low_and_passes_default_gate(self):
        f = self.write("es.patch", EMPTY_SECTION)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("empty-patch-section", r.stdout)

    def test_mode_change_is_not_empty(self):
        f = self.write("mode.patch", MODE_CHANGE)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("0 findings", r.stdout)

    def test_binary_section_is_not_missing_hunk(self):
        f = self.write("bin.patch", BINARY)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("0 findings", r.stdout)

    def test_new_file_dev_null_is_safe(self):
        f = self.write("new.patch", NEW_FILE)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 findings", r.stdout)

    def test_omitted_counts_and_no_newline_marker(self):
        f = self.write("nn.patch", NO_NEWLINE)
        r = run(["check", f], self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 findings", r.stdout)

    def test_fail_on_never_exits_zero(self):
        f = self.write("bad2.patch", MISMATCH)
        r = run(["check", "--fail-on", "never", f], self.dir)
        self.assertEqual(r.returncode, 0)
        self.assertIn("hunk-count-mismatch", r.stdout)

    def test_min_severity_filters(self):
        f = self.write("es2.patch", EMPTY_SECTION)
        r = run(["check", "--json", "--min-severity", "high", f], self.dir)
        self.assertEqual(r.returncode, 0)
        doc = json.loads(r.stdout)
        self.assertEqual(doc["counts"]["findings"], 0)

    def test_json_structure_and_determinism(self):
        f = self.write("clean2.patch", CLEAN)
        r1 = run(["check", "--json", f], self.dir)
        r2 = run(["check", "--json", f], self.dir)
        self.assertEqual(r1.stdout, r2.stdout)
        doc = json.loads(r1.stdout)
        self.assertEqual(doc["tool"], "patchquilt")
        self.assertEqual(doc["counts"]["sections"], 1)
        self.assertEqual(doc["counts"]["hunks"], 1)

    def test_missing_input_file_exit_2_no_traceback(self):
        r = run(["check", str(self.dir / "nope.patch")], self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_read_only(self):
        f = self.write("ro.patch", MISMATCH)
        before = Path(f).read_bytes()
        before_files = sorted(p.name for p in self.dir.iterdir())
        run(["check", f], self.dir)
        self.assertEqual(Path(f).read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         before_files)

    def test_version_flag(self):
        r = run(["--version"], self.dir)
        self.assertEqual(r.returncode, 0)
        self.assertIn("1.0.0", r.stdout)


if __name__ == "__main__":
    unittest.main()
