"""The license of a package record, where ecosyste.ms adds a guessed SPDX id (real records)."""

import pytest

from builtalready.core.texts.package_records import stated_license


@pytest.mark.parametrize(
    ("raw", "guessed", "shown"),
    [
        ("BSD, CC BY-NC-SA", ["BSD-3-Clause"], "BSD, CC BY-NC-SA"),
        ("FSL-1.1-ALv2", ["CERN-OHL-W-2.0"], "FSL-1.1-ALv2"),
        ("Apache License, Version 2.0", ["Apache-2.0"], "Apache-2.0"),
        ("The MIT License (MIT)", ["MIT"], "MIT"),
        ("GNU General Public License v3 (GPLv3)", ["GPL-3.0"], "GPL-3.0"),
        ("Mozilla Public License 2.0", ["MPL-2.0"], "MPL-2.0"),
        ("MIT OR Apache-2.0", ["MIT", "Apache-2.0"], "MIT OR Apache-2.0"),
        ("other", ["Other"], "Other"),
        (None, ["MIT"], "MIT"),
        (None, None, ""),
    ],
)
def test_a_guess_counts_only_if_it_covers_the_stated_text(raw, guessed, shown):
    assert stated_license({"licenses": raw, "normalized_licenses": guessed}) == shown
