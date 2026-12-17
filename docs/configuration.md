# Configuration

builtalready works without any configuration. These environment variables change it.

| Variable | Values | Effect |
|---|---|---|
| `BUILTALREADY_HOME` | path | directory of all local files (default: `~/.cache/builtalready`) |
| `BUILTALREADY_REGISTRY` | path | [your own registry](registry.md) |
| `BUILTALREADY_NO_MODEL` | `1` | never call a model, like `--no-model` |
| `BUILTALREADY_JUDGE` | `1`, `0` | judge in quick searches too, or never (default: in deep searches) |
| `BUILTALREADY_JUDGE_FAMILY` | `codex`, `claude` | only this family judges (default: preferably the one that did not search) |
| `BUILTALREADY_JUDGE_MODEL` | model name | Claude model of the judge (default: `sonnet`) |
| `BUILTALREADY_WEB` | `codex`, `claude`, `auto`, `both`, `0` | web search in quick searches too; `auto`: one family, the other as a fallback (default: `both` in deep searches) |
| `BUILTALREADY_RESERVE` | `0` | never ask the reserve model (Antigravity CLI) for suggestions |
| `BUILTALREADY_RELEVANCE` | `0` | no relevance check at the end of a quick search (it takes about 4 seconds) |
| `BUILTALREADY_HUBS` | `0` | ignore the index of curated lists |

Single files can live elsewhere; `builtalready status` shows where each one is.

| Variable | File |
|---|---|
| `BUILTALREADY_CATALOG` | catalog |
| `BUILTALREADY_FRESH_CATALOG` | fresh catalog |
| `BUILTALREADY_REPOSITORIES` | repositories of the frozen dump, source of both catalogs |
| `BUILTALREADY_HUB_INDEX` | index of curated lists |
| `BUILTALREADY_NEEDS` | need texts |
| `BUILTALREADY_EMBEDDINGS` | embedding index |
| `BUILTALREADY_EXAM_HISTORY` | exam history |
| `BUILTALREADY_HISTORY` | your searches and choices; `/dev/null` keeps none |
| `BUILTALREADY_CACHE` | cache |
| `BUILTALREADY_WEB_CACHE` | cached web answers (default: inside the cache) |

For experiments: `BUILTALREADY_WEB_MAP=1` gives the web search the addresses of matching lists, `BUILTALREADY_EXAM_WEB=1`
adds a web arm to exams.
