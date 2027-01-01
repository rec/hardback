# Features for printable backups

I'd start with a way to check a backup without restoring it. Then I'd
make it easier to find a bad scan and to try out a layout on paper.
These proposed features use the [existing QR format](../README.md#the-bytes-in-a-qr-code).

## 1. Check a backup without writing out the files

Before printing a book, I'd like to know that Hardback can read every
file back out of it. The writer checks the ZIP and its contents, but it
doesn't decode the QR images. Today you can restore the book into a
scratch directory and throw the files away.

Give `hardback-recover` a choice between `--check` and `--output-dir`.

```sh
hardback-recover --check --epub album.epub
hardback-recover --check --scans front.png back.png
```

Use the same reader for checking and restoring, including raw payloads
and custom header widths. Stop after verification. The temporary file
for decoded blocks is still needed. A Python caller should be able to
get the same results without parsing terminal output.

Report each file's name, byte count and SHA-256 on success. On failure,
identify the source and what went wrong. Return a failing exit status
if any check fails, including when nothing decodes. That lets someone
who makes books regularly check each one in a script.

**What does a pass mean?** For an EPUB, account for every declared QR
chapter, including two chapters with identical contents. For loose scans,
say how many files were verified and remind the reader to compare the
list with the printed contents. If every sheet for one file is missing,
the remaining scans give no hint that it ever existed.

Test with the [2019 book](../images/laser.epub) and a valid ZIP containing
a readable QR code with the wrong data. Checking and restoring must agree
on the digest failure. Checking must leave no restored files behind.

## 2. Tell me which sheet to scan again

“Missing block 35” is useful to the decoder. What I want at the scanner
is “Find grid 2 of 8 for notes.txt.” This would cover the useful part of
[headers and footers](https://github.com/rec/hardback/issues/16) and
[page numbers](https://github.com/rec/hardback/issues/21).

Print a short label with each QR grid. Give the source number and name,
a short digest prefix, the grid number within that source and the range
of data blocks on the grid. Mark a grid containing only metadata as such.
The prefix helps distinguish two editions of
the same file. Number grids rather than sheets of paper because an EPUB
reader decides where the page breaks go.

Use the writer's placement rules to add grid numbers to missing-block
reports from both checking and recovery. A 5 by 7 grid starts with
metadata and holds data blocks 1 through 34. Block 35 starts the second
grid. Later grids may include another copy of the metadata. Dividing a
block number by 35 will eventually send someone to the wrong sheet.

Keep the block numbers in the report. If the metadata is missing or the
layout is uncertain, report what is known without guessing a grid.
For a scan with no readable symbols, give the scan filename.

Test by dropping a grid after a metadata repeat, then adding its scan
back out of order. The report should point to the printed label and the
second attempt should restore the original bytes. Check print preview
and a physical sample for detached labels, clipped borders and split rows.

## 3. Make a one-grid print sample

The [printing advice](../README.md#recover-a-book-from-paper) asks people
to try their equipment first. A tiny text file leaves most of the grid
blank, so it won't reveal a clipped bottom row or a hard-to-read corner.

Start with a downloadable sample EPUB made by the ordinary writer at
the default settings. Include a short instruction to print it
at the intended scale, scan it and run `hardback-recover --check` on the
scan. No private source data, covers or thumbnails should go into it.

For the default layout, use one metadata symbol and 34 full data blocks.
Use varied binary data so the codes differ. If people regularly change
the grid dimensions or QR settings, let them generate a sample from
their spec. Explain why a single-cell grid can't test both metadata and
data in one go.

Check that the sample fills the grid and round-trips through the normal
reader. Try it on paper before recommending a layout. A successful scan
tests that combination of reader, printer, paper and scanner. It can't
guarantee the rest of the book will survive.

## Where I'd stop

I'd defer [whole-file error correction](https://github.com/rec/hardback/issues/1)
until we've seen which losses people can't fix by rescanning. It could
save a damaged book, but it costs paper and needs a recovery convention
that future readers will understand.
