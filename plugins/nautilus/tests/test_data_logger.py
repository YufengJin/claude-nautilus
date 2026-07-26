"""Sweep every data-logger configuration: render it, then verify it runs.

This replaces a hand-run script that was never collected by pytest -- it had a
`main()` and no test function, so CI never saw it -- and that computed the path
to the renderer by counting parent directories, got the count wrong, and
reported twelve identical "no such file" failures with exit status 0. Both
halves of that are why this is a normal parametrized test module now: pytest
finds it, and it locates the scripts through the `plugin_root` fixture rather
than by counting.

Twelve configurations: three backend choices times the four subsets of the two
optional log types. The point of sweeping rather than spot-checking is that the
template's conditional blocks interact -- an image block that only compiles when
the TensorBoard block is also present is the exact failure this catches.
"""

from __future__ import annotations

import itertools
import subprocess
import sys

import pytest

BACKENDS = ["tb", "wandb", "both"]
OPTIONAL = ["image", "text"]
FEATURE_SETS = [
    ["scalar", *combo]
    for r in range(len(OPTIONAL) + 1)
    for combo in itertools.combinations(OPTIONAL, r)
]

pytest.importorskip("numpy", reason="verify_data_logger.py exercises numpy image logging")


@pytest.fixture(scope="module")
def data_logger_lib(plugin_root):
    lib = plugin_root / "lib" / "data-logger"
    assert (lib / "render_data_logger.py").is_file()
    assert (lib / "verify_data_logger.py").is_file()
    assert (lib / "data_logger.py.template").is_file()
    return lib


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("features", FEATURE_SETS, ids=lambda f: "_".join(f))
def test_render_then_verify(data_logger_lib, tmp_path, backend, features):
    out = tmp_path / f"{backend}_{'_'.join(features)}" / "data_logger.py"

    render = subprocess.run(
        [
            sys.executable, str(data_logger_lib / "render_data_logger.py"),
            "--backend", backend,
            "--features", ",".join(features),
            "--output", str(out),
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert render.returncode == 0, render.stderr or render.stdout
    assert out.is_file(), f"renderer reported success but wrote nothing to {out}"
    # The renderer only warns about leftover markers, so assert on the artifact.
    assert "{{" not in out.read_text(), "rendered file still holds a mustache marker"

    verify = subprocess.run(
        [sys.executable, str(data_logger_lib / "verify_data_logger.py"), "--path", str(out)],
        capture_output=True, text=True, timeout=120,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_scalar_is_mandatory(data_logger_lib, tmp_path):
    """A logger with no scalars has nothing to log; the renderer must refuse."""
    result = subprocess.run(
        [
            sys.executable, str(data_logger_lib / "render_data_logger.py"),
            "--backend", "tb", "--features", "image",
            "--output", str(tmp_path / "data_logger.py"),
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode != 0
    assert "scalar" in result.stderr


def test_unknown_feature_is_refused(data_logger_lib, tmp_path):
    result = subprocess.run(
        [
            sys.executable, str(data_logger_lib / "render_data_logger.py"),
            "--backend", "tb", "--features", "scalar,video",
            "--output", str(tmp_path / "data_logger.py"),
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode != 0
    assert "video" in result.stderr


def test_template_is_found_from_any_cwd(data_logger_lib, tmp_path):
    """The bug this file exists for: the renderer must not depend on the cwd.

    It was invoked from the repo root and resolved its template by counting
    parents from `__file__`; one extra directory level and every render failed.
    """
    out = tmp_path / "data_logger.py"
    result = subprocess.run(
        [
            sys.executable, str(data_logger_lib / "render_data_logger.py"),
            "--backend", "both", "--features", "scalar,image,text",
            "--output", str(out),
        ],
        capture_output=True, text=True, timeout=60, cwd="/",
    )
    assert result.returncode == 0, result.stderr
    assert out.is_file()
