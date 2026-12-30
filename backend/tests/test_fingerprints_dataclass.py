"""Tests für :class:`backend.core.fingerprints.Fingerprint`.

Schwerpunkt: Frozen-Verhalten, JSON-Round-Trip, Schema-Drift und die :meth:`from_dict`-Robustheit.
Der ``glcm``-Slot wird mit dem Stub-Default getestet — die echten Werte kommen.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from backend.core.fingerprints import (
    PHASH_HEX_LEN,
    Fingerprint,
    FingerprintError,
)


def _make_fp() -> Fingerprint:
    """Frischer Fingerprint mit nicht-trivialen Werten in beiden Feldern."""
    return Fingerprint(
        phash=0x0123456789ABCDEF,
        glcm=(123.4, 0.25, 0.75, -0.5),
        schema_version=1,
    )


# --- Frozen / immutable --------------------------------------------------------


def test_frozen_phash_assignment_raises() -> None:
    fp = _make_fp()
    with pytest.raises(FrozenInstanceError):
        fp.phash = 0  # type: ignore[misc]


def test_frozen_glcm_assignment_raises() -> None:
    fp = _make_fp()
    with pytest.raises(FrozenInstanceError):
        fp.glcm = (0.0, 0.0, 0.0, 0.0)  # type: ignore[misc]


def test_default_glcm_is_zero_tuple() -> None:
    fp = Fingerprint(phash=42)
    assert fp.glcm == (0.0, 0.0, 0.0, 0.0)
    assert fp.schema_version == 1


# --- to_dict ------------------------------------------------------------------


def test_to_dict_phash_is_lowercase_hex() -> None:
    fp = _make_fp()
    out = fp.to_dict()
    assert isinstance(out["phash"], str)
    assert out["phash"] == "0123456789abcdef"
    assert len(out["phash"]) == PHASH_HEX_LEN


def test_to_dict_phash_is_zero_padded() -> None:
    """Kleine Hash-Werte müssen auf volle 16 Hex-Zeichen aufgefüllt werden."""
    fp = Fingerprint(phash=1)
    out = fp.to_dict()
    assert out["phash"] == "0000000000000001"


def test_to_dict_glcm_is_list_of_floats() -> None:
    fp = _make_fp()
    out = fp.to_dict()
    assert out["glcm"] == [123.4, 0.25, 0.75, -0.5]
    assert all(isinstance(v, float) for v in out["glcm"])


def test_to_dict_carries_schema_version() -> None:
    assert _make_fp().to_dict()["schema_version"] == 1


# --- from_dict / round-trip ----------------------------------------------------


def test_round_trip_preserves_equality() -> None:
    fp = _make_fp()
    assert Fingerprint.from_dict(fp.to_dict()) == fp


def test_round_trip_for_default_glcm() -> None:
    fp = Fingerprint(phash=0xDEADBEEF)
    assert Fingerprint.from_dict(fp.to_dict()) == fp


def test_from_dict_rejects_wrong_schema_version() -> None:
    with pytest.raises(FingerprintError, match="schema_version"):
        Fingerprint.from_dict({"schema_version": 99, "phash": "00", "glcm": [0, 0, 0, 0]})


def test_from_dict_rejects_missing_schema_version() -> None:
    with pytest.raises(FingerprintError, match="schema_version"):
        Fingerprint.from_dict({"phash": "00", "glcm": [0, 0, 0, 0]})


def test_from_dict_rejects_non_string_phash() -> None:
    with pytest.raises(FingerprintError, match="phash"):
        Fingerprint.from_dict({"schema_version": 1, "phash": 123, "glcm": [0, 0, 0, 0]})


def test_from_dict_rejects_invalid_hex() -> None:
    with pytest.raises(FingerprintError, match="Hex"):
        Fingerprint.from_dict({"schema_version": 1, "phash": "ZZZZ", "glcm": [0, 0, 0, 0]})


def test_from_dict_rejects_glcm_wrong_length() -> None:
    with pytest.raises(FingerprintError, match="glcm muss 4 Werte"):
        Fingerprint.from_dict({"schema_version": 1, "phash": "ff", "glcm": [0, 0, 0]})


def test_from_dict_rejects_glcm_non_numeric() -> None:
    with pytest.raises(FingerprintError, match="float"):
        Fingerprint.from_dict({"schema_version": 1, "phash": "ff", "glcm": ["a", "b", "c", "d"]})


def test_from_dict_rejects_glcm_wrong_type() -> None:
    with pytest.raises(FingerprintError, match="glcm"):
        Fingerprint.from_dict({"schema_version": 1, "phash": "ff", "glcm": "0,0,0,0"})


def test_from_dict_rejects_non_dict_input() -> None:
    with pytest.raises(FingerprintError, match="dict"):
        Fingerprint.from_dict([1, 2, 3])  # type: ignore[arg-type]
