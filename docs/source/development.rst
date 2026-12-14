Development
===========

This page condenses the repository's own ``CLAUDE.md``; that file is the
source of truth if the two ever disagree.

Repository layout
-------------------

The repository *is* the ``document2md`` package: ``pyproject.toml`` and
``document2md/`` sit at the root, alongside ``tests/`` for its pytest
suite. Two other things share the repository:

- ``dof2md/`` — a code-less final release for the package's old PyPI name,
  a *tombstone* (see below), with its own ``tests/``.
- ``website/`` — the Quarto user site published to GitHub Pages at
  `legistlan.github.io/document2md <https://legistlan.github.io/document2md/>`_;
  ``docs/`` is this Sphinx developer site, published to the same Pages
  site under ``/dev/``. The two have no overlapping page: the Quarto site is
  for using the package, this one for extending it.

Two packages are published from one repository, so the release tag
convention is ``<pkg>-v<version>`` (``document2md-v0.4.0``,
``dof2md-v0.3.0``) rather than a bare ``v*``, which wouldn't say which one.

Running the tests
--------------------

.. code-block:: bash

   python -m pytest tests            # document2md
   python -m pytest dof2md/tests     # the tombstone

**Always two invocations, never a bare** ``pytest`` **at the repository
root.** Both suites live in a directory called ``tests``, and, more to the
point, the ``dof2md/`` container directory shadows the installed
``dof2md`` distribution as a namespace package at the repository root — so
a bare ``pytest`` would import the namespace-package ``dof2md`` silently
instead of raising, and ``dof2md/tests/test_tombstone.py`` would fail.
Pointing pytest at ``dof2md/tests`` puts ``dof2md/`` itself at the front of
``sys.path``, where the real raising module wins. ``test.yml`` runs them as
two separate jobs for the same reason.

The suite never imports ``mineru`` — it mocks the subprocess boundary
(``document2md.converter.convert_to_markdown``/``convert_images_to_markdown``,
``document2md.batch.MineruServer``) — so a light local install
(``pip install --no-deps -e .`` plus ``requests``, ``pymupdf4llm`` and
``pytest``) runs the whole suite without the gigabytes of
``mineru`` and its models. ``tests/test_pymupdf_backend.py`` is the one
exception: it exercises the real ``pymupdf``/``pymupdf4llm``, building its
own PDFs on the fly with PyMuPDF, since that backend is small and core
rather than optional.

The ``mineru`` extra installs mineru 4 (``mineru>=4.4.6,<5``), but the
backend drives both mineru 3.x (3.4.5 or later) and 4.x at run time:
``document2md.converter._require_mineru`` checks the version of the
``mineru`` on ``PATH`` (caching ``mineru --version`` per executable),
refuses anything outside ``MINERU_SUPPORTED_SPEC`` (``>=3.4.5,<5``) and
returns the version, whose major number picks the driver — ``_run_mineru3``
or ``_run_mineru4`` (see :doc:`architecture`). The constants are
``MINERU_MIN_VERSION``, ``MINERU_MAX_VERSION``, ``MINERU_SUPPORTED_SPEC``
and ``MINERU4_INSTALL_SPEC``; keep them in step with the extra in
``pyproject.toml``. ``MINERU_TIERS``/``DEFAULT_MINERU_TIER`` are mineru 4's
quality tiers, which mineru 3 ignores.

``tests/test_mineru_smoke.py`` is the second exception to "the suite never
runs ``mineru``": one real, non-mocked conversion of a PDF and of a set of
two images, against whichever supported ``mineru`` is on ``PATH``, whose
version it prints. It carries the ``mineru`` pytest marker and is skipped
unless ``DOCUMENT2MD_MINERU_SMOKE=1`` is set and a supported ``mineru`` is
on ``PATH``. It asks for the ``basic`` tier, for speed (about 226 MB of
models, seconds per page on a CPU; the product default ``standard`` adds a
1.2 GB model); mineru 3 ignores the tier and needs its own ~1.1 GB of
models.

