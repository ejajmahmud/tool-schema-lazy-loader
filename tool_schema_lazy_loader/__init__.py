"""Index large tool JSON Schemas into 1-line stubs and hydrate top-k via BM25."""
from .core import (
    HydrationResult,
    LazyLoaderError,
    ToolDefinition,
    ToolSchemaRegistry,
    ToolStub,
)

__version__ = "0.1.0"
__all__ = [
    "HydrationResult",
    "LazyLoaderError",
    "ToolDefinition",
    "ToolSchemaRegistry",
    "ToolStub",
]
