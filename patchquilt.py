#!/usr/bin/env python3
"""PatchQuilt — a structural and safety gate for unified-diff patch files.

Audits patch files read-only: verifies hunk-header line-count
arithmetic, flags unsafe target paths, leftover conflict markers,
duplicate file sections, and malformed structure. Stdlib only,
offline, deterministic.
"""
import argparse
import json
import re
import sys

VERSION = "1.0.0"
SEVERITIES = {"low": 0, "medium": 1, "high": 2}
SEV_NAME = {0: "low", 1: "medium", 2: "high"}

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
GIT_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
EXTENDED_PREFIXES = (
    "index ", "old mode ", "new mode ", "new file mode ",
    "deleted file mode ", "similarity index ", "dissimilarity index ",
    "rename from ", "rename to ", "copy from ", "copy to ",
    "Binary files ", "GIT binary patch", "literal ", "delta ",
)


def clean_path(raw):
    """Strip a trailing tab/timestamp and surrounding quotes."""
    path = raw.split("\t")[0].strip()
    if len(path) >= 2 and path[0] == '"' and path[-1] == '"':
        path = path[1:-1]
    return path


def strip_prefix(path):
    if path.startswith(("a/", "b/")):
        return path[2:]
    return path


def is_unsafe(path):
    if path == "/dev/null":
        return False
    bare = strip_prefix(path)
    if bare.startswith("/") or bare.startswith("\\"):
        return True
    parts = re.split(r"[/\\]", bare)
    return ".." in parts


class Finding:
    def __init__(self, severity, rule, line, detail):
        self.severity = severity
        self.rule = rule
        self.line = line
        self.detail = detail

    def as_dict(self):
        return {
            "severity": SEV_NAME[self.severity],
            "rule": self.rule,
            "line": self.line,
            "detail": self.detail,
        }


class Section:
    def __init__(self, start_line):
        self.start_line = start_line
        self.old_path = None
        self.new_path = None
        self.has_headers = False
        self.hunks = 0
        self.binary = False
        self.has_mode_or_rename = False


class Hunk:
    def __init__(self, line, old_decl, new_decl):
        self.line = line
        self.old_decl = old_decl
        self.new_decl = new_decl
        self.old_count = 0
        self.new_count = 0

    def satisfied(self):
        return self.old_count >= self.old_decl and self.new_count >= self.new_decl


