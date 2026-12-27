#!/usr/bin/env python
from __future__ import annotations

import pytest

from ...rules.common.quantity import BitRate, FrameRate, Quantity, Size


@pytest.mark.parametrize(
    ("whole", "decimal"),
    [
        (Size.fromstring("1GB"), Size.fromstring("1.0GB")),
        (Size(1, "GB"), Size(1.0, "GB")),
        (Size.fromstring("1.5GB"), Size.fromstring("1.50GB")),
        (BitRate.fromstring("5Mbps"), BitRate.fromstring("5.0Mbps")),
        (FrameRate.fromstring("24fps"), FrameRate.fromstring("24.0fps")),
    ],
)
def test_equal_quantities_have_the_same_hash_and_text(whole: Quantity, decimal: Quantity) -> None:
    assert whole == decimal
    assert hash(whole) == hash(decimal)
    assert {whole, decimal} == {whole}
    assert str(whole) == str(decimal)


def test_different_quantities_are_kept_apart() -> None:
    assert len({Size.fromstring("1GB"), Size.fromstring("1.1GB"), Size.fromstring("1MB")}) == 3


def test_magnitude_too_large_for_a_float_is_kept() -> None:
    assert str(Size.fromstring("1" * 400 + "GB")) == "1" * 400 + "GB"
