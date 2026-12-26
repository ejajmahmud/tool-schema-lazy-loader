"""Compact stub generation and BM25 on-demand hydration for tool JSON Schemas."""
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


_TOKEN_RE = re.compile(r"[a-z0-9]+")


class LazyLoaderError(ValueError):
    """Raised when tool definitions or retrieval arguments are invalid."""


@dataclass(frozen=True)
class ToolDefinition:
    """Full MCP/agent tool schema entry."""

    name: str
    description: str
    input_schema: Dict[str, Any]
    tags: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise LazyLoaderError("ToolDefinition.name cannot be empty")
        if not isinstance(self.input_schema, dict):
            raise LazyLoaderError(f"ToolDefinition '{self.name}' input_schema must be a dict")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "tags": list(self.tags),
        }


@dataclass(frozen=True)
class ToolStub:
    """Compressed 1-line signature stub for low-cost prompt injection."""

    name: str
    stub_line: str
    full_bytes: int
    stub_bytes: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "stub_line": self.stub_line,
            "full_bytes": self.full_bytes,
            "stub_bytes": self.stub_bytes,
        }


@dataclass(frozen=True)
class HydrationResult:
    """Result of lazy stub compression + BM25 top-k schema hydration."""

    query: str
    top_k: int
    total_tools: int
    hydrated_names: Tuple[str, ...]
    scores: Dict[str, float]
    stubs: Tuple[ToolStub, ...]
    hydrated_schemas: Tuple[ToolDefinition, ...]
    eager_bytes: int
    lazy_bytes: int
    savings_pct: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "top_k": self.top_k,
            "total_tools": self.total_tools,
            "hydrated_names": list(self.hydrated_names),
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
            "eager_bytes": self.eager_bytes,
            "lazy_bytes": self.lazy_bytes,
            "savings_pct": round(self.savings_pct, 2),
            "stubs": [s.stub_line for s in self.stubs],
            "hydrated_schemas": [t.to_dict() for t in self.hydrated_schemas],
        }


def _tokenize(text: str) -> List[str]:
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text).replace("_", " ").replace("-", " ")
    return _TOKEN_RE.findall(spaced.lower())


def _extract_schema_terms(schema: Dict[str, Any]) -> Tuple[List[str], List[str], List[str]]:
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        return [], [], []
    required = set(schema.get("required", []) or [])
    req_names: List[str] = []
    opt_names: List[str] = []
    prop_docs: List[str] = []
    for pname, pdef in props.items():
        if pname in required:
            req_names.append(str(pname))
        else:
            opt_names.append(str(pname))
        if isinstance(pdef, dict) and pdef.get("description"):
            prop_docs.append(str(pdef["description"]))
    return req_names, opt_names, prop_docs


def render_tool_stub(tool: ToolDefinition, max_desc_chars: int = 64) -> ToolStub:
    """Compile a full JSON Schema tool definition into a compact 1-line stub."""
    req, opt, _ = _extract_schema_terms(tool.input_schema)
    sig_parts = list(req) + [f"{p}?" for p in opt[:3]]
    if len(opt) > 3:
        sig_parts.append("...")
    sig = ", ".join(sig_parts)

    short_desc = re.sub(r"\s+", " ", tool.description.strip())
    if len(short_desc) > max_desc_chars:
        short_desc = short_desc[: max_desc_chars - 3].rstrip() + "..."
    stub_line = f"{tool.name}({sig}): {short_desc}"
    full_bytes = len(json.dumps(tool.to_dict(), separators=(",", ":")).encode("utf-8"))
    stub_bytes = len(stub_line.encode("utf-8"))
    return ToolStub(name=tool.name, stub_line=stub_line, full_bytes=full_bytes, stub_bytes=stub_bytes)


