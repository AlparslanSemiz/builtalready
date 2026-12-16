"""Codex gözü sarmalayıcısının stdin/stdout sözleşmesi (alanlar/omurga.md §2 güven sınırı (1)).
İki taraf aynı kaynağı kullanır: sarmalayıcı (`host/ocak/codex_goz.py`, `ocak`'ta root sahipli,
`mufettis-codex` kimliğinde) ve çağıran (`omurga/baglayicilar/codex_cli.py`, `mufettis`). Yalnız
standart kütüphane: sarmalayıcıyla birlikte `ocak`'a kopyalanır. Ayrıştırma (JSON) her tarafın kendi
sınırındadır (omurga'da `CodexGoz._kos`, omurga/sinirlar.toml); burada yalnız ayrışmış verinin
denetimi ve yazımı var.

Girdi: `{"istem": str, "sema": object}`. Çıktı: `{"kod": int, "jsonl": str, "hukum": str | null,
"hata": str}`; `jsonl` yalnız `turn.completed` kullanım sayaçlarıdır, `hukum` ve `hata` maskelidir.
"""

import json

GIRDI = ("istem", "sema")
CIKTI = ("kod", "jsonl", "hukum", "hata")
GIRDI_TAVANI = 2_000_000  # bayt


def codex_argv(codex: str, bos: str, sema: str, cikis: str) -> list[str]:
    """Gözün tek çağrısı (sarmalayıcı ve Mac): salt okur, boş dizinde, istem stdin'den (`-`);
    MCP, kabuk ve görüntü aracı kapalı."""
    return [
        codex, "exec", "-s", "read-only", "--skip-git-repo-check", "--ephemeral",
        "-c", "mcp_servers={}", "-c", "features.shell_tool=false",
        "-c", "features.view_image=false", "-C", bos, "--output-schema", sema,
        "-o", cikis, "--json", "-",
    ]  # fmt: skip


def girdi_yaz(istem: str, sema: dict) -> str:
    return json.dumps({"istem": istem, "sema": sema}, ensure_ascii=False)


def girdi_dogrula(veri: object, boyut: int) -> tuple[str, dict]:
    """Ayrışmış girdi: yalnız `GIRDI` alanları ve türleri; `boyut` (bayt) tavanı aşmamalı."""
    if boyut > GIRDI_TAVANI:
        raise ValueError("girdi tavanı aşıldı")
    if not isinstance(veri, dict) or sorted(veri) != sorted(GIRDI):
        raise TypeError(f"girdi yalnız {GIRDI} taşır")
    if not isinstance(veri["istem"], str) or not isinstance(veri["sema"], dict):
        raise TypeError("istem metin, sema nesne olmalı")
    return veri["istem"], veri["sema"]


def cikti_yaz(kod: int, jsonl: str, hukum: str | None, hata: str) -> str:
    return json.dumps(
        {"kod": kod, "jsonl": jsonl, "hukum": hukum, "hata": hata}, ensure_ascii=False
    )


def cikti_dogrula(veri: object) -> None:
    """Ayrışmış çıktı: yalnız `CIKTI` alanları ve türleri; uymayan hata (çağıran `hukum_yok`)."""
    if not isinstance(veri, dict) or sorted(veri) != sorted(CIKTI):
        raise TypeError(f"çıktı yalnız {CIKTI} taşır")
    turler = (
        type(veri["kod"]) is int
        and isinstance(veri["jsonl"], str)
        and isinstance(veri["hukum"], (str, type(None)))
        and isinstance(veri["hata"], str)
    )
    if not turler:
        raise TypeError("çıktı alan türleri uymuyor")
