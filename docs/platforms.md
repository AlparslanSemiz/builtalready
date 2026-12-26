# Platforms

macOS, Linux and Windows (no WSL needed). On Windows quick and deep searches were tried with Codex and with Claude Code, and the
test suite passes there. What is different on Windows:

- Claude gets no web tools, because there is no sandbox for it (as on Linux until the bubblewrap sandbox is verified); the
  web search of `--deep` runs with Codex only.
- A model CLI installed as a `.cmd` file (npm) only gets arguments that `cmd.exe` cannot read as commands. Codex passes;
  Claude and Antigravity pass JSON on their command line and need their `.exe` builds (Claude's native installer).
- A time box or Ctrl-C ends a model CLI with every process it started (a Windows job object). Where Windows refuses the job,
  `taskkill` ends them, but not a process whose parent has already ended.

[WSL 2](https://learn.microsoft.com/windows/wsl/install) runs everything as on Linux. `builtalready status` says what is
missing on Windows.
