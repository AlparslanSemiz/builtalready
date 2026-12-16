"""Modele giden şemalar Codex'in katı çıktı biçimine uyar (ağsız, modelsiz)."""

import pytest

from omurga.kesif._dis import sema


@pytest.mark.parametrize("ad", ["kesif_model", "kesif_amac", "kesif_hakem", "kesif_web"])
def test_modele_giden_sema_codexin_kati_bicimine_uyar(ad):
    """Codex `--output-schema` katıdır (gerçek koşu, 16.12: HTTP 400): `$ref` yanında başka anahtar
    olmaz, her nesnenin bütün alanları zorunludur ve fazla alan kapalıdır. Uymayan şemada aile her
    soruda düşer ve bu kullanım sınırı sanılır."""

    def kusurlar(dugum, yol=""):
        if isinstance(dugum, list):
            return [k for i, d in enumerate(dugum) for k in kusurlar(d, f"{yol}/{i}")]
        if not isinstance(dugum, dict):
            return []
        bulunan = [f"{yol}: $ref yanında anahtar"] if "$ref" in dugum and len(dugum) > 1 else []
        if "properties" in dugum:
            eksik = set(dugum["properties"]) - set(dugum.get("required", []))
            bulunan += [f"{yol}: zorunlu değil {sorted(eksik)}"] if eksik else []
            kapali = dugum.get("additionalProperties") is False
            bulunan += [] if kapali else [f"{yol}: fazla alan açık"]
        return bulunan + [k for a, d in dugum.items() for k in kusurlar(d, f"{yol}/{a}")]

    assert kusurlar(sema.oku(ad)) == []
