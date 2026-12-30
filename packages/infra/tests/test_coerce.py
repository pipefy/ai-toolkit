"""Unit tests for ``pipefy_infra.coerce`` type-coercion helpers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pipefy_infra.coerce import optional_int, optional_str, try_int


class TestOptionalInt:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, None),
            (0, 0),
            (42, 42),
            ("42", 42),
            ("  42  ", 42),
            ("-5", -5),
            ("1_000", 1000),
            (42.7, 42),
            (-0.9, 0),
            ("", None),
            ("abc", None),
            ([], None),
            ({}, None),
            (float("inf"), None),
            (float("nan"), None),
            (True, None),
            (False, None),
            (b"42", None),
            (bytearray(b"42"), None),
            (memoryview(b"42"), None),
        ],
    )
    def test_cases(self, value: object, expected: int | None) -> None:
        assert optional_int(value) == expected


class TestOptionalStr:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, None),
            ("", None),
            ("   ", None),
            ("hello", "hello"),
            ("  hello  ", "hello"),
            (42, "42"),
            (-5, "-5"),
            (3.14, "3.14"),
            (True, None),
            (False, None),
            (b"hello", None),
            (bytearray(b"hello"), None),
        ],
    )
    def test_cases(self, value: object, expected: str | None) -> None:
        assert optional_str(value) == expected


class TestTryInt:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("42", 42),
            ("-5", -5),
            ("1_000", 1000),
            ("abc", "abc"),
            ("", ""),
            (7, 7),
            (3.9, 3),
        ],
    )
    def test_cases(self, value: object, expected: object) -> None:
        assert try_int(value) == expected

    @pytest.mark.parametrize(
        "value",
        [
            None,
            True,
            False,
            b"42",
            memoryview(b"42"),
            Decimal("4.2"),
            float("inf"),
        ],
    )
    def test_returns_the_same_object(self, value: object) -> None:
        # Identity, because `True == 1` would hide a converted boolean.
        assert try_int(value) is value
