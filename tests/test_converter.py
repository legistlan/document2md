import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from document2md.converter import (
    DEFAULT_TIMEOUT_SECONDS,
    _mineru_version,
    _require_mineru,
    convert_images_to_markdown,
    convert_to_markdown,
)
from document2md.mineru_server import ENV_VAR as MINERU_API_URL_ENV_VAR


def _fake_mineru_run(cmd, check, timeout=None):
    """Simulates mineru writing its output layout under the -o directory."""
    outdir = Path(cmd[cmd.index("-o") + 1])
    pdf_path = Path(cmd[cmd.index("-p") + 1])
    auto_dir = outdir / pdf_path.stem / "auto"
    auto_dir.mkdir(parents=True)
    (auto_dir / f"{pdf_path.stem}.md").write_text(
        "# Title\n\n![](images/abc123.jpg)\n", encoding="utf-8"
    )
    images_dir = auto_dir / "images"
    images_dir.mkdir()
    (images_dir / "abc123.jpg").write_bytes(b"fake-image-bytes")


def _fake_mineru_run_with_html_table(cmd, check, timeout=None):
    """Simulates mineru emitting a complex table as raw HTML (its real
    fallback), so we can check document2md rewrites it to a Markdown table."""
    outdir = Path(cmd[cmd.index("-o") + 1])
    input_path = Path(cmd[cmd.index("-p") + 1])
    auto_dir = outdir / input_path.stem / "auto"
    auto_dir.mkdir(parents=True)
    (auto_dir / f"{input_path.stem}.md").write_text(
        "# Título\n\n<table><tr><td>Apartado</td><td>Págs.</td></tr>"
        "<tr><td>COMPETENCIA</td><td>13-14</td></tr></table>\n",
        encoding="utf-8",
    )


def _fake_mineru_run_text_only(cmd, check, timeout=None):
    """Like _fake_mineru_run but with no extracted figures; the Markdown text
    is derived from the input stem so multi-image output order is checkable."""
    outdir = Path(cmd[cmd.index("-o") + 1])
    input_path = Path(cmd[cmd.index("-p") + 1])
    auto_dir = outdir / input_path.stem / "auto"
    auto_dir.mkdir(parents=True)
    (auto_dir / f"{input_path.stem}.md").write_text(
        f"# OCR of {input_path.stem}\n", encoding="utf-8"
    )


