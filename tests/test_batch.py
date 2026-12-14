import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from document2md.batch import BatchConverter
from document2md.mineru_server import ENV_VAR as MINERU_API_URL_ENV_VAR


class TestBatchConverterServerLifecycle(unittest.TestCase):
    def setUp(self):
        self._original_env = os.environ.pop(MINERU_API_URL_ENV_VAR, None)
        # __enter__ now checks the mineru backend's dependency, and (for
        # "auto") whether mineru is on PATH, before starting the server;
        # these tests are about the server lifecycle, not that check, so
        # pretend mineru is always present and satisfied.
        self._require_mineru_patcher = patch(
            "document2md.batch._converter._require_mineru", return_value=(3, 4, 5)
        )
        self.mock_require_mineru = self._require_mineru_patcher.start()
        self._which_patcher = patch("document2md.batch.shutil.which", return_value="/usr/bin/mineru")
        self._which_patcher.start()

    def tearDown(self):
        self._require_mineru_patcher.stop()
        self._which_patcher.stop()
        if self._original_env is None:
            os.environ.pop(MINERU_API_URL_ENV_VAR, None)
        else:
            os.environ[MINERU_API_URL_ENV_VAR] = self._original_env

    @patch("document2md.batch.MineruServer")
    def test_enter_starts_a_server_when_none_is_running(self, mock_server_cls):
        mock_server_cls.return_value = MagicMock()

        with BatchConverter():
            mock_server_cls.assert_called_once_with()
            mock_server_cls.return_value.start.assert_called_once()

        mock_server_cls.return_value.stop.assert_called_once()

    @patch("document2md.batch.MineruServer")
    def test_enter_starts_a_tiered_server_on_mineru_4(self, mock_server_cls):
        self.mock_require_mineru.return_value = (4, 4, 6)

        with BatchConverter(mineru_tier="basic"):
            mock_server_cls.assert_called_once_with(tier="basic", mineru_major=4)
            mock_server_cls.return_value.start.assert_called_once()

        mock_server_cls.return_value.stop.assert_called_once()

    @patch("document2md.batch.MineruServer")
    def test_mineru_4_server_defaults_to_the_standard_tier(self, mock_server_cls):
        self.mock_require_mineru.return_value = (4, 4, 6)

        with BatchConverter():
            mock_server_cls.assert_called_once_with(tier="standard", mineru_major=4)

    @patch("document2md.batch.MineruServer")
    def test_mineru_3_server_ignores_the_tier(self, mock_server_cls):
        with BatchConverter(mineru_tier="flash"):
            mock_server_cls.assert_called_once_with()

    @patch("document2md.batch.MineruServer")
    def test_skips_starting_a_server_when_caller_already_has_one(self, mock_server_cls):
        os.environ[MINERU_API_URL_ENV_VAR] = "http://127.0.0.1:9999"

        with BatchConverter():
            mock_server_cls.assert_not_called()


