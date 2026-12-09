"""One real, non-mocked mineru conversion of a PDF and of a two-image set.

Every other test mocks the subprocess boundary, so a mineru release that
changes its CLI goes unnoticed (mineru 4 did, issue #11). This one runs the
real thing; it is opt-in because it needs mineru and its ~1.1 GB of models:

    DOCUMENT2MD_MINERU_SMOKE=1 python -m pytest tests -m mineru -v

CI sets the variable on exactly one leg (document2md, Python 3.12).
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

import pymupdf
import pytest

from document2md import converter
from document2md.batch import BatchConverter

LINES = [
    "The quick brown fox jumps over the lazy dog.",
    "Pack my box with five dozen liquor jugs.",
]


def _skip_reason() -> str | None:
    if os.environ.get("DOCUMENT2MD_MINERU_SMOKE") != "1":
        return "set DOCUMENT2MD_MINERU_SMOKE=1 to run the real mineru"
    try:
        converter._require_mineru()
    except RuntimeError as exc:
        return f"no supported mineru: {exc}"
    return None


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@pytest.mark.mineru
class TestMineruSmoke(unittest.TestCase):
    def setUp(self):
        reason = _skip_reason()
        if reason is not None:
            self.skipTest(reason)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.dir = Path(self.tmpdir.name)

        self.pdf_path = self.dir / "smoke.pdf"
        doc = pymupdf.open()
        page = doc.new_page()
        for i, line in enumerate(LINES):
            page.insert_text((72, 100 + 40 * i), line, fontsize=16)
        doc.save(self.pdf_path)
        doc.close()

        # A rendering of the same page, twice, as two "scanned" pages.
        doc = pymupdf.open(self.pdf_path)
        pixmap = doc[0].get_pixmap(dpi=200)
        doc.close()
        self.images = []
        for n in (1, 2):
            path = self.dir / f"page{n}.png"
            pixmap.save(path)
            self.images.append(path)

    def _assert_has_lines(self, md_path: Path, copies: int = 1):
        self.assertTrue(md_path.exists())
        text = _normalize(md_path.read_text(encoding="utf-8"))
        for line in LINES:
            self.assertEqual(text.count(line), copies, f"{line!r} in {text!r}")

    def test_converts_a_pdf_and_a_set_of_images_with_real_mineru(self):
        with BatchConverter(backend="mineru") as convert:
            pdf_md = convert(self.pdf_path, self.dir / "pdf_out", "smoke_pdf.md")
            self._assert_has_lines(pdf_md)

            images_md = convert(self.images, self.dir / "img_out", "smoke_img.md")
            self._assert_has_lines(images_md, copies=2)