class TestConvertToMarkdown(unittest.TestCase):
    def setUp(self):
        # _require_mineru also checks the version `mineru --version` reports;
        # these tests are about conversion, not that gate (see
        # TestMineruVersionGate), so pretend a supported mineru is installed.
        version_patcher = patch(
            "document2md.converter._mineru_version", return_value=(3, 4, 5)
        )
        version_patcher.start()
        self.addCleanup(version_patcher.stop)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.pdf_path = Path(self.tmpdir.name) / "02011980-MAT.pdf"
        self.pdf_path.write_bytes(b"%PDF-1.4 fake")
        self.md_path = Path(self.tmpdir.name) / "02011980-MAT.md"

    def tearDown(self):
        self.tmpdir.cleanup()

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_invokes_mineru_with_pipeline_backend(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[0], "mineru")
        self.assertIn("-b", cmd)
        self.assertEqual(cmd[cmd.index("-b") + 1], "pipeline")
        self.assertEqual(cmd[cmd.index("-p") + 1], str(self.pdf_path))

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_mineru_3_argv_is_unchanged_and_ignores_the_tier(self, mock_which, mock_run):
        with patch.dict(os.environ, {MINERU_API_URL_ENV_VAR: "http://127.0.0.1:9999"}):
            convert_to_markdown(self.pdf_path, self.md_path, mineru_tier="flash")

        cmd = mock_run.call_args[0][0]
        self.assertEqual(
            cmd,
            [
                "mineru", "-o", cmd[2], "-p", str(self.pdf_path), "-b", "pipeline",
                "--api-url", "http://127.0.0.1:9999",
            ],
        )

    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_rejects_an_unknown_tier_before_running_mineru(self, mock_which):
        with patch("document2md.converter.subprocess.run") as mock_run:
            with self.assertRaises(ValueError) as ctx:
                convert_to_markdown(self.pdf_path, self.md_path, mineru_tier="ultra")
        self.assertIn("ultra", str(ctx.exception))
        mock_run.assert_not_called()

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_relocates_images_next_to_output(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        images_dir = self.md_path.parent / "02011980-MAT_images"
        self.assertTrue((images_dir / "abc123.jpg").exists())
        self.assertIn(
            "](02011980-MAT_images/abc123.jpg)", self.md_path.read_text(encoding="utf-8")
        )

    @patch("document2md.converter.shutil.which", return_value=None)
    def test_raises_clear_error_when_mineru_missing(self, mock_which):
        with self.assertRaises(RuntimeError) as ctx:
            convert_to_markdown(self.pdf_path, self.md_path)
        self.assertIn("document2md[mineru]", str(ctx.exception))

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_with_html_table)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_rewrites_html_tables_to_markdown(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        text = self.md_path.read_text(encoding="utf-8")
        self.assertNotIn("<table>", text)
        self.assertIn("| Apartado | Págs. |", text)
        self.assertIn("| COMPETENCIA | 13-14 |", text)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_omits_api_url_when_env_var_unset(self, mock_which, mock_run):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(MINERU_API_URL_ENV_VAR, None)
            convert_to_markdown(self.pdf_path, self.md_path)

        cmd = mock_run.call_args[0][0]
        self.assertNotIn("--api-url", cmd)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_passes_api_url_when_env_var_set(self, mock_which, mock_run):
        with patch.dict(os.environ, {MINERU_API_URL_ENV_VAR: "http://127.0.0.1:9999"}):
            convert_to_markdown(self.pdf_path, self.md_path)

        cmd = mock_run.call_args[0][0]
        self.assertIn("--api-url", cmd)
        self.assertEqual(cmd[cmd.index("--api-url") + 1], "http://127.0.0.1:9999")

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_passes_default_timeout_to_subprocess(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        self.assertEqual(mock_run.call_args.kwargs["timeout"], DEFAULT_TIMEOUT_SECONDS)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_passes_custom_timeout_to_subprocess(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path, timeout=42)

        self.assertEqual(mock_run.call_args.kwargs["timeout"], 42)

    @patch(
        "document2md.converter.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="mineru", timeout=3600),
    )
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_propagates_timeout_expired(self, mock_which, mock_run):
        with self.assertRaises(subprocess.TimeoutExpired):
            convert_to_markdown(self.pdf_path, self.md_path)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_discards_mineru_output_by_default(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        self.assertFalse((self.md_path.parent / "02011980-MAT_mineru").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_keeps_mineru_output_when_requested(self, mock_which, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path, keep_mineru_output=True)

        mineru_dir = self.md_path.parent / "02011980-MAT_mineru"
        self.assertTrue(
            (mineru_dir / "02011980-MAT" / "auto" / "02011980-MAT.md").exists()
        )


class TestConvertImagesToMarkdown(unittest.TestCase):
    def setUp(self):
        version_patcher = patch(
            "document2md.converter._mineru_version", return_value=(3, 4, 5)
        )
        version_patcher.start()
        self.addCleanup(version_patcher.stop)
        self.tmpdir = tempfile.TemporaryDirectory()
        self.md_path = Path(self.tmpdir.name) / "nota-5793654.md"
        self.images = [
            Path(self.tmpdir.name) / "nota-5793654-20260715-080-U-000.jpg",
            Path(self.tmpdir.name) / "nota-5793654-20260715-081-U-000.jpg",
        ]
        for img in self.images:
            img.write_bytes(b"\xff\xd8\xff fake jpeg")

        # Tests exercising the OCR path itself shouldn't spin up a real
        # mineru-api process, so replace MineruServer with a stand-in and
        # make sure no leftover MINERU_API_URL from another test leaks in.
        mineru_server_patcher = patch("document2md.converter.MineruServer")
        self.mock_mineru_server_cls = mineru_server_patcher.start()
        self.mock_mineru_server_cls.return_value = MagicMock()
        self.addCleanup(mineru_server_patcher.stop)
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        os.environ.pop(MINERU_API_URL_ENV_VAR, None)
        self.addCleanup(env_patcher.stop)

    def tearDown(self):
        self.tmpdir.cleanup()

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_ocrs_each_image_and_concatenates_in_order(self, mock_which, mock_run):
        convert_images_to_markdown(self.images, self.md_path)

        self.assertEqual(mock_run.call_count, 2)
        text = self.md_path.read_text(encoding="utf-8")
        first = text.index("nota-5793654-20260715-080-U-000")
        second = text.index("nota-5793654-20260715-081-U-000")
        self.assertLess(first, second)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_namespaces_extracted_figures_per_page(self, mock_which, mock_run):
        convert_images_to_markdown(self.images, self.md_path)

        text = self.md_path.read_text(encoding="utf-8")
        # Each page's figures live under nota-5793654_images/<image stem>/ so
        # same-named figures from different pages cannot collide.
        for img in self.images:
            self.assertTrue(
                (self.md_path.parent / "nota-5793654_images" / img.stem / "abc123.jpg").exists()
            )
            self.assertIn(f"](nota-5793654_images/{img.stem}/abc123.jpg)", text)

    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_rejects_empty_image_list(self, mock_which):
        with self.assertRaises(ValueError):
            convert_images_to_markdown([], self.md_path)

    @patch("document2md.converter.shutil.which", return_value=None)
    def test_raises_when_mineru_missing(self, mock_which):
        with self.assertRaises(RuntimeError) as ctx:
            convert_images_to_markdown(self.images, self.md_path)
        self.assertIn("document2md[mineru]", str(ctx.exception))

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_discards_mineru_output_by_default(self, mock_which, mock_run):
        convert_images_to_markdown(self.images, self.md_path)

        self.assertFalse((self.md_path.parent / "nota-5793654_mineru").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_keeps_mineru_output_per_page_when_requested(self, mock_which, mock_run):
        convert_images_to_markdown(self.images, self.md_path, keep_mineru_output=True)

        mineru_dir = self.md_path.parent / "nota-5793654_mineru"
        for img in self.images:
            self.assertTrue((mineru_dir / img.stem / "auto" / f"{img.stem}.md").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_keeps_one_mineru_server_alive_for_all_pages(self, mock_which, mock_run):
        # A multi-page note used to start/stop mineru's own temporary server
        # once per page (see issue #84); it should now share a single
        # MineruServer across the whole page loop instead.
        convert_images_to_markdown(self.images, self.md_path)

        self.mock_mineru_server_cls.assert_called_once_with()
        server = self.mock_mineru_server_cls.return_value
        server.__enter__.assert_called_once()
        server.__exit__.assert_called_once()
        self.assertEqual(mock_run.call_count, len(self.images))

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_skips_mineru_server_for_a_single_page(self, mock_which, mock_run):
        # A one-page note has nothing to share a server across, so it should
        # behave like before: no extra server is started.
        convert_images_to_markdown(self.images[:1], self.md_path)

        self.mock_mineru_server_cls.assert_not_called()

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru_run_text_only)
    @patch("document2md.converter.shutil.which", return_value="/usr/local/bin/mineru")
    def test_skips_mineru_server_when_caller_already_running_one(self, mock_which, mock_run):
        # If a caller is already batching multiple notes under its own
        # MineruServer (MINERU_API_URL set), this shouldn't start a nested
        # one on top of it.
        with patch.dict(os.environ, {MINERU_API_URL_ENV_VAR: "http://127.0.0.1:9999"}):
            convert_images_to_markdown(self.images, self.md_path)

        self.mock_mineru_server_cls.assert_not_called()
        cmd = mock_run.call_args[0][0]
        self.assertIn("--api-url", cmd)


if __name__ == "__main__":
    unittest.main()


def _version_run(stdout="", stderr="", returncode=0):
    return MagicMock(return_value=MagicMock(stdout=stdout, stderr=stderr, returncode=returncode))


class TestMineruVersionGate(unittest.TestCase):
    def setUp(self):
        _mineru_version.cache_clear()
        self.addCleanup(_mineru_version.cache_clear)
        which_patcher = patch(
            "document2md.converter.shutil.which", return_value="/usr/local/bin/mineru"
        )
        which_patcher.start()
        self.addCleanup(which_patcher.stop)

    def _check(self, **run_kwargs):
        with patch("document2md.converter.subprocess.run", _version_run(**run_kwargs)) as run:
            _require_mineru()
        return run

    def test_accepts_the_minimum_supported_version(self):
        self._check(stdout="mineru, version 3.4.5\n")

    def test_accepts_a_later_3x_version(self):
        self._check(stdout="mineru, version 3.5.0\n")

    def test_accepts_version_printed_on_stderr(self):
        self._check(stderr="mineru, version 3.4.5\n")

    def test_accepts_mineru_4(self):
        for found in ("4.0.0", "4.4.6"):
            _mineru_version.cache_clear()
            with self.subTest(found=found):
                self._check(stdout=f"MinerU version: {found}\nPython version: 3.12.14\n")

    def test_returns_the_detected_version(self):
        with patch(
            "document2md.converter.subprocess.run",
            _version_run(stdout="MinerU version: 4.4.6\nPython version: 3.12.14\n"),
        ):
            self.assertEqual(_require_mineru(), (4, 4, 6))
        _mineru_version.cache_clear()
        with patch(
            "document2md.converter.subprocess.run",
            _version_run(stdout="mineru, version 3.4.5\n"),
        ):
            self.assertEqual(_require_mineru(), (3, 4, 5))

    def test_rejects_mineru_5(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._check(stdout="MinerU version: 5.0.0\n")
        message = str(ctx.exception)
        self.assertIn("5.0.0", message)
        self.assertIn(">=3.4.5,<5", message)
        self.assertIn("/usr/local/bin/mineru", message)
        self.assertIn("document2md[mineru]", message)
        self.assertIn('uv tool install "mineru>=4.4.6,<5"', message)

    def test_rejects_mineru_4_without_mineru_kit(self):
        which = {"mineru": "/usr/local/bin/mineru", "mineru-kit": None}
        with patch("document2md.converter.shutil.which", side_effect=which.get):
            with self.assertRaises(RuntimeError) as ctx:
                self._check(stdout="MinerU version: 4.4.6\n")
        self.assertIn("mineru-kit", str(ctx.exception))
        self.assertIn("4.4.6", str(ctx.exception))

    def test_mineru_3_does_not_need_mineru_kit(self):
        which = {"mineru": "/usr/local/bin/mineru", "mineru-kit": None}
        with patch("document2md.converter.shutil.which", side_effect=which.get):
            self._check(stdout="mineru, version 3.4.5\n")

    def test_rejects_a_version_below_the_minimum(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._check(stdout="mineru, version 3.4.4\n")
        self.assertIn("3.4.4", str(ctx.exception))
        self.assertIn(">=3.4.5,<5", str(ctx.exception))

    def test_rejects_unparsable_output(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._check(stdout="no digits here\n")
        self.assertIn("unknown version", str(ctx.exception))
        self.assertIn(">=3.4.5,<5", str(ctx.exception))

    def test_rejects_a_failing_version_call(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._check(stdout="mineru, version 3.4.5\n", returncode=2)
        self.assertIn("unknown version", str(ctx.exception))

    def test_rejects_when_the_version_call_cannot_run(self):
        for exc in (OSError("boom"), subprocess.TimeoutExpired("mineru", 120)):
            _mineru_version.cache_clear()
            with self.subTest(exc=type(exc).__name__):
                with patch("document2md.converter.subprocess.run", side_effect=exc):
                    with self.assertRaises(RuntimeError) as ctx:
                        _require_mineru()
                self.assertIn("unknown version", str(ctx.exception))

    def test_runs_version_once_per_executable(self):
        with patch(
            "document2md.converter.subprocess.run",
            _version_run(stdout="mineru, version 3.4.5\n"),
        ) as run:
            _require_mineru()
            _require_mineru()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args[0][0], ["/usr/local/bin/mineru", "--version"])


def _fake_mineru4_run(cmd, check, timeout=None, figure=True):
    """Simulates `mineru-kit parse <input> -o <x>.zip -f zip`: a zip holding
    markdown.md, which references its figure as images/<name>, plus the
    figure and mineru's JSON side files (the layout recorded in issue #13)."""
    zip_path = Path(cmd[cmd.index("-o") + 1])
    input_path = Path(cmd[2])
    body = f"# OCR of {input_path.stem}\n"
    with zipfile.ZipFile(zip_path, "w") as archive:
        if figure:
            body += "\n![](images/page_0_image_1.jpg)\n"
            archive.writestr("images/page_0_image_1.jpg", b"fake-image-bytes")
        archive.writestr("markdown.md", body)
        archive.writestr("middle_json.json", "{}")
        archive.writestr("structured_content.json", "{}")


def _fake_mineru4_run_text_only(cmd, check, timeout=None):
    _fake_mineru4_run(cmd, check, timeout, figure=False)


class TestMineru4Driver(unittest.TestCase):
    """The mineru 4 path: `mineru-kit parse`, chosen by the detected major version."""

    def setUp(self):
        version_patcher = patch(
            "document2md.converter._mineru_version", return_value=(4, 4, 6)
        )
        version_patcher.start()
        self.addCleanup(version_patcher.stop)
        which_patcher = patch(
            "document2md.converter.shutil.which", return_value="/usr/local/bin/mineru"
        )
        which_patcher.start()
        self.addCleanup(which_patcher.stop)
        mineru_server_patcher = patch("document2md.converter.MineruServer")
        self.mock_mineru_server_cls = mineru_server_patcher.start()
        self.mock_mineru_server_cls.return_value = MagicMock()
        self.addCleanup(mineru_server_patcher.stop)
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        os.environ.pop(MINERU_API_URL_ENV_VAR, None)
        self.addCleanup(env_patcher.stop)

        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.dir = Path(self.tmpdir.name)
        self.pdf_path = self.dir / "02011980-MAT.pdf"
        self.pdf_path.write_bytes(b"%PDF-1.4 fake")
        self.md_path = self.dir / "02011980-MAT.md"
        self.images = [self.dir / "page-080.jpg", self.dir / "page-081.jpg"]
        for img in self.images:
            img.write_bytes(b"\xff\xd8\xff fake jpeg")

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_runs_mineru_kit_parse_with_the_default_tier(self, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[:3], ["mineru-kit", "parse", str(self.pdf_path)])
        self.assertTrue(cmd[cmd.index("-o") + 1].endswith(".zip"))
        self.assertEqual(cmd[cmd.index("-f") + 1], "zip")
        self.assertEqual(cmd[cmd.index("--tier") + 1], "standard")
        self.assertNotIn("--remote-url", cmd)
        self.assertNotIn("-b", cmd)
        self.assertEqual(mock_run.call_args.kwargs, {"check": True, "timeout": DEFAULT_TIMEOUT_SECONDS})

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_passes_the_requested_tier(self, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path, mineru_tier="basic", timeout=42)

        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[cmd.index("--tier") + 1], "basic")
        self.assertEqual(mock_run.call_args.kwargs["timeout"], 42)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_passes_remote_url_when_a_server_is_running(self, mock_run):
        os.environ[MINERU_API_URL_ENV_VAR] = "http://127.0.0.1:9999"
        convert_to_markdown(self.pdf_path, self.md_path)

        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[cmd.index("--remote-url") + 1], "http://127.0.0.1:9999")
        self.assertNotIn("--api-url", cmd)

    @patch("document2md.converter.subprocess.run")
    def test_rejects_an_unknown_tier_before_running_mineru(self, mock_run):
        for convert, source in (
            (convert_to_markdown, self.pdf_path),
            (convert_images_to_markdown, self.images),
        ):
            with self.subTest(convert=convert.__name__):
                with self.assertRaises(ValueError):
                    convert(source, self.md_path, mineru_tier="ultra")
        mock_run.assert_not_called()

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_pdf_figures_are_copied_and_references_rewritten(self, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        text = self.md_path.read_text(encoding="utf-8")
        self.assertIn("# OCR of 02011980-MAT", text)
        self.assertIn("](02011980-MAT_images/page_0_image_1.jpg)", text)
        self.assertTrue((self.dir / "02011980-MAT_images" / "page_0_image_1.jpg").exists())
        self.assertFalse((self.dir / "02011980-MAT_mineru").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_keeps_mineru_4_output_when_requested(self, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path, keep_mineru_output=True)

        page_dir = self.dir / "02011980-MAT_mineru" / "02011980-MAT"
        self.assertTrue((page_dir / "02011980-MAT.zip").exists())
        self.assertTrue((page_dir / "markdown.md").exists())
        self.assertTrue((page_dir / "middle_json.json").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run_text_only)
    def test_no_figures_means_no_images_dir(self, mock_run):
        convert_to_markdown(self.pdf_path, self.md_path)

        self.assertFalse((self.dir / "02011980-MAT_images").exists())

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run)
    def test_images_are_concatenated_and_figures_namespaced_per_page(self, mock_run):
        md_path = self.dir / "nota.md"
        convert_images_to_markdown(self.images, md_path, mineru_tier="flash")

        self.assertEqual(mock_run.call_count, 2)
        for call in mock_run.call_args_list:
            cmd = call[0][0]
            self.assertEqual(cmd[:2], ["mineru-kit", "parse"])
            self.assertEqual(cmd[cmd.index("--tier") + 1], "flash")
        text = md_path.read_text(encoding="utf-8")
        self.assertLess(text.index("OCR of page-080"), text.index("OCR of page-081"))
        for img in self.images:
            self.assertTrue((self.dir / "nota_images" / img.stem / "page_0_image_1.jpg").exists())
            self.assertIn(f"](nota_images/{img.stem}/page_0_image_1.jpg)", text)

    @patch("document2md.converter.subprocess.run", side_effect=_fake_mineru4_run_text_only)
    def test_multi_page_server_gets_the_tier(self, mock_run):
        convert_images_to_markdown(self.images, self.dir / "nota.md", mineru_tier="basic")

        self.mock_mineru_server_cls.assert_called_once_with(tier="basic", mineru_major=4)

    @patch(
        "document2md.converter.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, ["mineru-kit", "parse"]),
    )
    def test_a_failing_parse_raises(self, mock_run):
        with self.assertRaises(subprocess.CalledProcessError):
            convert_to_markdown(self.pdf_path, self.md_path)

