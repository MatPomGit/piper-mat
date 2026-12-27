"""Regression tests for portable frozen dataset fingerprints."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.check_release_readiness import check_split_integrity
from scripts.check_training_ready import validate_splits_file
from scripts.split_integrity import metadata_hash_matches, metadata_sha256

LF = "a.wav|Zażółć\nb.wav|Gęślą\nc.wav|Jaźń\nd.wav|Test\n".encode()
CRLF = LF.replace(b"\n", b"\r\n")
SPLITS = {"train": ["a.wav", "b.wav"], "validation": ["c.wav"], "test": ["d.wav"]}


@pytest.mark.parametrize("data", [LF, CRLF])
@pytest.mark.parametrize("previous", [LF, CRLF])
def test_frozen_split_is_portable(tmp_path, data, previous):
    """Both validators accept unchanged content with either line ending."""
    metadata = tmp_path / "metadata.csv"
    metadata.write_bytes(data)
    manifest = tmp_path / "splits.json"
    manifest.write_text(
        json.dumps(
            {"metadata_sha256": hashlib.sha256(previous).hexdigest(), "splits": SPLITS}
        ),
        encoding="utf-8",
    )
    for validator in (validate_splits_file, check_split_integrity):
        errors = []
        validator(manifest, metadata, errors)
        assert not errors


@pytest.mark.parametrize("changed", [LF.replace(b"Test", b"Other"), LF + b"\n"])
def test_content_change_is_not_accepted(tmp_path, changed):
    """A changed transcript or extra record separator still blocks training."""
    metadata = tmp_path / "metadata.csv"
    metadata.write_bytes(changed)
    expected = hashlib.sha256(LF).hexdigest()
    manifest = tmp_path / "splits.json"
    manifest.write_text(
        json.dumps({"metadata_sha256": expected, "splits": SPLITS}), encoding="utf-8"
    )
    assert not metadata_hash_matches(metadata, expected)
    for validator in (validate_splits_file, check_split_integrity):
        errors = []
        validator(manifest, metadata, errors)
        assert errors


def test_create_splits_is_identical_for_lf_and_crlf(tmp_path):
    """Run the actual generator for both variants with the same seed."""
    generator = Path(__file__).resolve().parents[1] / "scripts" / "create_splits.py"
    outputs = []
    for name, data in (("lf", LF), ("crlf", CRLF)):
        metadata = tmp_path / f"{name}.csv"
        output = tmp_path / f"{name}.json"
        metadata.write_bytes(data)
        assert metadata_sha256(metadata) == hashlib.sha256(LF).hexdigest()
        subprocess.run(
            [
                sys.executable,
                str(generator),
                "--metadata",
                str(metadata),
                "--output",
                str(output),
                "--seed",
                "20260831",
                "--validation-ratio",
                "0.25",
                "--test-ratio",
                "0.25",
            ],
            check=True,
        )
        outputs.append(output.read_bytes())
    assert outputs[0] == outputs[1]
    assert b"\r\n" not in outputs[0]
