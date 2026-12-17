# Security

## Report a problem

Please report vulnerabilities privately through GitHub ("Security" tab, "Report a vulnerability"), not in a public issue.
Only the latest version gets fixes.

## What builtalready does on your machine

- It writes to its cache directory (`builtalready status` shows it), and elsewhere only when you name a file
  (`news --output`, the `--output` of the build commands).
- It keeps your searches and what you chose in a local file (`builtalready history`); the file is never sent.
  `BUILTALREADY_HISTORY=/dev/null` turns it off.
- It starts `gh`, `codex`, `claude` and, for the sandbox, `sandbox-exec` or `bwrap`; always with an argument list, never
  through a shell.
- It downloads data and parses it. It never runs downloaded code.

## What it sends

| To | What |
|---|---|
| GitHub, Hacker News, npm, crates.io | the query or search terms made from it |
| GitHub, ecosyste.ms, deps.dev, npm, pypistats.org, Packagist | names of candidate repositories and packages |
| the homepage of a candidate whose README says too little (deep mode) | a normal page request, respecting robots.txt |
| OpenAI or Anthropic, through their CLI, if you use a model | the query and, for the judge, public texts of candidates |

There is no telemetry. The user agent is neutral. Only `PATH`, `HOME`, `LANG` and `USER` are passed to a model CLI. Logins
stay in the official CLIs; builtalready never reads or stores a token.

## How model calls are contained

Candidate texts are untrusted and may try to instruct the model. Therefore:

- The judge has no tools, runs in an empty temporary directory and answers in a fixed JSON schema.
- Candidate texts are fenced with a random-looking marker derived from the text itself.
- A condition counts as met only if the quoted words really occur in that candidate's own text; the verdict is computed
  by code, not taken from the model.
- Web search is the only step with tools. For Claude it runs inside Seatbelt on macOS: no shell, no home directory
  except the login keychain, HTTPS only. Without a working sandbox Claude gets no web tools. Codex runs read-only with its
  shell switched off.
- Text from outside is stripped of control characters and Markdown syntax before it is printed.
