"""Output through a pipe is UTF-8 on every platform (Windows would use its code page)."""

import io
import subprocess
import sys

import pytest

from builtalready.__main__ import utf8_streams


@pytest.mark.parametrize(("platform", "expected"), [("win32", "utf-8"), ("linux", "cp1252")])
def test_only_windows_switches_the_standard_streams_to_utf8(monkeypatch, platform, expected):
    streams = [io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for _ in range(3)]
    for name, stream in zip(("stdin", "stdout", "stderr"), streams, strict=True):
        monkeypatch.setattr(sys, name, stream)
    monkeypatch.setattr(sys, "platform", platform)
    utf8_streams()
    assert [stream.encoding for stream in streams] == [expected] * 3


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows gives a pipe its code page")
def test_a_pipe_gets_utf8_whatever_the_code_page():
    code = "from builtalready.__main__ import utf8_streams; utf8_streams(); print('中 ş')"
    output = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True).stdout
    assert output.decode("utf-8").strip() == "中 ş"