class TestBatchConverterBackend(unittest.TestCase):
    def setUp(self):
        self._original_env = os.environ.pop(MINERU_API_URL_ENV_VAR, None)

    def tearDown(self):
        if self._original_env is None:
            os.environ.pop(MINERU_API_URL_ENV_VAR, None)
        else:
            os.environ[MINERU_API_URL_ENV_VAR] = self._original_env

    def test_unknown_backend_raises_value_error(self):
        with self.assertRaises(ValueError):
            BatchConverter(backend="nope")

    @patch("document2md.batch.MineruServer")
    @patch("document2md.batch._converter._require_mineru")
    def test_unknown_mineru_tier_raises_value_error_before_anything_starts(
        self, mock_require_mineru, mock_server_cls
    ):
        with self.assertRaises(ValueError) as ctx:
            BatchConverter(backend="mineru", mineru_tier="ultra")
        self.assertIn("ultra", str(ctx.exception))
        mock_require_mineru.assert_not_called()
        mock_server_cls.assert_not_called()

    @patch("document2md.batch.MineruServer")
    @patch("document2md.batch._converter._require_mineru", return_value=(3, 4, 5))
    @patch("document2md.batch.shutil.which", return_value="/usr/bin/mineru")
    def test_auto_resolves_to_mineru_when_on_path(self, mock_which, mock_require_mineru, mock_server_cls):
        with BatchConverter(backend="auto") as convert:
            self.assertEqual(convert.backend, "mineru")
        mock_server_cls.return_value.start.assert_called_once()

    @patch("document2md.batch._pymupdf_backend._require_pymupdf")
    @patch("document2md.batch.shutil.which", return_value=None)
    def test_auto_resolves_to_pymupdf_when_mineru_not_on_path(self, mock_which, mock_require_pymupdf):
        with BatchConverter(backend="auto") as convert:
            self.assertEqual(convert.backend, "pymupdf")

    @patch("document2md.batch.MineruServer")
    @patch("document2md.converter._mineru_version", return_value=(5, 0, 0))
    @patch("document2md.converter.shutil.which", return_value="/usr/bin/mineru")
    @patch("document2md.batch.shutil.which", return_value="/usr/bin/mineru")
    def test_auto_raises_when_the_mineru_on_path_is_unsupported(
        self, mock_batch_which, mock_which, mock_version, mock_server_cls
    ):
        # No silent fallback to pymupdf: an unsupported mineru on PATH is an error.
        with self.assertRaises(RuntimeError) as ctx:
            with BatchConverter(backend="auto"):
                pass

        self.assertIn("5.0.0", str(ctx.exception))
        self.assertIn(">=3.4.5,<5", str(ctx.exception))
        mock_server_cls.assert_not_called()

    @patch("document2md.batch.MineruServer")
    @patch("document2md.batch._converter._require_mineru", return_value=(3, 4, 5))
    def test_explicit_mineru_backend(self, mock_require_mineru, mock_server_cls):
        with BatchConverter(backend="mineru") as convert:
            self.assertEqual(convert.backend, "mineru")

    @patch(
        "document2md.batch._converter._require_mineru",
        side_effect=RuntimeError(
            "'mineru' is required for the mineru backend but isn't installed. "
            'Install it with: pip install "document2md[mineru]"'
        ),
    )
    def test_enter_raises_when_mineru_is_missing(self, mock_require_mineru):
        with self.assertRaises(RuntimeError) as ctx:
            with BatchConverter(backend="mineru"):
                pass

        self.assertIn("document2md[mineru]", str(ctx.exception))

    @patch("document2md.batch.MineruServer")
    def test_explicit_pymupdf_backend_never_starts_a_server(self, mock_server_cls):
        with BatchConverter(backend="pymupdf") as convert:
            self.assertEqual(convert.backend, "pymupdf")
        mock_server_cls.assert_not_called()

    @patch(
        "document2md.batch._pymupdf_backend._require_pymupdf",
        side_effect=RuntimeError(
            "'pymupdf4llm' is required for the pymupdf backend but isn't installed. "
            "Install it with: pip install document2md"
        ),
    )
    def test_enter_raises_when_pymupdf_is_missing(self, mock_require_pymupdf):
        with self.assertRaises(RuntimeError) as ctx:
            with BatchConverter(backend="pymupdf"):
                pass

        self.assertIn("pymupdf4llm", str(ctx.exception))


