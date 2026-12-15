"""Shell out to mineru to OCR a PDF or a set of scanned page images into
Markdown, then rewrite its raw HTML table fallback into Markdown tables (see
document2md.tables).

Two mineru generations are driven, chosen by the major version `mineru
--version` reports (see `_require_mineru`): mineru 3.x through `mineru -o -p
-b pipeline` (`_run_mineru3`), and mineru 4.x through `mineru-kit parse`
(`_run_mineru4`), whose quality tier is the `mineru_tier` keyword.

Reuses an already-running mineru-api server via MINERU_API_URL when one is
set (see document2md.mineru_server), so a batch of documents shares one warm
server instead of each call starting and stopping its own.
"""
import contextlib
import functools
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from document2md.mineru_server import ENV_VAR as MINERU_API_URL_ENV_VAR
from document2md.mineru_server import MineruServer
from document2md.tables import html_tables_to_markdown

# Some real DOF editions run to hundreds of pages with heavy table content,
# and mineru has been observed to stall indefinitely on a single page/table
# in such cases rather than just running slowly. This bounds how long any
# one conversion is allowed to run before we give up on it.
DEFAULT_TIMEOUT_SECONDS = 3600


def _mineru_out_dir(md_path: Path, keep_mineru_output: bool):
    """Context manager yielding the directory mineru should write its raw
    output (Markdown, layout/model JSON, rendered PDFs...) into.

    Normally that output is only a stepping stone to the Markdown this module
    returns, so it lives in a throwaway temp dir. When `keep_mineru_output` is
    set, callers debugging a bad conversion need to see that raw output
    instead of it vanishing with the temp dir, so it is written to
    `<md stem>_mineru/` next to `md_path` and left there."""
    if keep_mineru_output:
        out_dir = md_path.parent / f"{md_path.stem}_mineru"
        out_dir.mkdir(parents=True, exist_ok=True)
        return contextlib.nullcontext(str(out_dir))
    return tempfile.TemporaryDirectory()


# The mineru releases the backend drives, at run time: 3.x (>=3.4.5) through
# `mineru -o -p -b pipeline`, 4.x through `mineru-kit parse` (mineru 4
# replaced the 3.x CLI). The `mineru` extra in pyproject.toml installs only
# 4.x (`mineru>=4.4.6,<5`); a 3.x already on PATH keeps working. Keep the two
# in step.
MINERU_MIN_VERSION = (3, 4, 5)
MINERU_MAX_VERSION = (5,)  # exclusive
MINERU_SUPPORTED_SPEC = ">=3.4.5,<5"
# mineru 4's install spec, named in the "not supported" message.
MINERU4_INSTALL_SPEC = ">=4.4.6,<5"

# mineru 4's quality tiers (`mineru-kit parse --tier`), cheapest first.
# mineru 3 has a single pipeline and ignores the tier.
MINERU_TIERS = ("flash", "basic", "standard", "advanced")
DEFAULT_MINERU_TIER = "standard"


def _check_mineru_tier(tier: str) -> None:
    """Raise ValueError unless `tier` is one of MINERU_TIERS."""
    if tier not in MINERU_TIERS:
        raise ValueError(
            f"Unknown mineru tier {tier!r}; accepted values: {', '.join(MINERU_TIERS)}"
        )


@functools.lru_cache(maxsize=None)
def _mineru_version(executable: str) -> tuple[int, ...] | None:
    """The version `executable --version` reports, as a tuple of ints, or None
    when it can't be determined (the call fails or its output has no version).

    Cached per executable path, so a batch of documents runs `--version` once
    rather than once per document."""
    try:
        proc = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, timeout=120
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    match = re.search(r"\d+(?:\.\d+)+", f"{proc.stdout}\n{proc.stderr}")
    if match is None:
        return None
    return tuple(int(part) for part in match.group().split("."))


def _require_mineru() -> tuple[int, ...]:
    """Return the version of the `mineru` CLI on PATH, as a tuple of ints, or
    raise RuntimeError with an actionable message if it isn't installed, is a
    version this backend can't drive (anything outside
    MINERU_SUPPORTED_SPEC), or is a mineru 4 without its `mineru-kit`
    command — instead of letting `subprocess.run` fail opaquely.

    The version is checked at run time, not only through the pip pin, because
    mineru is often installed outside document2md's environment (a standalone
    uv tool, say), where the pin protects nothing. Its major version picks the
    driver: 3 → `_run_mineru3`, 4 → `_run_mineru4`."""
    path = shutil.which("mineru")
    if path is None:
        raise RuntimeError(
            "'mineru' is required for the mineru backend but isn't installed. "
            'Install it with: pip install "document2md[mineru]"'
        )
    version = _mineru_version(path)
    if version is None or not MINERU_MIN_VERSION <= version < MINERU_MAX_VERSION:
        found = "unknown version" if version is None else ".".join(map(str, version))
        raise RuntimeError(
            f"mineru {found} at {path} is not supported; document2md's mineru "
            f"backend needs mineru{MINERU_SUPPORTED_SPEC}. Install a supported "
            'version with: pip install "document2md[mineru]" (or, for a '
            f'standalone tool: uv tool install "mineru{MINERU4_INSTALL_SPEC}")'
        )
    if version[0] >= 4 and shutil.which("mineru-kit") is None:
        raise RuntimeError(
            f"mineru {'.'.join(map(str, version))} at {path} has no 'mineru-kit' "
            "command on PATH, which document2md's mineru backend drives on "
            "mineru 4. Reinstall it with: pip install \"document2md[mineru]\""
        )
    return version


