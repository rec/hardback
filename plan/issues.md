# Hardback issues

## Implementation and verification

The [README](../README.md) describes the current commands and format.
The numbered review below records the problems in the original writer.
Keep it as a reference for the failure cases.

* **1–3.** `write_book` protects inputs and publishes a checked ZIP
  from a temporary file in the destination directory. The default uses
  an atomic hard link. With explicit replacement, the last successful
  writer wins. Each job keeps any requested PNGs in its own directory.
  [Safety tests](../test/hardback/book/safety_test.py) interleave writers,
  change files between reads and simulate failed or incomplete writes.
* **4–6.** The writer verifies the second pass and prints recovery
  instructions with both header widths. The reader checks the manifest,
  blocks, length and digest. [Recovery tests](../test/hardback/recover_test.py)
  include the 2019 EPUB. [Writer tests](../test/hardback/book/hardback_test.py)
  include a binary round trip through four simulated scans with a
  missing grid added back out of order. Generate the
  [print sample](../images/sample.epub) with
  `uv run --no-sync hardback --sample --output images/sample.epub`
  using a fresh destination.
* **7.** Pydantic validates settings. The writer checks signed indices
  and encoded metadata sizes before generating QR images. The default
  header and YAML keys remain unchanged. The new Python entry point is
  `write_book(BookSpec(...))`. The old mutable builder and cursor are gone.
