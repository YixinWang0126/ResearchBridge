"""Local administration, reproducible demo, and benchmark commands."""

import argparse
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from jsonschema import ValidationError

from . import benchmark
from .demo import generate
from .evidence import encode, parse_bundle
from .mcp_server import create_app, run_stdio
from .store import Store


def main(argv=None):
    parser = argparse.ArgumentParser(prog="researchbridge")
    parser.add_argument("--db", type=Path, default=Path(".researchbridge/state.sqlite"))
    sub = parser.add_subparsers(dest="command", required=True)

    publish = sub.add_parser("publish", help="Import one attested bundle")
    publish.add_argument("bundle", type=Path)
    publish.add_argument("--historical", action="store_true", help="Record without an attestation")
    demo = sub.add_parser("init-demo", help="Run deterministic CPU examples and register their evidence")
    demo.add_argument("--corpus", type=Path, default=Path(".researchbridge/corpus"))
    http = sub.add_parser("serve", help="Serve MCP over authenticated loopback HTTP")
    http.add_argument("--port", type=int, default=8484)
    stdio = sub.add_parser("stdio", help="Serve MCP for a local stdio client")
    stdio.add_argument("--receiver", action="store_true", help="Allow local evidence handoff acknowledgment")
    sub.add_parser("inbox", help="List unacknowledged handoffs locally")
    ack = sub.add_parser("ack", help="Acknowledge an exact handoff digest locally")
    ack.add_argument("request_id")
    ack.add_argument("digest")

    export = sub.add_parser("bench-tasks", help="Export task prompts or the evaluation key")
    export.add_argument("--corpus", type=Path, default=Path(".researchbridge/corpus"))
    export.add_argument("--key", action="store_true")
    runner = sub.add_parser("bench-run", help="Run a bounded arm with a local model adapter")
    runner.add_argument("--corpus", type=Path, default=Path(".researchbridge/corpus"))
    runner.add_argument("--case", action="append", default=[], help="Limit a pilot to the specified case ID")
    runner.add_argument("--arm", choices=("files", "bridge"), required=True)
    runner.add_argument("--max-calls", type=int, choices=range(1, 31), default=10)
    runner.add_argument("--max-tool-chars", type=int, default=16000)
    runner.add_argument("adapter", nargs=argparse.REMAINDER)
    score = sub.add_parser("bench-score", help="Score an arm against the generated corpus")
    score.add_argument("--corpus", type=Path, default=Path(".researchbridge/corpus"))
    score.add_argument("answers", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command in {"bench-tasks", "bench-score"}:
            tasks = benchmark.cases(benchmark.corpus(args.corpus))
            if args.command == "bench-score":
                print(encode(benchmark.score(tasks, benchmark.read_jsonl(args.answers))))
            else:
                for row in tasks:
                    print(encode(row if args.key else {key: value for key, value in row.items() if key != "expected"}))
            return 0

        if args.command == "bench-run":
            adapter = args.adapter[1:] if args.adapter[:1] == ["--"] else args.adapter
            if not adapter or not 1 <= args.max_tool_chars <= 100000:
                raise ValueError("Provide a model adapter command and a context budget between 1 and 100,000 characters")
            with TemporaryDirectory(prefix="researchbridge-bench-") as temp:
                isolated = Store(Path(temp) / "benchmark.sqlite")
                for item in benchmark.corpus(args.corpus).values():
                    isolated.publish(item)
                for record in benchmark.evaluate(isolated, args.corpus, adapter, arm=args.arm,
                                                 max_calls=args.max_calls, max_tool_chars=args.max_tool_chars, case_ids=args.case):
                    print(encode(record), flush=True)
            return 0

        store = Store(args.db)
        if args.command == "publish":
            print(encode(store.publish(parse_bundle(args.bundle, historical=args.historical))))
        elif args.command == "init-demo":
            entries = generate(args.corpus)
            for item in entries.values():
                store.publish(item)
            print(encode({"entries": len(entries), "attested": sum(item["audit"] is not None for item in entries.values())}))
        elif args.command == "serve":
            import uvicorn

            uvicorn.run(create_app(store), host="127.0.0.1", port=args.port, access_log=False)
        elif args.command == "stdio":
            asyncio.run(run_stdio(store, receiver=args.receiver))
        elif args.command == "inbox":
            print(encode(store.inbox()))
        elif args.command == "ack":
            print(encode(store.acknowledge(args.request_id, args.digest)))
        return 0
    except (OSError, ValueError, ValidationError, KeyError) as exc:
        print(f"researchbridge: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
