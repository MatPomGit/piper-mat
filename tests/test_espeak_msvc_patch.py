"""Regression tests for the eSpeak NG compatibility-header patch."""

import shutil
import subprocess
from pathlib import Path

import pytest

PATCH = Path(__file__).resolve().parents[1] / "cmake" / "patch_espeak_msvc.cmake"


def test_patch_is_idempotent_and_preserves_fallback(tmp_path):
    """Apply the MSVC fallback once without changing other headers."""
    cmake = shutil.which("cmake")
    if cmake is None:
        pytest.skip("CMake is unavailable")
    compat = tmp_path / "src/include/compat"
    compat.mkdir(parents=True)
    source = (
        "#if __has_include_next(<getopt.h>)\n"
        "#include_next <getopt.h>\n"
        "#else\nint getopt_long(void);\n#endif\n"
    )
    files = [compat / name for name in ("getopt.h", "endian.h", "unistd.h")]
    for path in files:
        path.write_text(source, encoding="utf-8")
    untouched = compat / "other.h"
    untouched.write_text("#pragma once\n", encoding="utf-8")
    command = [
        cmake,
        f"-DESPEAK_SOURCE_DIR={tmp_path}",
        "-P",
        str(PATCH),
    ]
    subprocess.run(command, check=True)
    patched = files[0].read_text(encoding="utf-8")
    assert "#define __has_include_next(header) 0" in patched
    assert patched.endswith(source)
    assert all(path.read_text(encoding="utf-8") == patched for path in files)
    assert untouched.read_text(encoding="utf-8") == "#pragma once\n"
    subprocess.run(command, check=True)
    assert all(path.read_text(encoding="utf-8") == patched for path in files)