Both versions can live side by side on one machine: mineru 3 as a uv tool
(``uv tool install "mineru[pipeline]>=3.4.5,<4" --with six``, on ``PATH``
as ``~/.local/bin/mineru``), and mineru 4 in a separate venv (a uv tool
can't hold two versions of one package), selected by putting its ``bin``
first on ``PATH``. Their models don't collide: mineru 3 keeps them in
``~/.cache/huggingface``, mineru 4 in ``~/.mineru/models``.

.. code-block:: bash

   uv venv -p 3.12 ~/.local/share/document2md/mineru4-venv
   uv pip install -p ~/.local/share/document2md/mineru4-venv "mineru>=4.4.6,<5"

   # against mineru 3 (the uv tool on PATH)
   DOCUMENT2MD_MINERU_SMOKE=1 python -m pytest tests -m mineru -v -s
   # against mineru 4; the venv's bin also holds a python of its own, so
   # name the test environment's interpreter explicitly
   PY=$(command -v python)
   PATH=~/.local/share/document2md/mineru4-venv/bin:$PATH \
       DOCUMENT2MD_MINERU_SMOKE=1 "$PY" -m pytest tests -m mineru -v -s

CI runs it twice, in parallel: on the ``document2md`` / Python 3.12 leg of
the matrix against the mineru 4 the extra installs (``~/.mineru/models``
cached), and in a separate ``mineru3-smoke`` job against mineru 3 installed
into its own venv (``~/.cache/huggingface`` cached).

Building the docs and the website
------------------------------------

.. code-block:: bash

   python -m sphinx -n -W --keep-going -b html docs/source docs/build/html
   python -m sphinx -b doctest docs/source docs/build/doctest
   quarto render website

The Sphinx HTML build is strict (``-n -W``): any broken cross-reference or
other warning fails it. The doctest build runs this site's few real,
executed examples (see :doc:`architecture`'s ``cutter`` example); usage
examples that would need ``mineru`` or ``pymupdf4llm`` live on the Pages
site instead, not here, so there is little left to mark
``# doctest: +SKIP``. Quarto (pinned at 1.9.38, matching
``.github/workflows/website.yml``) needs no Python, R or Jupyter to render
``website/``, since none of its pages execute code.

Versioning and publishing
----------------------------

``scripts/check_package_versions.py`` gates every pull request: a
package's ``__version__`` may be at most one release ahead of what's
published on PyPI (the next patch, or the next minor with patch reset to
0) — never equal, never further ahead. Publishing itself is a human
action, done in either of two ways. From GitHub, open Actions →
"Publish to PyPI" → Run workflow, on ``main``, and choose the package
(``document2md`` or ``dof2md``): that run builds whatever ``__version__``
``main`` carries and compares it with no tag. Or push a
``document2md-v<version>`` (or ``dof2md-v<version>``) tag once
``__version__`` is bumped; ``publish-pypi.yml`` refuses a tag that
disagrees with ``pyproject.toml``. Either way the ``TWINE`` secret must be
available to the repository — today it is a legistlan organization secret,
not a repository one. ``document2md`` must reach PyPI before or at the same
time as any ``nota2md`` release whose ``ocr`` extra requires it
(``document2md[mineru]>=0.4.0``), or ``pip install nota2md[ocr]`` breaks
for everyone outside the LegalIA repository. The Pages site publishes
itself, via ``website.yml``, on every push to ``main`` that touches
``website/``, ``docs/`` or ``document2md/``: that one workflow renders the
Quarto user site and builds this Sphinx developer site into its ``dev/``
subdirectory, then deploys both together to GitHub Pages with
``actions/deploy-pages``. No human has to import anything.

The ``dof2md`` tombstone
---------------------------

``dof2md/`` is a code-less final release for the old PyPI name:
``__version__ = "0.3.0"``, then an unconditional ``ImportError`` naming
``document2md`` and ``pip install document2md``. Three rules, each guarded
by a test:

- ``__version__`` stays above the ``raise``, as a plain literal, so both
  setuptools' ``attr:`` resolution and ``check_package_versions.py`` can
  read it statically (AST, no import).
- It does not depend on ``document2md`` — a working shim would keep the
  old package alive as real, maintained code.
- ``[tool.document2md] tombstone = true`` in ``dof2md/pyproject.toml``
  exempts it from the one-step-ahead rule once its final version is
  published, since local and PyPI then agree forever.

Language policy
-------------------

Everything written into the repository is in English — identifiers,
comments, docstrings, commit messages, documentation, both sites included.
The one deliberate exception is the CLI's Spanish flags
``--titulo``/``--titulo-siguiente``, kept through the package's rename
because changing them would be a behaviour change, not a cleanup.
