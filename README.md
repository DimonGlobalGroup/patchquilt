# PatchQuilt

A structural and safety gate for unified-diff patch files: one
file, no dependencies, read-only, offline.

A hunk header is a promise. `@@ -1,3 +1,3 @@` claims three lines
from the old file and three in the new one, and the lines under it
have to add up to both. A patch that was hand-edited, pasted
together from other patches, or mangled in transit usually breaks
that promise before it breaks anything else, and the apply error
then points at the content instead of the arithmetic. PatchQuilt
checks a patch against itself first: hunk counts, target paths,
leftover conflict markers, and duplicate file sections, and turns
the result into an exit code a script can block on.

## Install

Nothing to install. One file, Python 3.10 or newer, standard
library only:

```
python3 patchquilt.py check changes.patch
```

## Usage

```
python3 patchquilt.py check PATCH [MORE.patch ...]
    [--json] [--min-severity low|medium|high]
    [--fail-on low|medium|high|never]
```

It understands git-style patches (`diff --git` sections, extended
headers, renames, mode changes, binary markers) and plain
`diff -u` output (`---` / `+++` sections), including hunks whose
header omits a count of 1 and `\ No newline at end of file`
markers.

Example — this patch's hunk header promises three lines on each
side, but the body only carries two old lines and one new line:

```
diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1,3 +1,3 @@
 one
-two
```

Running `python3 patchquilt.py check BAD.patch` (with that file
named `BAD.patch`) produces:

```
HIGH hunk-count-mismatch BAD.patch:4 hunk header declares -3 +3 lines but the body contains -2 +1
patchquilt: 1 files checked, 1 sections found, 1 hunks found, 1 findings (1 high, 0 medium, 0 low), 0 errors
```

and exits 1 under the default `--fail-on medium`.

## Rules

| Rule | Severity | Meaning |
|---|---|---|
| `no-files` | high | No file sections at all |
| `hunk-count-mismatch` | high | A hunk's counted lines disagree with its header |
| `bad-hunk-header` | high | A line starts with `@@` but does not parse as a hunk header |
| `unsafe-path` | high | A target path is absolute or contains a `..` component |
| `conflict-marker` | high | An added line carries a merge-conflict marker |
| `duplicate-file` | medium | The same file is patched by two sections in one patch |
| `missing-hunk` | medium | A file section has `---`/`+++` headers but no hunks |
| `orphan-hunk` | medium | A hunk header appears outside any file section |
| `empty-patch-section` | low | A section has no hunks, no binary marker, and no mode/rename header |

Pure mode changes, renames, and binary sections are recognised
and are not flagged for having no hunks. `/dev/null` (the new- or
deleted-file side) is never an unsafe path.

## Exit codes

- `0` — no finding at or above `--fail-on` (default: medium)
- `1` — at least one finding at or above `--fail-on`
- `2` — usage error or an unreadable input file

Identical inputs and options produce byte-identical output, so
runs are safe to compare in CI.

## What it does not do

It never applies a patch, never edits one, and never checks a
patch against a working tree: whether the context lines match
your files is `git apply --check`'s job. PatchQuilt's job is
earlier and cheaper — proving the patch is internally honest
and safe-shaped before anything tries to apply it.

## License

MIT — Dimon Global Group.