def _run_mineru3(input_path: Path, tmp_out: str, timeout: float) -> tuple[str, Path | None]:
    """Run mineru 3's pipeline backend on one input file (PDF or image) inside
    the given temp directory. Returns the raw Markdown text and the directory
    of any figures mineru extracted (or None if there were none).

    Reuses the MINERU_API_URL server if set (see mineru_server.MineruServer),
    so batch conversions don't reload models once per document."""
    api_url = os.environ.get(MINERU_API_URL_ENV_VAR)
    cmd = ["mineru", "-o", tmp_out, "-p", str(input_path), "-b", "pipeline"]
    if api_url:
        cmd += ["--api-url", api_url]
    subprocess.run(cmd, check=True, timeout=timeout)

    auto_dir = Path(tmp_out) / input_path.stem / "auto"
    md_text = (auto_dir / f"{input_path.stem}.md").read_text(encoding="utf-8")
    images_src = auto_dir / "images"
    if images_src.is_dir() and any(images_src.iterdir()):
        return md_text, images_src
    return md_text, None


def _run_mineru4(
    input_path: Path, tmp_out: str, timeout: float, tier: str
) -> tuple[str, Path | None]:
    """Run mineru 4's `mineru-kit parse` at quality `tier` on one input file
    (PDF or image) inside the given temp directory. Returns the raw Markdown
    text and the directory of any figures mineru extracted (or None if there
    were none), like `_run_mineru3`.

    The output is asked for as `-f zip`, not the default `-f markdown`: the
    latter inlines every figure as a `data:` URI, while the zip holds
    `markdown.md` referencing `images/<name>` plus the image files — the
    same `images/…` shape 3.x writes, so the callers' copy-and-rewrite of
    figures is shared. The zip is written and unpacked under
    `<tmp_out>/<input stem>/`.

    Reuses the MINERU_API_URL server if set (`--remote-url`; see
    mineru_server.MineruServer, which on 4.x is started with the same tier
    as its ceiling)."""
    api_url = os.environ.get(MINERU_API_URL_ENV_VAR)
    page_dir = Path(tmp_out) / input_path.stem
    page_dir.mkdir(parents=True, exist_ok=True)
    zip_path = page_dir / f"{input_path.stem}.zip"
    cmd = [
        "mineru-kit", "parse", str(input_path),
        "-o", str(zip_path), "-f", "zip", "--tier", tier,
    ]
    if api_url:
        cmd += ["--remote-url", api_url]
    subprocess.run(cmd, check=True, timeout=timeout)

    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(page_dir)
    md_text = (page_dir / "markdown.md").read_text(encoding="utf-8")
    images_src = page_dir / "images"
    if images_src.is_dir() and any(images_src.iterdir()):
        return md_text, images_src
    return md_text, None


def _run_mineru(
    version: tuple[int, ...], input_path: Path, tmp_out: str, timeout: float, tier: str
) -> tuple[str, Path | None]:
    """Dispatch one input to the driver for mineru `version`'s major version."""
    if version[0] >= 4:
        return _run_mineru4(input_path, tmp_out, timeout, tier)
    return _run_mineru3(input_path, tmp_out, timeout)


