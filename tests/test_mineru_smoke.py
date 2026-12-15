"""One real, non-mocked mineru conversion of a PDF and of a two-image set.

Every other test mocks the subprocess boundary, so a mineru release that
changes its CLI goes unnoticed (mineru 4 did, issue #11). This one runs the
real thing, against whichever supported mineru `_require_mineru()` finds on
PATH (3.x or 4.x, issue #13), and reports the version it found. It is opt-in
because it needs mineru and its models:

    DOCUMENT2MD_MINERU_SMOKE=1 python -m pytest tests -m mineru -v -s

It asks for mineru 4's `basic` tier explicitly, for speed: `basic` needs only
mineru 4's ~226 MB of ONNX models and runs in seconds on a CPU, while the
product default, `standard`, pulls a 1.2 GB VLM. mineru 3 ignores the tier
(and needs its own ~1.1 GB of models).

CI runs it twice, in parallel: on the `document2md` / Python 3.12 leg against
the mineru 4 the extra installs, and in the `mineru3-smoke` job against
mineru 3.
"""
import os
import re
import shutil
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


def _detected_mineru() -> str:
    """The version and path of the mineru this test runs against."""
    version = ".".join(map(str, converter._require_mineru()))
    return f"mineru {version} at {shutil.which('mineru')}"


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
        self.mineru = _detected_mineru()
        print(f"\nsmoke test against {self.mineru}")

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
        self.assertTrue(md_path.exists(), f"{md_path} missing ({self.mineru})")
        text = _normalize(md_path.read_text(encoding="utf-8"))
        for line in LINES:
            self.assertEqual(
                text.count(line), copies, f"{line!r} in {text!r} ({self.mineru})"
            )

    def test_converts_a_pdf_and_a_set_of_images_with_real_mineru(self):
        with BatchConverter(backend="mineru", mineru_tier="basic") as convert:
            pdf_md = convert(self.pdf_path, self.dir / "pdf_out", "smoke_pdf.md")
            self._assert_has_lines(pdf_md)

            images_md = convert(self.images, self.dir / "img_out", "smoke_img.md")
            self._assert_has_lines(images_md, copies=2)
