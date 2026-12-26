"""CLI entrypoint for tool-schema-lazy-loader."""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .core import LazyLoaderError, ToolSchemaRegistry


def _demo_tools() -> List[dict]:
    return [
        {
            "name": "postgres_explain_plan",
            "description": "Execute EXPLAIN (ANALYZE, BUFFERS) on a read-only PostgreSQL SQL query to diagnose slow scans and index usage.",
            "tags": ["sql", "database", "performance"],
            "inputSchema": {
                "type": "object",
                "properties": {
                    "dsn": {"type": "string", "description": "PostgreSQL connection URI"},
                    "sql": {"type": "string", "description": "Read-only SELECT query to profile"},
                    "buffers": {"type": "boolean", "description": "Include shared buffer hit/read stats"},
                    "format": {"type": "string", "description": "Output format json or text"},
                },
                "required": ["dsn", "sql"],
            },
        },
        {
            "name": "github_open_pull_request",
            "description": "Create a GitHub pull request with reviewers, labels, base branch, and markdown summary body.",
            "tags": ["git", "github", "pr"],
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "Owner/repo slug"},
                    "head": {"type": "string", "description": "Source branch name"},
                    "base": {"type": "string", "description": "Target branch name"},
                    "title": {"type": "string", "description": "Pull request title"},
                    "body": {"type": "string", "description": "Markdown description"},
                },
                "required": ["repo", "head", "base", "title"],
            },
        },
        {
            "name": "cloud_run_deploy_revision",
            "description": "Deploy a container image or source bundle to Google Cloud Run with traffic splitting and scaling caps.",
            "tags": ["gcp", "deploy", "containers"],
            "inputSchema": {
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "GCP project ID"},
                    "service": {"type": "string", "description": "Cloud Run service name"},
                    "region": {"type": "string", "description": "Canonical Cloud Run region"},
                    "image": {"type": "string", "description": "Artifact Registry container image URI"},
                },
                "required": ["project", "service", "region"],
            },
        },
        {
            "name": "redis_memory_stats",
            "description": "Inspect Redis keyspace memory distribution, eviction counters, and fragmentation ratio.",
            "tags": ["cache", "redis"],
            "inputSchema": {
                "type": "object",
                "properties": {
                    "host": {"type": "string", "description": "Redis hostname"},
                    "port": {"type": "integer", "description": "Redis port"},
                },
                "required": ["host"],
            },
        },
        {
            "name": "stripe_refund_charge",
            "description": "Issue a full or partial refund for a settled Stripe payment intent with idempotency key.",
            "tags": ["payments", "billing"],
            "inputSchema": {
                "type": "object",
                "properties": {
                    "payment_intent": {"type": "string", "description": "Stripe PaymentIntent ID"},
                    "amount_cents": {"type": "integer", "description": "Refund amount in cents"},
                    "reason": {"type": "string", "description": "Refund reason code"},
                },
                "required": ["payment_intent"],
            },
        },
    ]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tool-schema-lazy-loader",
        description="Compress tool schemas into 1-line stubs and hydrate top-k via BM25.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in lazy schema hydration demo")
    parser.add_argument("--input", type=str, help="Path to JSON file with 'tools', 'query', optional 'top_k'")
    parser.add_argument("--query", type=str, default="diagnose slow PostgreSQL SQL query", help="Routing query")
    parser.add_argument("--top-k", type=int, default=1, help="Number of full schemas to hydrate")
    args = parser.parse_args(argv)

    try:
        reg = ToolSchemaRegistry()
        if args.demo:
            reg.register_many(_demo_tools())
            res = reg.hydrate(args.query, top_k=args.top_k)
            print(json.dumps({"demo": True, "result": res.to_dict()}, indent=2))
            return 0

        if not args.input:
            parser.error("Provide --input <file.json> or --demo")

        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        tools = raw["tools"] if isinstance(raw, dict) else raw
        query = raw.get("query", args.query) if isinstance(raw, dict) else args.query
        top_k = int(raw.get("top_k", args.top_k)) if isinstance(raw, dict) else args.top_k
        reg.register_many(tools)
        res = reg.hydrate(query, top_k=top_k)
        print(json.dumps(res.to_dict(), indent=2))
        return 0
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, LazyLoaderError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
