"""The license that a file states, for the files that GitHub does not recognize."""

import pytest

from builtalready.core.judgment import github_facts
from builtalready.core.texts import license_text

MIT = (
    "Permission is hereby granted, free of charge, to any person obtaining a copy of this software"
)
APACHE = 'Copyright 2017 X\n\n\tLicensed under the Apache License, Version 2.0 (the "License");'


@pytest.mark.parametrize(
    ("text", "name"),
    [
        (f"MIT License\n\nCopyright (c) 2021 A https://a.example\n\n{MIT}", "MIT"),
        (APACHE, "Apache-2.0"),
        ("# Fair Core License, Version 1.0, MIT Future License", "Fair Core License"),
        ('License text copyright (c) 2020. "Business Source License" is a trademark.', "BUSL-1.1"),
        (
            "Part of this work are licensed under the Business Source License 1.1. "
            "The other parts of this work are licensed under the MIT license.",
            license_text.SEVERAL,
        ),  # Meilisearch
        ("Portions of this software are licensed as follows:\n* ee/ ...", license_text.SEVERAL),
        (f"{MIT}\n\n{APACHE}", ""),  # which one counts?
        ("under the terms of the GNU General Public License, version 2 or 3", ""),
        ("All rights reserved.", ""),
        ("", ""),
    ],
)
def test_the_name_of_a_license_file(text, name):
    assert license_text.name_of(text) == name


def test_a_condition_reads_the_name_from_the_file():
    named = "MIT" + github_facts.LICENSE_FILE
    assert github_facts.license_state("MIT license", "must", named) == "met"
    assert github_facts.license_state("GPL license", "must", named) == "violated"
    several = license_text.SEVERAL + github_facts.LICENSE_FILE
    assert github_facts.license_state("MIT license", "must", several) == "unknown"