class TestBatchConverterCall(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.outdir = Path(self.tmpdir.name)
        self.pdf_path = self.outdir / "nota-300.pdf"
        self.pdf_path.write_bytes(b"%PDF-1.4 fake")
        self.image_paths = [self.outdir / "nota-200-p1.jpg", self.outdir / "nota-200-p2.jpg"]
        for p in self.image_paths:
            p.write_bytes(b"\xff\xd8\xff fake jpeg")
        # Exercise BatchConverter.__call__ directly, without __enter__'ing it
        # (its own server lifecycle is covered separately above).
        self.converter = BatchConverter()

    def tearDown(self):
        self.tmpdir.cleanup()

    @patch("document2md.converter.convert_to_markdown")
    def test_single_path_goes_through_convert_to_markdown(self, mock_convert):
        dest = self.converter(self.pdf_path, self.outdir, "nota-300.md")

        self.assertEqual(dest, self.outdir / "nota-300.md")
        mock_convert.assert_called_once()
        (pdf_arg, md_arg), _ = mock_convert.call_args
        self.assertEqual(pdf_arg, self.pdf_path)
        self.assertEqual(md_arg, dest)

    @patch("document2md.converter.convert_images_to_markdown")
    def test_list_of_paths_goes_through_convert_images_to_markdown(self, mock_convert):
        dest = self.converter(self.image_paths, self.outdir, "nota-200.md")

        self.assertEqual(dest, self.outdir / "nota-200.md")
        mock_convert.assert_called_once()
        (images_arg, md_arg), _ = mock_convert.call_args
        self.assertEqual(images_arg, self.image_paths)
        self.assertEqual(md_arg, dest)

    @patch("document2md.converter.convert_to_markdown")
    def test_no_titulo_keeps_the_whole_conversion_uncut(self, mock_convert):
        mock_convert.side_effect = lambda pdf, md, **kw: md.write_text(
            "todo el contenido, sin recortar", encoding="utf-8"
        )

        dest = self.converter(self.pdf_path, self.outdir, "nota-300.md")

        self.assertEqual(dest.read_text(encoding="utf-8"), "todo el contenido, sin recortar")

    @patch("document2md.converter.convert_to_markdown")
    def test_titulo_cuts_the_result(self, mock_convert):
        mock_convert.side_effect = lambda pdf, md, **kw: md.write_text(
            "resto de la nota anterior.\n\n"
            "## Acuerdo de regularización de títulos\n\n"
            "Cuerpo del acuerdo.\n\n"
            "## Norma Oficial Mexicana NOM-042-NUCL\n\n"
            "Nota siguiente, excluir.\n",
            encoding="utf-8",
        )

        dest = self.converter(
            self.pdf_path, self.outdir, "nota-300.md",
            "Acuerdo de regularización de títulos",
            "Norma Oficial Mexicana NOM-042-NUCL",
        )

        text = dest.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("## Acuerdo de regularización"))
        self.assertIn("Cuerpo del acuerdo.", text)
        self.assertNotIn("NOM-042-NUCL", text)
        self.assertNotIn("resto de la nota anterior", text)

    @patch("document2md.converter.convert_to_markdown")
    def test_keep_pages_writes_full_uncut_copy_alongside(self, mock_convert):
        mock_convert.side_effect = lambda pdf, md, **kw: md.write_text(
            "## T\n\nCuerpo.\n", encoding="utf-8"
        )

        self.converter(
            self.pdf_path, self.outdir, "nota-300.md", "T", None, keep_pages=True
        )

        self.assertEqual(
            (self.outdir / "nota-300.full.md").read_text(encoding="utf-8"),
            "## T\n\nCuerpo.\n",
        )

    @patch("document2md.converter.convert_to_markdown")
    def test_keep_pages_without_titulo_writes_nothing_extra(self, mock_convert):
        mock_convert.side_effect = lambda pdf, md, **kw: md.write_text(
            "sin recorte", encoding="utf-8"
        )

        self.converter(self.pdf_path, self.outdir, "nota-300.md", keep_pages=True)

        self.assertFalse((self.outdir / "nota-300.full.md").exists())

    @patch("document2md.converter.convert_to_markdown")
    def test_forwards_timeout_and_keep_mineru_output(self, mock_convert):
        self.converter(
            self.pdf_path, self.outdir, "nota-300.md",
            timeout=42, keep_mineru_output=True,
        )

        _, kwargs = mock_convert.call_args
        self.assertEqual(kwargs["timeout"], 42)
        self.assertTrue(kwargs["keep_mineru_output"])

    @patch("document2md.converter.convert_to_markdown")
    def test_forwards_the_default_mineru_tier(self, mock_convert):
        self.converter(self.pdf_path, self.outdir, "nota-300.md")

        self.assertEqual(mock_convert.call_args.kwargs["mineru_tier"], "standard")

    @patch("document2md.converter.convert_to_markdown")
    def test_forwards_mineru_tier_for_a_pdf(self, mock_convert):
        BatchConverter(mineru_tier="basic")(self.pdf_path, self.outdir, "nota-300.md")

        self.assertEqual(mock_convert.call_args.kwargs["mineru_tier"], "basic")

    @patch("document2md.converter.convert_images_to_markdown")
    def test_forwards_mineru_tier_for_images(self, mock_convert):
        BatchConverter(mineru_tier="flash")(self.image_paths, self.outdir, "nota-200.md")

        self.assertEqual(mock_convert.call_args.kwargs["mineru_tier"], "flash")

    @patch("document2md.converter.convert_to_markdown")
    def test_creates_outdir_if_missing(self, mock_convert):
        nested = self.outdir / "no" / "existe" / "aun"
        mock_convert.side_effect = lambda pdf, md, **kw: md.write_text("x", encoding="utf-8")

        dest = self.converter(self.pdf_path, nested, "nota-300.md")

        self.assertTrue(dest.exists())