def convert_to_markdown(
    pdf_path: Path,
    md_path: Path,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    keep_mineru_output: bool = False,
    mineru_tier: str = DEFAULT_MINERU_TIER,
) -> None:
    """Convert a PDF to Markdown using mineru (its pipeline backend on 3.x,
    `mineru-kit parse` at quality `mineru_tier` on 4.x).

    mineru auto-detects which parts of the document need OCR internally, so
    this handles both born-digital and scanned DOF editions, and produces
    much cleaner Markdown (real paragraphs, accurate headings) than plain
    text-layer extraction — at the cost of being far slower (mineru runs
    real layout/OCR models even on already-digital text).

    Complex tables, which mineru emits as raw HTML, are rewritten to Markdown
    tables (see tables.html_tables_to_markdown) so the output is Markdown all
    the way through.

    If MINERU_API_URL is set (see mineru_server.MineruServer), reuses that
    already-running server instead of letting mineru spin up (and tear down)
    its own temporary one for this single call — this is what lets a batch
    of documents avoid reloading the models once per document.

    `keep_mineru_output` writes mineru's raw output (its own Markdown, layout
    JSON, rendered layout/model PDFs...) to `<md stem>_mineru/` next to
    `md_path` instead of a temp dir that disappears at the end of the call —
    useful when a conversion looks wrong and mineru's own read of the page is
    the first thing worth inspecting.

    `mineru_tier` is one of MINERU_TIERS (anything else raises ValueError
    before mineru runs); mineru 3, which has a single pipeline, ignores it.

    Raises subprocess.TimeoutExpired if mineru doesn't finish within
    `timeout` seconds — callers doing batch work should catch this and skip
    the offending document rather than let one stuck conversion block an
    entire run."""
    _check_mineru_tier(mineru_tier)
    version = _require_mineru()

    with _mineru_out_dir(md_path, keep_mineru_output) as tmp_out:
        md_text, images_src = _run_mineru(version, pdf_path, tmp_out, timeout, mineru_tier)
        if images_src is not None:
            images_dirname = f"{pdf_path.stem}_images"
            shutil.copytree(
                images_src, md_path.parent / images_dirname, dirs_exist_ok=True
            )
            md_text = md_text.replace("](images/", f"]({images_dirname}/")

        md_path.write_text(html_tables_to_markdown(md_text), encoding="utf-8")


def convert_images_to_markdown(
    image_paths: list[Path],
    md_path: Path,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    keep_mineru_output: bool = False,
    mineru_tier: str = DEFAULT_MINERU_TIER,
) -> None:
    """Convert one or more scanned page images into a single Markdown document.

    This is the OCR path for notes that come as scanned pages rather than
    digital text — e.g. the JPEGs downloaded by dofjson's
    download_nota_imagenes(). Each image is OCR'd with the same mineru
    pipeline backend as convert_to_markdown() and the results are
    concatenated in the order given (page order), so a note spanning several
    pages becomes one continuous Markdown file.

    Complex tables mineru emits as raw HTML are rewritten to Markdown tables
    (see tables.html_tables_to_markdown), like convert_to_markdown().

    The page images typically hold more than the note of interest (a page can
    start or end mid-note); callers wanting only one note should slice the
    result afterwards — see cutter.cut_markdown_by_titles(), or use
    BatchConverter, which does the cut inline.

    Figures mineru extracts from a page are copied next to the output under
    `<md stem>_images/<image stem>/` (namespaced per page so figures from
    different pages can't collide), and their Markdown references rewritten to
    match. Raises subprocess.TimeoutExpired like convert_to_markdown().

    `keep_mineru_output`, like in convert_to_markdown(), keeps mineru's raw
    per-page output instead of discarding it — each page lands in its own
    `<md stem>_mineru/<image stem>/` subdirectory, mirroring how the
    extracted figures are namespaced per page. `mineru_tier` is validated and
    used (4.x) or ignored (3.x) as in convert_to_markdown().

    A note spanning several pages OCRs each page with a separate `mineru`
    invocation; left alone, that means reloading mineru's layout/OCR models
    once per page. When MINERU_API_URL isn't already set (i.e. no caller is
    already running a batch server across multiple notes) and there's more
    than one page, this starts a MineruServer for the duration of the loop
    so all of this note's pages share one already-warm server instead of
    each page starting and stopping its own (on 4.x, with `mineru_tier` as
    its tier ceiling)."""
    _check_mineru_tier(mineru_tier)
    version = _require_mineru()
    image_paths = [Path(p) for p in image_paths]
    if not image_paths:
        raise ValueError("convert_images_to_markdown requires at least one image path")

    images_dirname = f"{md_path.stem}_images"
    parts = []
    needs_server = len(image_paths) > 1 and MINERU_API_URL_ENV_VAR not in os.environ
    if not needs_server:
        server = contextlib.nullcontext()
    elif version[0] >= 4:
        server = MineruServer(tier=mineru_tier, mineru_major=version[0])
    else:
        server = MineruServer()
    with server, _mineru_out_dir(md_path, keep_mineru_output) as tmp_out:
        for image_path in image_paths:
            md_text, images_src = _run_mineru(
                version, image_path, tmp_out, timeout, mineru_tier
            )
            if images_src is not None:
                page_dest = md_path.parent / images_dirname / image_path.stem
                shutil.copytree(images_src, page_dest, dirs_exist_ok=True)
                md_text = md_text.replace(
                    "](images/", f"]({images_dirname}/{image_path.stem}/"
                )
            parts.append(md_text.strip())

    md_path.write_text(
        html_tables_to_markdown("\n\n".join(parts)) + "\n", encoding="utf-8"
    )
