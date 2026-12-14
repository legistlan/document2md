# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with
code in this repository.

## What this is

`document2md` converts a PDF, or an ordered set of scanned page images, into
Markdown, via one of two backends: [mineru](https://github.com/opendatalab/MinerU)
(OCR and layout analysis, for scanned pages) or
[pymupdf4llm](https://github.com/pymupdf/RAG) (reading a born-digital PDF's own
embedded text layer, no OCR needed — see `document2md/pymupdf_backend.py`).
Its own contribution is:

- keeping mineru's `mineru-api` server warm across a batch of documents
  (`BatchConverter`), instead of paying its startup and model-loading cost
  once per document;
- resolving which backend converts a given document (`BatchConverter`'s
  `backend=`/the CLI's `--backend`; see the seam bullet below) and rejecting,
  rather than silently OCR-falling-back on, input the resolved backend can't
  handle;
- stitching the OCR of several page images of the same document into one
  continuous Markdown document;
- rewriting the raw HTML tables mineru falls back to (rowspan/colspan) into
  Markdown tables, so the output is Markdown all the way through;
- cropping the result down to one section, by locating its title and the next
  one's title in the OCR'd text (`cutter`) — a scanned page usually holds the
  tail of one document and the head of the next.

The `mineru` extra installs mineru 4 (`mineru>=4.4.6,<5`), but at run time
the backend accepts any `mineru` on `PATH` in `>=3.4.5,<5`
(`converter._require_mineru`, which returns the version) and dispatches by its
major version: 3.x through `mineru -o -p -b pipeline` (`_run_mineru3`,
unchanged since issue #11), 4.x through `mineru-kit parse -f zip --tier`
(`_run_mineru4`). `mineru_tier`/`--mineru-tier` (default `standard`) is
mineru 4's quality tier; mineru 3 ignores it. On 4.x, `MineruServer` gets
`--tier`, its own temporary `--upload-dir` (mineru-api 4.4.6 otherwise
writes `blobs/` into the cwd) and is polled at `/v1/health` instead of
`/health`. The package needs Python >=3.11 (mineru 4's floor).

PyMuPDF and pymupdf4llm are AGPL-3.0 licensed; `document2md` itself stays
Apache-2.0 (see the README's Install section).

It was extracted from the [LegalIA](https://github.com/INGEOTEC/LegalIA)
monorepo at commit `e1f258c` (issue
[#233](https://github.com/INGEOTEC/LegalIA/issues/233)), where its whole
earlier history is still readable — as `packages/document2md`, and as
`packages/dof2md` before the rename.

## What this is *not*

- **It has no notion of a "note", a legal provision or the DOF.** It never had
  one after LegalIA's issue #134 moved the edition download out into
  `dofjson.download_edicion_pdf`, and that is exactly why it was renamed from
  `dof2md` to `document2md` (LegalIA's issue #228): *a package is named after
  what it does, not after the corpus that first needed it.*
- **It downloads nothing.** It only ever converts a PDF or images already on
  disk. Getting a document is the caller's problem.
- **The backend seam has two backends behind it.** `BatchConverter(backend=...)`
  and the CLI's `--backend` accept `auto` (default), `mineru` and `pymupdf`.
  `auto` resolves to `mineru` when its CLI is on `PATH` (mineru remains the
  reference backend where installed — it isn't itself replaced by `pymupdf`),
  otherwise to `pymupdf`, which reads a PDF's own embedded text layer instead
  of OCR-ing it. `mineru` is the `document2md[mineru]` extra rather than a
  hard dependency; `pymupdf4llm` (the `pymupdf` backend's dependency) is a
  core one, small enough that a bare `pip install document2md` still converts
  something. Neither backend silently falls back to the other: a list of page
  images, or a PDF without enough of an embedded text layer, under `pymupdf`
  raises `RuntimeError` naming the `mineru` extra instead.

## Layout

```
pyproject.toml            document2md itself; the repository *is* the package
setup.py                  two-line setuptools shim
document2md/              the package: cli, batch, mineru_server, converter,
                          pymupdf_backend, tables, cutter
tests/                    its pytest suite
dof2md/                   the old PyPI name's tombstone (see below)
scripts/check_package_versions.py
website/                  Quarto user site, published to GitHub Pages at
                          legistlan.github.io/document2md — install, CLI,
                          Python, backends; no API reference
docs/                     Sphinx developer site, published under /dev/ of the
                          same Pages site (legistlan.github.io/document2md/dev/)
                          — architecture, backends, development, full API
                          reference; no usage guides beyond a pointer to the
                          user site
.github/workflows/        test.yml, website.yml, publish-pypi.yml
```

The two sites have two audiences and no overlapping page: the Quarto site (at
the Pages root) is for using the package, the Sphinx site (under `/dev/`) for
extending it. Two sites, one host.

Two packages are published from this repository, so the release tag convention
is `<pkg>-v<version>` (`document2md-v0.3.0`, `dof2md-v0.3.0`) rather than a
bare `v*`, which would not say which one.

## The `dof2md` tombstone

`dof2md/` is a code-less final release for the old PyPI name: `__version__ =
"0.3.0"`, then an unconditional `ImportError` naming `document2md` and
`pip install document2md`. Three rules, each of which a test guards:

- **`__version__` stays above the `raise`, as a plain literal.** Both
  setuptools' `attr:` resolution and `scripts/check_package_versions.py`'s
  `local_version()` read it statically (AST, no import) — that is what makes a
  module which raises on import buildable and publishable at all.
  `dof2md/tests/test_tombstone.py` guards the ordering.
- **It does not depend on `document2md`.** A working shim was rejected: it
  would keep the old package alive as real, maintained code, and would let
  `pip install dof2md` quietly keep working through a transitive import.
- **`[tool.document2md] tombstone = true`** in `dof2md/pyproject.toml` exempts
  it from `check_package_versions.py`'s one-step-ahead rule: once
  `dof2md-v0.3.0` is published, local and PyPI agree forever, which the gate
  would otherwise report as a failure on every pull request from then on. The
  marker is data in the package it describes, so the next rename costs a key,
  not a code edit.

## Commands

```bash
pytest tests            # document2md
pytest dof2md/tests     # the tombstone
python scripts/check_package_versions.py
python -m sphinx -n -W --keep-going -b html docs/source docs/build/html
python -m sphinx -b doctest docs/source docs/build/doctest
quarto render website   # the Pages user site; needs Quarto 1.9.38, no Python
```

**The two pytest runs are two invocations on purpose, never a bare `pytest`.**
Both suites live in a directory called `tests`, and, more to the point, at the
repository root the `dof2md/` container directory shadows the installed
`dof2md` distribution as a namespace package — so `import dof2md` would
succeed, silently, instead of raising, and `test_tombstone.py` would fail.
Pointing pytest at `dof2md/tests` (which is a package, hence the empty
`__init__.py`) puts `dof2md/` itself at the front of `sys.path`, where the real
raising module wins. `test.yml` runs them as two matrix jobs for the same
reason.

The tests never import `mineru` — they mock the subprocess boundary
(`document2md.converter.convert_to_markdown` /
`convert_images_to_markdown`, `document2md.batch.MineruServer`) — so a local
install with `pip install --no-deps -e .` plus `requests`, `pymupdf4llm` and
`pytest` runs the whole suite without the gigabytes of `mineru` and its models.
`tests/test_pymupdf_backend.py` is one exception: it exercises the real
`pymupdf`/`pymupdf4llm`, building its own PDFs on the fly with PyMuPDF, since
that backend is small and core rather than optional. `tests/test_mineru_smoke.py`
is the other: one real, non-mocked mineru conversion (tier `basic`, for
speed), opt-in via `DOCUMENT2MD_MINERU_SMOKE=1` (marker `mineru`), against
whichever supported mineru is on `PATH`, whose version it prints. CI runs it
twice, in parallel: on the `document2md` / Python 3.12 matrix leg against
mineru 4 (`~/.mineru/models` cached), and in the `mineru3-smoke` job against
mineru 3 in its own venv first on `PATH` (`~/.cache/huggingface` cached, plus
`libgl1`/`libglib2.0-0` for mineru 3's opencv). CI's `document2md` matrix
legs (Python 3.11 and 3.12) install the package fully (`pip install -e
".[mineru,test]"`, no apt step: mineru 4 pulls no opencv), proving the
declared `mineru` extra actually installs; `document2md-light` installs `-e
".[test]"`, proving the rest of the suite (including the `pymupdf` backend)
needs no mineru at all.

Both mineru versions can live side by side locally: mineru 3 as a uv tool
(`uv tool install "mineru[pipeline]>=3.4.5,<4" --with six`), mineru 4 in a
separate venv (`uv venv -p 3.12 ~/.local/share/document2md/mineru4-venv &&
uv pip install -p ~/.local/share/document2md/mineru4-venv "mineru>=4.4.6,<5"`),
selected by prefixing `PATH` with its `bin`. That `bin` has its own `python`,
so run the smoke test against 4.x with the test environment's interpreter
named explicitly:

```bash
DOCUMENT2MD_MINERU_SMOKE=1 python -m pytest tests -m mineru -v -s   # mineru 3
PY=$(command -v python); PATH=~/.local/share/document2md/mineru4-venv/bin:$PATH \
    DOCUMENT2MD_MINERU_SMOKE=1 "$PY" -m pytest tests -m mineru -v -s  # mineru 4
```

Usage examples that would need `mineru` or `pymupdf4llm` (entering a
`BatchConverter`, running the CLI) live on the Pages site (`website/`) now,
not on the developer site — that site's code blocks are illustrative and not
executed at all, and say so once per page. The developer site itself currently
has no `# doctest: +SKIP` example: `document2md.cutter`'s real,
executed example on `architecture.rst` is the only one on the site, and it
needs neither backend nor any file on disk. If a future page needs one
(a new backend's own example, say), verify it for real instead in the
matching test module (following `tests/test_batch.py`, `tests/test_cli.py`
and `tests/test_pymupdf_backend.py`) and write the exception on the page
itself, not silently.

## Publishing

Publishing is a human action, done in either of two ways. From GitHub:
Actions → "Publish to PyPI" → Run workflow, on `main`, choosing the package
(`document2md` or `dof2md`); that run builds whatever `__version__` `main`
carries and compares it with no tag. Or push a `document2md-v<version>` (or
`dof2md-v<version>`) tag once `__version__` is bumped; `publish-pypi.yml`
refuses a tag that disagrees with `pyproject.toml`. Either way the `TWINE`
secret must be available to this repository — today it is a legistlan
organization secret, not a repository one.

**`document2md` must reach PyPI before or at the same time as any `nota2md`
release whose `ocr` extra requires it** (`document2md>=0.3.0`), or
`pip install nota2md[ocr]` breaks for everyone outside the LegalIA repository.

One GitHub Pages site serves both documentation sites, and it publishes
itself: `website.yml` renders the Quarto `website/` and builds the Sphinx
`docs/` strictly into `website/_site/dev`, on every pull request that touches
`website/`, `docs/`, `document2md/` (autodoc reads the docstrings),
`pyproject.toml` or the workflow. Pull requests only build; every push to
`main` that touches them also deploys, with `actions/deploy-pages` (Pages'
source is "GitHub Actions", there is no `gh-pages` branch) — no human action.

## Language policy

Everything written into this repository is in English: identifiers, comments,
docstrings, commit messages, documentation. The one deliberate exception is
the CLI's Spanish flags `--titulo`/`--titulo-siguiente`, kept untouched
through the rename because changing them is a behaviour change, not a
cleanup.
