"""Unit tests for tool-schema-lazy-loader."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tool_schema_lazy_loader import LazyLoaderError, ToolDefinition, ToolSchemaRegistry
from tool_schema_lazy_loader.cli import main as cli_main


def _sample_tools() -> list:
    return [
        {
            "name": "sql_explain",
            "description": "Profile slow SQL queries using EXPLAIN ANALYZE and buffer diagnostics.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "SQL query text"},
                    "analyze": {"type": "boolean", "description": "Execute query"},
                },
                "required": ["query"],
            },
        },
        {
            "name": "docker_build_image",
            "description": "Build multi-stage container images from a Dockerfile and push to registry.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "context_dir": {"type": "string", "description": "Build context path"},
                    "tag": {"type": "string", "description": "Image tag"},
                },
                "required": ["context_dir", "tag"],
            },
        },
        {
            "name": "k8s_pod_logs",
            "description": "Fetch recent stdout/stderr logs from a Kubernetes pod container.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "namespace": {"type": "string", "description": "Cluster namespace"},
                    "pod": {"type": "string", "description": "Pod name"},
                },
                "required": ["pod"],
            },
        },
    ]


class TestToolSchemaLazyLoader(unittest.TestCase):
    def test_stub_format_and_byte_compression(self) -> None:
        reg = ToolSchemaRegistry()
        stubs = reg.register_many(_sample_tools())
        self.assertEqual(len(stubs), 3)
        self.assertIn("sql_explain(query, analyze?):", stubs[0].stub_line)
        self.assertLess(stubs[0].stub_bytes, stubs[0].full_bytes)

    def test_bm25_hydrates_relevant_tool_first(self) -> None:
        reg = ToolSchemaRegistry()
        reg.register_many(_sample_tools())
        res = reg.hydrate("container Dockerfile build tag", top_k=1)
        self.assertEqual(res.hydrated_names, ("docker_build_image",))
        self.assertGreater(res.savings_pct, 30.0)

    def test_top_k_capped_at_total_tools(self) -> None:
        reg = ToolSchemaRegistry()
        reg.register_many(_sample_tools())
        res = reg.hydrate("logs", top_k=10)
        self.assertEqual(len(res.hydrated_schemas), 3)

    def test_list_stubs_and_parameter_matching(self) -> None:
        reg = ToolSchemaRegistry()
        reg.register_many(_sample_tools())
        self.assertEqual(len(reg.list_stubs()), 3)
        res = reg.hydrate("Cluster namespace pod", top_k=1)
        self.assertEqual(res.hydrated_names, ("k8s_pod_logs",))

    def test_rejects_duplicate_names_and_empty_registry(self) -> None:
        reg = ToolSchemaRegistry()
        with self.assertRaises(LazyLoaderError):
            reg.hydrate("anything")
        reg.register(ToolDefinition("t1", "desc", {}))
        with self.assertRaises(LazyLoaderError):
            reg.register(ToolDefinition("t1", "desc2", {}))
        with self.assertRaises(LazyLoaderError):
            reg.hydrate("anything", top_k=0)

    def test_cli_demo_and_input_file(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["result"]["hydrated_names"], ["postgres_explain_plan"])
        self.assertGreater(data["result"]["savings_pct"], 50.0)

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tools.json"
            p.write_text(json.dumps({"tools": _sample_tools(), "query": "kubernetes pod logs", "top_k": 1}), encoding="utf-8")
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--input", str(p)])
            self.assertEqual(rc2, 0)
            out = json.loads(buf2.getvalue())
            self.assertEqual(out["hydrated_names"], ["k8s_pod_logs"])