def audit_text(text):
    findings = []
    sections = []
    section = None
    hunk = None
    total_hunks = 0

    def close_hunk():
        nonlocal hunk
        if hunk is not None:
            if hunk.old_count != hunk.old_decl or hunk.new_count != hunk.new_decl:
                findings.append(Finding(
                    SEVERITIES["high"], "hunk-count-mismatch", hunk.line,
                    "hunk header declares -%d +%d lines but the body "
                    "contains -%d +%d" % (
                        hunk.old_decl, hunk.new_decl,
                        hunk.old_count, hunk.new_count)))
            hunk = None

    def close_section():
        nonlocal section
        close_hunk()
        if section is not None:
            if section.has_headers and section.hunks == 0 and not section.binary:
                findings.append(Finding(
                    SEVERITIES["medium"], "missing-hunk", section.start_line,
                    "file section for %s has ---/+++ headers but no hunks"
                    % (section.new_path or section.old_path or "?")))
            elif (section.hunks == 0 and not section.binary
                    and not section.has_mode_or_rename
                    and not section.has_headers):
                findings.append(Finding(
                    SEVERITIES["low"], "empty-patch-section", section.start_line,
                    "file section has no hunks, no binary marker, and no "
                    "mode or rename header"))
            sections.append(section)
            section = None

    def check_path(raw, line_no):
        path = clean_path(raw)
        if is_unsafe(path):
            findings.append(Finding(
                SEVERITIES["high"], "unsafe-path", line_no,
                "target path %r is absolute or escapes the tree" % path))
        return path

    lines = text.splitlines()
    for idx, line in enumerate(lines):
        line_no = idx + 1

        # Inside an unsatisfied hunk, body lines win over headers:
        # a removed line may itself start with '-' or '+'.
        if hunk is not None and not hunk.satisfied():
            if line.startswith("\\"):
                continue
            if line == "" or line.startswith(" "):
                hunk.old_count += 1
                hunk.new_count += 1
                continue
            if line.startswith("-"):
                hunk.old_count += 1
                if line[1:].startswith("<<<<<<< ") or line[1:] in ("<<<<<<<",):
                    pass  # conflict markers are only flagged when added
                continue
            if line.startswith("+"):
                hunk.new_count += 1
                content = line[1:]
                if (content.startswith("<<<<<<<") or content.startswith(">>>>>>>")
                        or content == "======="):
                    findings.append(Finding(
                        SEVERITIES["high"], "conflict-marker", line_no,
                        "added line carries a merge-conflict marker"))
                continue
            # Any other line ends the hunk early; fall through.
            close_hunk()

        if line.startswith("diff --git "):
            close_section()
            section = Section(line_no)
            m = GIT_RE.match(line)
            if m:
                section.old_path = clean_path("a/" + m.group(1))
                section.new_path = clean_path("b/" + m.group(2))
                # Safety is checked on the new-side target of a git header.
                if is_unsafe(section.new_path):
                    findings.append(Finding(
                        SEVERITIES["high"], "unsafe-path", line_no,
                        "target path %r is absolute or escapes the tree"
                        % section.new_path))
            continue

        if line.startswith("--- "):
            if section is not None and section.has_headers:
                close_section()
            if section is None:
                section = Section(line_no)
            section.old_path = check_path(line[4:], line_no)
            continue

        if line.startswith("+++ "):
            if section is None:
                section = Section(line_no)
            section.new_path = check_path(line[4:], line_no)
            section.has_headers = True
            continue

        if line.startswith("@@"):
            m = HUNK_RE.match(line)
            if section is None:
                findings.append(Finding(
                    SEVERITIES["medium"], "orphan-hunk", line_no,
                    "hunk header appears outside any file section"))
                if m:
                    total_hunks += 1
                    hunk = Hunk(line_no,
                                int(m.group(2)) if m.group(2) else 1,
                                int(m.group(4)) if m.group(4) else 1)
                continue
            if not m:
                findings.append(Finding(
                    SEVERITIES["high"], "bad-hunk-header", line_no,
                    "line starts with @@ but does not parse as a hunk header"))
                continue
            close_hunk()
            total_hunks += 1
            section.hunks += 1
            hunk = Hunk(line_no,
                        int(m.group(2)) if m.group(2) is not None else 1,
                        int(m.group(4)) if m.group(4) is not None else 1)
            continue

        if section is not None and line.startswith(EXTENDED_PREFIXES):
            if line.startswith(("Binary files ", "GIT binary patch")):
                section.binary = True
            if line.startswith(("old mode ", "new mode ", "new file mode ",
                                 "deleted file mode ", "rename from ",
                                 "rename to ", "copy from ", "copy to ")):
                section.has_mode_or_rename = True
            continue

        if hunk is not None:
            # Hunk was satisfied; a stray body-looking line after it
            # is counted so the mismatch surfaces at close.
            if line.startswith("\\"):
                continue
            if line == "" or line.startswith(" "):
                hunk.old_count += 1
                hunk.new_count += 1
                continue
            if line.startswith("-"):
                hunk.old_count += 1
                continue
            if line.startswith("+"):
                hunk.new_count += 1
                content = line[1:]
                if (content.startswith("<<<<<<<") or content.startswith(">>>>>>>")
                        or content == "======="):
                    findings.append(Finding(
                        SEVERITIES["high"], "conflict-marker", line_no,
                        "added line carries a merge-conflict marker"))
                continue
            close_hunk()

    close_section()

    if not sections and total_hunks == 0:
        findings.append(Finding(
            SEVERITIES["high"], "no-files", 1,
            "no file sections found in this patch"))
    elif not sections and total_hunks > 0:
        pass  # orphan hunks already reported

    seen = {}
    for sec in sections:
        target = sec.new_path
        if target and target != "/dev/null":
            bare = strip_prefix(clean_path(target))
            if bare in seen:
                findings.append(Finding(
                    SEVERITIES["medium"], "duplicate-file", sec.start_line,
                    "file %s is patched by more than one section" % bare))
            else:
                seen[bare] = sec.start_line

    return findings, len(sections), total_hunks


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="patchquilt",
        description="Audit unified-diff patch files read-only.")
    parser.add_argument("--version", action="version",
                        version="patchquilt " + VERSION)
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="audit one or more patch files")
    check.add_argument("files", nargs="+")
    check.add_argument("--json", action="store_true")
    check.add_argument("--min-severity", choices=["low", "medium", "high"],
                       default="low")
    check.add_argument("--fail-on", choices=["low", "medium", "high", "never"],
                       default="medium")
    args = parser.parse_args(argv)
    if args.command != "check":
        parser.print_help()
        return 2

    min_sev = SEVERITIES[args.min_severity]
    fail_sev = None if args.fail_on == "never" else SEVERITIES[args.fail_on]

    per_file = []
    errors = 0
    for path in args.files:
        try:
            with open(path, "r", encoding="utf-8", errors="strict") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as exc:
            print("patchquilt: error: cannot read %s: %s" % (path, exc),
                  file=sys.stderr)
            errors += 1
            continue
        findings, n_sections, n_hunks = audit_text(text)
        findings = [f for f in findings if f.severity >= min_sev]
        findings.sort(key=lambda f: (f.line, f.rule))
        per_file.append({
            "path": path,
            "sections": n_sections,
            "hunks": n_hunks,
            "findings": findings,
        })

    if errors:
        return 2

    total_sections = sum(f["sections"] for f in per_file)
    total_hunks = sum(f["hunks"] for f in per_file)
    all_findings = [(f["path"], fd) for f in per_file for fd in f["findings"]]
    counts = {"high": 0, "medium": 0, "low": 0}
    for _, fd in all_findings:
        counts[SEV_NAME[fd.severity]] += 1

    if args.json:
        doc = {
            "tool": "patchquilt",
            "version": VERSION,
            "files": [{
                "path": f["path"],
                "sections": f["sections"],
                "hunks": f["hunks"],
                "findings": [fd.as_dict() for fd in f["findings"]],
            } for f in per_file],
            "counts": {
                "files": len(per_file),
                "sections": total_sections,
                "hunks": total_hunks,
                "findings": len(all_findings),
                "high": counts["high"],
                "medium": counts["medium"],
                "low": counts["low"],
                "errors": 0,
            },
        }
        print(json.dumps(doc, indent=2, sort_keys=True))
    else:
        for path, fd in sorted(all_findings,
                               key=lambda t: (t[0], t[1].line, t[1].rule)):
            print("%s %s %s:%d %s" % (
                SEV_NAME[fd.severity].upper(), fd.rule, path, fd.line,
                fd.detail))
        print("patchquilt: %d files checked, %d sections found, "
              "%d hunks found, %d findings (%d high, %d medium, %d low), "
              "0 errors" % (
                  len(per_file), total_sections, total_hunks,
                  len(all_findings), counts["high"], counts["medium"],
                  counts["low"]))

    if fail_sev is not None and any(fd.severity >= fail_sev
                                    for _, fd in all_findings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
