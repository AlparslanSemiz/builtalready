"""A license of the model weights beside that of the code."""

import pytest

from builtalready.core.texts import readme_text


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        ("Our model weights use a modified AI Pubs Open Rail-M license.", True),
        ("Code: Apache 2.0. Weights: OpenRAIL-M", True),
        ("The license of the weights is non-commercial.", True),
        ("A lightweight library. MIT license.", False),
        ("Load the weights with torch.\n\nLicense: MIT", False),
    ],
)
def test_the_license_of_the_weights(readme, expected):
    assert readme_text.has_weights_license(readme) is expected