class ToolSchemaRegistry:
    """BM25-indexed lazy registry for compressing and hydrating tool schemas."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._tools: Dict[str, ToolDefinition] = {}
        self._stubs: Dict[str, ToolStub] = {}
        self._doc_tokens: Dict[str, List[str]] = {}
        self._name_tokens: Dict[str, set] = {}

    def register(self, item: Any) -> ToolStub:
        if isinstance(item, ToolDefinition):
            tool = item
        elif isinstance(item, dict):
            schema = item.get("inputSchema") if "inputSchema" in item else item.get("input_schema", {})
            tags = tuple(str(t) for t in (item.get("tags") or ()))
            tool = ToolDefinition(
                name=str(item["name"]),
                description=str(item.get("description", "")),
                input_schema=schema,
                tags=tags,
            )
        else:
            raise LazyLoaderError(f"Unsupported tool item type: {type(item).__name__}")

        if tool.name in self._tools:
            raise LazyLoaderError(f"Duplicate tool name '{tool.name}'")

        stub = render_tool_stub(tool)
        req, opt, pdocs = _extract_schema_terms(tool.input_schema)
        name_toks = _tokenize(tool.name)
        doc_toks = (
            name_toks * 2
            + _tokenize(tool.description)
            + _tokenize(" ".join(req + opt))
            + _tokenize(" ".join(pdocs))
            + _tokenize(" ".join(tool.tags))
        )

        self._tools[tool.name] = tool
        self._stubs[tool.name] = stub
        self._doc_tokens[tool.name] = doc_toks
        self._name_tokens[tool.name] = set(name_toks)
        return stub

    def register_many(self, items: Iterable[Any]) -> List[ToolStub]:
        return [self.register(it) for it in items]

    def list_stubs(self) -> List[ToolStub]:
        return [self._stubs[name] for name in self._tools]

    def hydrate(self, query: str, top_k: int = 3) -> HydrationResult:
        """Return compact stubs for all tools plus full schemas for BM25 top-k matches."""
        if top_k <= 0:
            raise LazyLoaderError("top_k must be positive")
        if not self._tools:
            raise LazyLoaderError("ToolSchemaRegistry is empty")

        q_tokens = _tokenize(query)
        n_docs = len(self._tools)
        avgdl = sum(len(toks) for toks in self._doc_tokens.values()) / max(1, n_docs)

        df: Counter = Counter()
        for toks in self._doc_tokens.values():
            df.update(set(toks))

        scores: Dict[str, float] = {}
        q_set = set(q_tokens)
        for name, doc_toks in self._doc_tokens.items():
            dl = len(doc_toks)
            tf = Counter(doc_toks)
            score = 0.0
            for qt in q_tokens:
                freq = tf.get(qt, 0)
                if freq == 0:
                    continue
                idf = math.log((n_docs - df[qt] + 0.5) / (df[qt] + 0.5) + 1.0)
                denom = freq + self.k1 * (1.0 - self.b + self.b * (dl / max(1.0, avgdl)))
                score += idf * ((freq * (self.k1 + 1.0)) / denom)
            # Name match bonus for exact identifier cues
            if q_set and self._name_tokens[name] & q_set:
                score += 0.5 * len(self._name_tokens[name] & q_set)
            scores[name] = score

        ranked = sorted(self._tools.keys(), key=lambda n: (scores[n], -self._stubs[n].full_bytes), reverse=True)
        chosen_names = tuple(ranked[: min(top_k, len(ranked))])
        hydrated = tuple(self._tools[n] for n in chosen_names)
        stubs = tuple(self._stubs.values())

        eager_bytes = sum(s.full_bytes for s in stubs)
        lazy_bytes = sum(s.stub_bytes for s in stubs) + sum(self._stubs[n].full_bytes for n in chosen_names)
        savings_pct = ((eager_bytes - lazy_bytes) / eager_bytes * 100.0) if eager_bytes > 0 else 0.0

        return HydrationResult(
            query=query,
            top_k=top_k,
            total_tools=n_docs,
            hydrated_names=chosen_names,
            scores={n: scores[n] for n in chosen_names},
            stubs=stubs,
            hydrated_schemas=hydrated,
            eager_bytes=eager_bytes,
            lazy_bytes=lazy_bytes,
            savings_pct=savings_pct,
        )
