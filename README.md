# 📓 `hardback`: hard-copy backup of digital data 📓

Hardback turns files into an EPUB you can print. The book contains the
original bytes as QR codes, together with the name, length and SHA-256
digest of each file. You can get your files back from the EPUB, from
scans of the printed pages or from the raw bytes read by a QR scanner.

If you're going to depend on a paper copy, print and scan a sample on
your own equipment first. Keep the originals until you've recovered all
the files and compared them with the originals. A whole missing data
block is enough to prevent recovery of a file.

## Try it with one file

Hardback requires Python 3.11 or later. From a checkout, install it with
[uv](https://docs.astral.sh/uv/). These commands use a small text file
that's already in the repository.

```sh
uv sync --locked --no-editable
uv run --no-sync hardback test/hardback/book/data1.txt
uv run --no-sync hardback-recover --check --epub data1.epub
uv run --no-sync hardback-recover --epub data1.epub --output-dir restored
uv run --no-sync python -m hardback.util.hasher test/hardback/book/data1.txt restored/data1.txt
```

You should have a book called `data1.epub` in the working directory and
a copy of the input in `restored/data1.txt`. The two lines of hex digits
should be identical. You can also try recovering the
[example book from 2019](images/laser.epub).

`--check` decodes the QR codes and checks each file's length and SHA-256
without writing restored files. It prints the archived name, byte count
and digest for each file. A failed check exits with a nonzero status.
Use either `--check` or `--output-dir` with any of the three input formats.

Hardback uses zxing-cpp to read QR codes. If your Python and platform
lack a matching wheel, installation needs a C++ build environment.

## Write a book

Give `hardback` one or more files. By default the first filename supplies
the book's name, with the extension changed to `.epub`. Use `--output` to
choose another path. The destination directory must already exist.

```sh
uv run --no-sync hardback notes.txt photo.jpg --output album.epub
```

The writer refuses to replace an existing file unless you specify
`--overwrite`. Even then you can't write over a source, specification,
cover, thumbnail or stylesheet. The book is written to a temporary file beside the
destination and checked before it takes its final name. Creating a new
file without overwriting requires a filesystem that supports hard links.

Use ordinary files and keep them stable while writing. Hardback checks
that each file's encoded bytes match its original size and digest. If
several files need to represent the same instant, make a snapshot first.

Try `--estimate` before printing a large archive. It counts QR symbols
and grids without writing the book. Each source starts a new grid. There
are also navigation, metadata and optional preview pages. At the default
settings even 1 MiB takes over a thousand symbols. Hardback generates
one QR image at a time as it writes the EPUB. The page layout and the
list of images still grow with the number of symbols.

### Specifications

A positional file ending in `.json`, `.yaml` or `.yml` is a specification.
To back up the file itself use `--source settings.json`. Repeat
`--source` for more files, or list them under `sources` in a specification.

Save the following as `book.yml` in the repository root and run
`uv run --no-sync hardback book.yml`. You can still use
`python -m hardback.main book.yml` in the installed environment.

```yaml
sources:
  - test/hardback/book/data1.txt
  - test/hardback/book/data2.txt
  - test/hardback/data/psych.png
outfile: example.epub
book:
  thumbnails:
    test/hardback/book/data1.txt: test/hardback/data/laser.png
    test/hardback/book/data2.txt: test/hardback/data/illuminati.png
  thumbnail_pages: true
  cover_matrix: true
```

Open `example.epub`. You should see a cover with three pictures and a
preview before each source's metadata and codes. JPEG and PNG sources
supply their own thumbnails by default. Other files without a thumbnail
are skipped for previews. Only the files in `sources` are encoded.

Paths are relative to the working directory. Specifications are read
in order. Later settings replace earlier ones, including the whole
`sources` list. Within `book` and `qr` you can replace individual fields.
Positional source files follow the list from the spec, then files given
with `--source`. The command-line `--output` takes precedence over `outfile`.

* `book.title`, `book.authors` (a list), `book.language` and
  `book.identifier` set the EPUB metadata. A chosen `book.cover` takes
  precedence over the matrix. An explicit title is drawn on ordinary covers.
  Both preview options default to false.
* Set `book.stylesheet` to a CSS file to replace the bundled stylesheet
  for metadata pages. The path is relative to the working directory.
  Navigation and QR pages keep their own styles.
* `dimensions` gives the number of columns and rows, by default `[5, 7]`.
  Use positive integers with at most 256 cells per grid.
* `qr.version`, `qr.error` and `qr.block_size` default together to 36,
  H and 1,024 bytes. Set only a block size to have Hardback choose a
  version, or a version and correction level to use the available space.
  The metadata must fit in a single block too.
* `progress_bar: false` disables the progress display. To keep the QR
  images, set `remove_image_files: false`. Each run gets a new directory
  under `qr_image_dir` (default `.output`). Otherwise no PNGs go to disk.
* `options` passes writer options to EBookLib. Write errors always propagate.

## Try your printer and scanner

Download the [one-grid sample EPUB](images/sample.epub). Its 35 symbols
include one metadata record and 34 full blocks of binary test data.
Print the QR grid at the scale you intend to use for your book. Scan it
as `page.png`, including the white borders, and check the scan.

```sh
uv run --no-sync hardback-recover --check --scans page.png
```

Look for `sample.bin`, 34816 bytes and a digest beginning with
`d56b32c64b1b`. This tests one sheet on your equipment. Check the
complete set of scans before relying on the backup.

To try a different layout, use your own specification.

```sh
uv run --no-sync hardback --sample book.yml --output proof.epub
```

The sample uses your grid dimensions and QR settings. It supplies its
own data and title and skips your sources, stylesheet, cover and
thumbnails. A single cell can't hold both metadata and a data block.
The output defaults to `sample.epub` even if the spec names another
destination. Choose a fresh name. Samples never replace existing files.
Omit the spec to generate the default sample.

## Recover a book from paper

Before printing a whole book, inspect the print preview for clipped
codes and rows split over pages. EPUB readers vary in their handling of
table sizes and page breaks. Reduce the number of columns and rows if
the codes are too small. Include the white border around each symbol.

Scan the QR pages as images. For instance, if you have two PNG scans,
run the following from the directory containing them.

```sh
uv run --no-sync hardback-recover --scans page1.png page2.png --output-dir restored
```

Use one image per scan. You can also use `--payloads block0.bin block1.bin`
with one raw binary file per symbol. A scanner that converts everything
to text can lose bytes. You can supply the scans in any order and repeat
a page. Leave out pages containing only text or illustrations.

If a block is missing, look for the suggested grid number under the
file's name. Each grid has a caption with the source number, filename,
digest prefix and block range. Numbering starts at 1 for each file.
An EPUB reader can put several grids on a physical page. Include the
new scan with the others and try again. Older books may lack captions,
and Hardback omits grid numbers when it can't establish the layout.

Hardback reports missing indices, conflicting blocks, incorrect lengths
and digest mismatches. It saves decoded blocks in a temporary file and
verifies all the files it finds before publishing any of them. Allow
space in the system temporary directory for the data you're restoring
in addition to space for the restored files. Hardback removes the
temporary file on success or error.

A scan set can't tell you that an entire source is absent.
Compare the recovered list with the table of contents.

Only basenames are stored in the QR metadata. Two files called
`notes.txt` become `notes.txt` and `notes (2).txt`. The reader refuses
existing destinations. Separate EPUB chapters preserve identical copies.
With loose scans or payloads, identical metadata records count as repeats.
No directory structure is restored.

## The bytes in a QR code

By default each symbol holds up to 1,040 bytes.

| Offset | Bytes | Meaning |
| --- | ---: | --- |
| 0 | 8 | Signed big-endian index |
| 8 | 8 | First eight bytes of the SHA-256 digest of the entire file |
| 16 | Up to 1,024 | UTF-8 YAML metadata at index zero, file data at positive indices |

Group the symbols by digest prefix. Read index zero and discard identical
repeats. Join the data blocks in order starting at one. The final block
has no padding. Check the length and the full SHA-256 digest against the
metadata. An empty file has only a metadata symbol.

The YAML contains `file_name`, `file_bytes`, `timestamp` (UTC),
`sha256`, `dimensions`, `block` and `chunk`. The last two have `size` and
`count` fields. A block holds file data. A chunk includes the header.
The chunk count includes repeated metadata symbols, distributed across
different cells to reduce the chance of losing every copy.

If you change `qr.index_bytes` or `qr.document_bytes`, keep both values.
They appear on the printed metadata page of new books. Give them to the
reader as `--index-bytes` and `--document-bytes`. The binary header has
no version or width fields. Old books that omitted the index or lost
its low bytes can't reliably be reordered. Short digest prefixes can
group unrelated files together. Keep the defaults unless you need
another layout.

## Python API

```python
from pathlib import Path

from hardback.book.hardback import write_book
from hardback.data.spec import BookSpec
from hardback.recover import check_epub, recover_epub

spec = BookSpec(sources=[Path("notes.txt")], outfile=Path("backup.epub"))
archive = write_book(spec)
for record in check_epub(archive):
    print(record.file_name, record.file_bytes, record.sha256)
paths = recover_epub(archive, Path("restored"))
```

`write_book` does the complete job and returns a path. It leaves the
specification unchanged. This replaces the two former `Hardback` classes
and the manual cursor loop. The Python names `epub_options` and
`error_correction` correspond to `options` and `qr.error` in saved specs.

`check_epub` returns a list of verified metadata records, preserving
separate chapters even for identical files. Use `check_payloads` for
an iterable of binary payloads, including the output of `scan_payloads`.
Both checks need the same temporary space as recovery. Recovery already
performs these checks, so you can skip a separate check when restoring.

See the [development notes](plan/issues.md) for checks and limitations
and the [original project notes](UPDATES.rst) for the history.