class TestBatchConverterCallPymupdf(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.outdir = Path(self.tmpdir.name)
        self.pdf_path = self.outdir / "nota-300.pdf"
        self.pdf_path.write_bytes(b"%PDF-1.4 fake")
        self.image_paths = [self.outdir / "nota-200-p1.jpg", self.outdir / "nota-200-p2.jpg"]
        for p in self.image_paths:
            p.write_bytes(b"\xff\xd8\xff fake jpeg")
        # __call__ dispatches on self.backend, normally set by __enter__;
        # set it directly to exercise __call__ without going through the
        # pymupdf dependency check in __enter__.
        self.converter = BatchConverter()
        self.converter.backend = "pymupdf"

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_image_list_raises_ocr_hint(self):
        with self.assertRaises(RuntimeError) as ctx:
            self.converter(self.image_paths, self.outdir, "nota-200.md")
        self.assertIn("document2md[mineru]", str(ctx.exception))

    @patch("document2md.batch._pymupdf_backend.has_text_layer", return_value=False)
    def test_pdf_without_text_layer_raises_ocr_hint(self, mock_has_text_layer):
        with self.assertRaises(RuntimeError) as ctx:
            self.converter(self.pdf_path, self.outdir, "nota-300.md")

        self.assertIn("no embedded text layer", str(ctx.exception))
        self.assertIn("document2md[mineru]", str(ctx.exception))

    @patch("document2md.batch._pymupdf_backend.convert_to_markdown")
    @patch("document2md.batch._pymupdf_backend.has_text_layer", return_value=True)
    def test_pdf_with_text_layer_is_converted(self, mock_has_text_layer, mock_convert):
        mock_convert.side_effect = lambda pdf, md: md.write_text("texto", encoding="utf-8")

        dest = self.converter(self.pdf_path, self.outdir, "nota-300.md")

        self.assertEqual(dest, self.outdir / "nota-300.md")
        mock_convert.assert_called_once_with(self.pdf_path, dest)

    @patch("document2md.batch._pymupdf_backend.convert_to_markdown")
    @patch("document2md.batch._pymupdf_backend.has_text_layer", return_value=True)
    def test_titulo_cropping_still_applies(self, mock_has_text_layer, mock_convert):
        mock_convert.side_effect = lambda pdf, md: md.write_text(
            "resto de la nota anterior.\n\n"
            "## Acuerdo de regularización de títulos\n\n"
            "Cuerpo del acuerdo.\n\n"
            "## Norma Oficial Mexicana NOM-042-NUCL\n\n"
            "Nota siguiente, excluir.\n",
            encoding="utf-8",
        )

        dest = self.converter(
            self.pdf_path, self.outdir, "nota-300.md",
            "Acuerdo de regularización de títulos",
            "Norma Oficial Mexicana NOM-042-NUCL",
        )

        text = dest.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("## Acuerdo de regularización"))
        self.assertNotIn("NOM-042-NUCL", text)


if __name__ == "__main__":
    unittest.main()