* **Packaging and checks.** The installed distribution includes both
  stylesheets. The locked environment requires Python 3.11 or later and
  Pillow 13, the first patched release for all four critical alerts
  identified in the review. The dependency list can still change as
  [Dependabot](https://github.com/rec/hardback/security/dependabot)
  publishes new findings.

### Checks for a checkout

Run these commands from the repository root. The last check uses
the minimum version in `.python-version` and may rewrite files.

```sh
uv sync --locked --no-editable
uv run --no-sync coverage run -m pytest
uv run --no-sync coverage report
uv run --no-sync ruff check hardback test
uv run --no-sync ruff format --check hardback test
uv run --no-sync ty check hardback
uv run --no-sync find hardback test -name '*.py' -exec pyupgrade --py311-plus {} +
```

### Limits to check on real jobs

* Print two or more grids on the intended paper and check the margins,
  row breaks and white borders. Scan each page and compare every
  recovered file with its source. Automated tests use digital images.
* `--estimate` reports grids and symbol counts. The writer renders one
  QR PNG at a time when EBookLib requests it. It expects one request per
  image in order within each source. A skipped or repeated request fails
  the write. The EPUB items, XHTML tables and ZIP directory still take
  memory proportional to the number of symbols.
* Recovery reads the manifest and QR chapters incrementally. It writes
  unique data blocks to a temporary file in arrival order, so a large
  block index can't force a large file allocation. The block index and
  image names still take memory. Adjacent blocks are combined into ranges
  for verification and publication in chunks of at most 64 KiB.
* Recovery verifies all inputs before publishing files, then publishes
  each file separately. An I/O error partway through publication can
  leave earlier verified files in the destination. Use a fresh directory
  for a retry.

### Memory benchmark

Run `uv run --no-sync python -m scripts.benchmark` after the locked sync
above. The [benchmark](../scripts/benchmark.py) uses a fresh process for
each operation. It writes 4 MiB of seeded random data as 4,096 data QR
images and one metadata image with the default settings, then recovers
the EPUB. A separate 64 MiB test feeds raw payloads with metadata last
to measure recovery without image decoding. Both restores check SHA-256
against the source outside the timed interval.

One run per revision on Apple silicon, macOS, Python 3.11.7. The
baseline used the installed package at `c2c12f5` and the new run used
the checkout with the same dependencies. Peak resident memory includes
the interpreter and imports. The writer runs overlapped on the same
machine, so treat elapsed times as indicative.

| Operation | Baseline peak | New peak | Baseline time | New time |
| --- | ---: | ---: | ---: | ---: |
| Write 4 MiB to EPUB | 107.8 MiB | 86.5 MiB | 327.159 s | 353.264 s |
| Restore 4 MiB from EPUB | 76.0 MiB | 59.8 MiB | 6.007 s | 4.863 s |
| Restore 64 MiB from payloads | 157.0 MiB | 68.6 MiB | 0.391 s | 0.699 s |

The largest saving was 88.4 MiB on raw recovery. It cost about
0.3 seconds of extra time and 64 MiB of temporary storage. These
measurements don't establish a maximum book size.

## Original review of 591ccaa

Hardback writes a file or a collection of files into an EPUB as printable
QR codes. The test that matters most is whether someone with only the book
can recover exactly the bytes we started with. Today we can lose the
original, report success without writing a book, or write a book whose
contents disagree with its own metadata.

This review covers `main` at `591ccaa`. Python paths below are relative
to `hardback/`. The examples follow the code paths. The checks I ran are
listed at the end.

I'd tackle the work in this order.

1. Protect inputs and existing backups, isolate temporary files and
   check that the source stayed consistent during encoding.
2. Document the bytes already on paper and prove we can recover them.
3. Validate settings and fix the installed package before wider use.
4. Simplify the API once tests pin down the behavior we want to keep.

## Protect the original and the last good backup

### 1. Writing a book can destroy its source

In `book/hardback.py`, the default output is the first source's
stem plus `.epub` in the working directory. Backing up `notes.epub` there
overwrites it. Backing up `notes.txt` can overwrite an unrelated
`notes.epub`. An explicit `outfile` can also name a later source, the
specification, a cover or a thumbnail.

Reject input aliases before writing, including links to the same file.
Make replacement of an existing backup an explicit choice. Test with
sentinel contents in each path and check that all survive a refusal.

### 2. A failed write can look successful

The locked EBookLib 0.18 opens the destination ZIP in write mode. Its
`write_epub()` catches `IOError` and returns the same value as on success.
`Hardback.write()` therefore cannot tell the caller that the parent
directory was missing or that the disk filled up. A failed replacement
can leave a truncated archive.

Use a write path that propagates errors. Write a temporary file beside the
destination, close it, check the ZIP and expected entries, then publish it
atomically. Enforce the replacement policy at publication too. Two writers
can both pass an earlier existence check. Test a missing parent, a failure
mid-write and two writers targeting the same name. Require a failing exit
status and preserve the previous good file.

### 3. Shared QR filenames can mix two backups

`book/chunk_writer.py` starts each run with names like `.output/0-0.png`.
`qr/write.py` opens them with `wb`. `book/sections.py` reads them back and
normally deletes them. Even a single run can overwrite and delete an
existing file. Two processes writing different EPUBs can read each other's
images or unlink them before the other reader opens them.

Keep the PNG bytes in memory directly when temporary images are unwanted.
When keeping images, isolate each run and define what happens if its
destination exists. Keep the predictable names inside the EPUB. Test two
interleaved writes with distinct payloads and an existing sentinel PNG.

## Make the bytes recoverable

### 4. The file can change between hashing and encoding

`book/metadata.py` obtains the size and timestamp, then hashes the file.
Later, `book/chunk_writer.py` opens it again to encode it. A same-length
edit can put the old digest on new bytes. Truncation can leave
fewer blocks than advertised. All sources are hashed before encoding starts.

Count and hash the bytes actually encoded and refuse to publish on a
mismatch. Test an edit of equal length between passes as well as truncation.
For a consistent snapshot of several related files, document that the
caller must supply stable copies.

### 5. The published recovery instructions describe a different format

The defaults in `qr/constants.py`, `qr/qr.py` and `qr/write.py` give
the following layout. Offsets start at zero.

| Offset | Length in bytes | Contents |
| --- | ---: | --- |
| 0 | 8 | Signed big-endian index. Zero means metadata. Data starts at one. |
| 8 | 8 | First eight bytes of the source's SHA-256 digest |
| 16 | Up to 1,024 | UTF-8 YAML for index zero, otherwise original file bytes |

A full default payload is 1,040 bytes. The README also gives 1,048,
shows a 16-byte digest prefix in its example and describes JSON. The
metadata docstring repeats the JSON claim. The writer emits `file_name`,
`file_bytes`, `timestamp`, `sha256`, `block`, `chunk` and `dimensions`.
It does not truncate long names. Code calls the file data a block and the
header plus data a chunk. The README reverses these terms.

Document the existing layout first. Use “data block”, “QR payload” and
“metadata” consistently. Distinguish the count of data blocks from the
number of printed symbols, which includes repeated references to index
zero. The last data block has no padding. The timestamp is UTC with no
zone marker. Keep existing keys readable when refining the terminology.

Custom `index_bytes` and `document_bytes` are absent from the book's
metadata. Knowing their sum does not tell a reader where the index ends.
Zero index bytes discard ordering altogether. Document what a reader must
know separately for existing books. Decide how to identify the format and
field widths before introducing a new layout. Keep a default-format
fixture readable across any change.

### 6. There is no recovery test or reader

The tests inspect EPUB entries, compare images and intercept input to
Segno. None decodes the resulting symbols. Start with a small binary
fixture containing zero bytes, non-text bytes, repeated metadata and a
short final block. Recover it from the embedded images in shuffled order.
Group by digest prefix, read index zero, discard identical duplicates,
reject conflicting data at the same index and report missing indices.
Verify length and the full digest before declaring success. Include an
empty file.

Two files with identical bytes but different names share a digest and
can have distinct index-zero records. Two directories can also contain
`notes.txt`. Only the navigation labels disambiguate paths. Define what
names can be recovered and keep both files without overwriting either.
Keep a separate print-and-scan check for physical readability.

### 7. Valid-looking QR settings can fail partway through a book

* `qr/fill.py` infers a block size of −9 for version 1 at level H with
  the default header. Seven bytes of capacity cannot hold a 16-byte
  header. A zero result leads to division by zero in metadata calculation.
* Even a positive block size must fit the YAML record. A one-byte block
  can pass the capacity check and fail on index zero. Check the actual
  encoded record for each source and report the required space.
* A one-byte signed index fails at block 128. Check the largest required
  index before making any images. A digest prefix longer than 32 bytes
  also reserves more space than the writer actually emits.
* Require exactly two positive integers for `dimensions`. Zero gives an
  empty range in `guess_metadata_every()`. Two negative values give a
  positive product but no rows in `qr_table.table()`, leaving empty tables.
  Also bound the grid size. Choosing a metadata interval scans a range
  as large as the grid and the table allocates an iterator slot per cell.

Test these boundaries through the specification loader and the writer.
The QR sizing tests alone cannot establish that a book can be written.

## Concurrency, progress and scale

The writer is synchronous. I found no application locks, worker threads
or lock cycles. The races above involve shared files. Other ways a job
can stall or exhaust resources include the following.

* `util/files.py` reads until EOF twice per source. A FIFO can wait for
  a producer indefinitely and an endless device can keep the hash pass
  running forever. Require regular files for this two-pass operation.
* Deleting PNGs leaves every image in the EBookLib object until the end.
  At default settings 100 MiB needs 102,400 data images plus metadata.
  Estimate symbol count and pages before starting. Measure peak memory
  before deciding whether to stream or split large books.
* `book/sections.py` rebuilds every path and scans all names for each
  navigation label. Compute labels once per book for large collections.
* `util/elapsed_bar.py` initializes the terminal even when disabled and
  never explicitly finishes the bar in the writer. Check quiet mode and
  cursor restoration on failure when reviewing the replacement in
  [PR #36](https://github.com/rec/hardback/pull/36).

## Make the API harder to misuse

### Give the writer one complete operation

There are two classes called `Hardback`. The one in `data/dataclass.py`
describes the job and the one in `book/hardback.py` prepares an EPUB.
Calling the latter's `write()` directly can produce a book without a
single data symbol. Only `main.py` runs the source loop. Calling
`write()` twice adds navigation items twice.

Prefer a typed `BookSpec` and a single `write_book(spec)` that builds the
whole book and returns its path. Keep assembly details internal. Let the
CLI load the spec and call the same operation. Test that the Python and
CLI paths give the same payloads. Check existing callers before renaming
public classes or changing serialized fields.

`HardbackCursor` returns itself on every iteration. Saving two results
gives two references to the same position, and after exhaustion even the
first result points past the end. Iterating over each source with its
metadata would remove that trap and the parallel indexing.

### Use Pydantic for the data models

Replace the existing `attrs` classes (`attr.dataclass` and `attr.s`) with
Pydantic `BaseModel` subclasses wherever we keep a data model. Prefer
frozen models. Keep the nested book and QR settings and give each spec
its own collections. Remove the `attrs` dependency once the last caller
and test have moved over.

The writer currently fills in the caller's title, cover, identifier,
output path and QR fields. Reusing the spec with another source can keep
the previous book's identity and destination. Resolve defaults on a fresh
object. Keep the original choices available.

`data/serialize.py` guesses types from current values, catches arbitrary
exceptions and sometimes stores invalid input unchanged. Quoted
`"false"` becomes true, a scalar `sources` string becomes a list of
characters, and assigning QR fields bypasses the construction-time
validators. Replace this recursive conversion with Pydantic validation
and serialization. Reject unknown fields, report the offending field
path and apply the same rules to Python, JSON and YAML. Use one metadata
model for the printed page and the QR payload. Test existing specs and
encoded metadata before changing how either is serialized.

Prefer `error_correction` to `error`, `epub_options` to `options` and
`columns` and `rows` to a positional pair in Python. Use `metadata`
instead of `metadatas`. Keep the external spelling stable until there is
a migration plan. Make path handling consistent. For example, `qr.write`
treats a `Path` as an open stream and expects a stream to have a name.

### Use Tyro for all command-line interfaces

Define each command as a Pydantic model and use `tyro` to parse its
arguments. Have the book command load the specification and call
`write_book(spec)`. Test that the documented invocations still work and
that the help explains which files will be archived.

Every positional JSON or YAML file is treated as a specification. An
empty JSON object alongside another source can silently disappear from
the backup. Document how to archive it via `sources` and provide an
unambiguous way to pass it directly. The last spec that sets `sources`
wins and all positional sources come last. Explain this ordering
or reject ambiguous combinations. Avoid printing the entire resolved
specification, including local paths, on every run.

## EPUB layout and maintenance

* A grid is an HTML table. The QR chapter has no page-break rules or
  print dimensions. Metadata moves between grid cells, but the README's
  claim about physical pages depends on the renderer. Check a multi-table
  book at the intended print size for split rows, clipping and scan quality.
* `data/book.py` sanitizes rendered cover names but copies raw cover
  names into links. A photo named `a#b.png` can be treated as a fragment
  reference. Give embedded covers safe internal names. An explicit title
  equal to the automatic title also loses its overlay because the code
  infers intent from equality.
* Each author gets EBookLib 0.18's default ID `creator`. Assign unique
  IDs and check the package XML with two authors.
* Check callers before retiring `PageBreaker`, `NEW_CHAPTERS`, the
  combined `sections.chapter()` and the unused `_title_layer()` wrapping
  path. `Chapter` is used by a test but cannot be supplied in a spec.
  Keep one supported way to assemble pages and lay out titles.

## Installation, documentation and checks

* **Review the locked image dependencies before processing untrusted
  images.** At review time [Dependabot](https://github.com/rec/hardback/security/dependabot)
  listed 55 open alerts for `uv.lock`. All four marked critical
  (#25, #34, #49 and #59 in Dependabot) concern Pillow, which Hardback
  uses for covers and thumbnails. These counts describe the lockfile.
  I did not establish which affected operations Hardback reaches.
  Triage those four first and rerun the image tests after updating.
* **The wheel lacks both stylesheets.** `book/css.py` searches above
  the package for `css/default.css` and `css/nav.css`. Package the
  resources and test a wheel installed outside the checkout. Even a
  custom metadata stylesheet still needs navigation CSS.
* Start the README with installation, one ordinary file, the expected
  output path and how to verify it. Explain recovery limits before the
  thumbnail example. Include a short recovery guide in the book itself.
  The README and the historical example in `UPDATES.rst` link to
  `master`, which is absent on origin.
* Check whether `cfgs`, `pypng` and the 5.4 MiB Shakespeare text belong
  in the distribution. Only the tests import `import_all`.
* Replace platform-specific test assumptions about `/tmp/PHOTO.JPG`
  and `a&b<tag>.txt`. Test XML escaping independently of Windows
  filename restrictions. Coordinate CI and coverage work with PR #36.

### Use the same development tools locally and in CI

Remove Travis CI entirely, including `.travis.yml`, the Travis-only
decorator in the cover tests and its helper in `test/hardback/skip_tests.py`.

Use `uv` for dependency management, environments and running checks.
Remove `poetry.lock` and all `[tool.poetry]` sections. Keep project
metadata in `[project]` and commit `uv.lock` as the sole lockfile.
Check that the locked environment installs on each supported Python
version.

Keep pytest, Ruff, pyupgrade and ty in the `dev` dependency group.
Run pytest, lint with Ruff's B, E, F and I rules, format with Ruff and
type-check `hardback` with ty. Run pyupgrade on `hardback` and `test`
using the Python version in `.python-version`, currently `--py310-plus`.

Add [pytest-regressions](https://pytest-regressions.readthedocs.io/en/latest/overview.html)
to the same group. Use `file_regression` for multiline output such as
the QR tables in `test/hardback/qr/qr_table_test.py` and `data_regression`
for structured metadata with a fixed timestamp. Review and commit the
expected files. Keep the byte-for-byte recovery check independent of
these fixtures.

### Checks run on macOS

The locked Python 3.10 suite passed 48 tests with one skip. A fresh
wheel built successfully and its file list confirmed the CSS omission.
The Python 3.13 frozen install failed building Pillow 10.2.0 with
`KeyError: '__version__'`. Coverage rejected the scalar `source` setting.
Ruff reported three findings under B, E, F and I. ty reported six,
including the dynamic `default_css` attribute and attrs-generated APIs.
These diagnostics need triage. No destructive overwrite, concurrent
writer, recovery or physical print experiment was run.
