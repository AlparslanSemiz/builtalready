"""fastembed'in Keşifçi'nin kullandığı yüzü (sürüm 0.10.0). Paket isteğe bağlı `kesif` grubunda;
CI kurmaz, tip denetimi bu taslakla çözer (`omurga/kesif_gomme.py`)."""

from collections.abc import Iterable
from typing import Any

class TextEmbedding:
    def __init__(self, model_name: str = ..., cache_dir: str | None = ...) -> None: ...
    def embed(self, documents: str | Iterable[str], batch_size: int = ...) -> Iterable[Any]: ...
