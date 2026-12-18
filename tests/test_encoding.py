"""Output through a pipe is UTF-8 on every platform (Windows would use its code page)."""

import subprocess
import sys


def test_a_pipe_gets_utf8_whatever_the_code_page():
    code = "from builtalready.__main__ import utf8_streams; utf8_streams(); print('中 ş')"
    output = subprocess.run([sys.executable, "-c", code], capture_output=True, check=True).stdout
    assert output.decode("utf-8").strip() == "中 ş"
