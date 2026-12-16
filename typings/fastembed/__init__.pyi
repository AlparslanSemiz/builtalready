"""fastembed için en küçük tip taslağı (isteğe bağlı `gomme` grubu kurulu değilken basedpyright)."""

from collections.abc import Iterable
from typing import Any

class TextEmbedding:
    def __init__(
        self, model_name: str = ..., cache_dir: str | None = ..., **kwargs: Any
    ) -> None: ...
    def embed(
        self, documents: Iterable[str], batch_size: int = ..., **kwargs: Any
    ) -> Iterable[Any]: ...
