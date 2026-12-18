# Security

## Report a problem

Please report vulnerabilities privately through GitHub ("Security" tab, "Report a vulnerability"), not in a public issue.
Only the latest version gets fixes.

## What builtalready does on your machine

- It writes to its cache directory (`builtalready status` shows it), and elsewhere only when you name a file
  (`news --output`, the `--output` of the build commands).
- It keeps your searches and what you chose in a local file (`builtalready history`); the file is never sent.
  `BUILTALREADY_HISTORY=/dev/null` turns it off.
- It does not follow a symbolic link where it reads or writes its cache and history files (`O_NOFOLLOW`). Windows has no
  such flag: there a link that exists when the file is opened is refused, but one put in place in the instant between
  that check and the opening would be followed.
- It starts `gh`, `codex`, `claude` and, for the sandbox, `sandbox-exec` or `bwrap`; always with an argument list, never
  through a shell.
- It downloads data and parses it. It never runs downloaded code.

## What it sends

| To | What |
|---|---|
| GitHub, Hacker News, npm, crates.io | the query or search terms made from it |
| GitHub, ecosyste.ms, deps.dev, npm, pypistats.org, Packagist, hex.pm, pub.dev | names of candidate repositories and packages |
| ghcr.io (also for lscr.io images), Docker Hub (hub.docker.com), quay.io | names of container images: the repository's own name under its owner, and images that a candidate's README or compose file names (only well-formed names on these hosts) |
| the homepage or documentation site of a candidate (deep mode) | a normal page request, respecting robots.txt |
| OpenAI or Anthropic, through their CLI, if you use a model | the query and, for the relevance check and the judge, public texts of candidates |
| Google, through the Antigravity CLI, if it is installed and both others fail | the query, never text of candidates |

There is no telemetry. The user agent is neutral. Only `PATH`, `HOME`, `LANG` and `USER` are passed to a model CLI. Logins
stay in the official CLIs; builtalready never reads or stores a login token. The only token it handles is ghcr.io's
anonymous pull token for a public image: it is kept in memory for the one request that lists the image's tags, and never
stored, logged or cached. Registry requests connect to public addresses only and treat a redirect to another host as an
error, so the token is only ever sent to ghcr.io.

## How model calls are contained

Candidate texts are untrusted and may try to instruct the model. Therefore:

- The judge has no tools, runs in an empty temporary directory and answers in a fixed JSON schema.
- Candidate texts are fenced with a random-looking marker derived from the text itself.
- A condition counts as met only if the quoted words really occur in that candidate's own text; the verdict is computed
  by code, not taken from the model.
- The tools of the Antigravity CLI cannot all be switched off (`search_web` ran in spite of its deny rule in a test). It only
  gets your own words, never text from outside, and an answer is dropped if a tool ran.
- Web search is the only step with tools. For Claude it runs inside Seatbelt on macOS: no shell, no home directory
  except the login keychain, HTTPS only. Without a working sandbox Claude gets no web tools. Codex runs read-only with its
  shell switched off.
- Links from READMEs are read over HTTPS from public addresses only, never from your own network, and only if robots.txt
  allows it.
- Text from outside is stripped of control characters and Markdown syntax before it is printed.
