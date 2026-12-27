"""AnvilGit CLI for serving the API/Smart HTTP forge, seeding, and version inspection."""

from __future__ import annotations

import argparse
import sys

from anvilgit_base import __version__
from anvilgit_base.config import get_settings


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "anvilgit_base.main:app",
        host=args.host or settings.host,
        port=args.port or settings.port,
        reload=bool(args.reload),
    )
    return 0


def _cmd_seed(_args: argparse.Namespace) -> int:
    from anvilgit_base.db.seed import seed_demo_data
    from anvilgit_base.db.session import get_session_factory, init_db

    init_db()
    with get_session_factory()() as session:
        summary = seed_demo_data(session)
    print(f"Seeded AnvilGit demo dataset: {summary}")
    return 0


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"anvilgit {__version__}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="anvilgit", description="AnvilGit Agent-Native Git Forge CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_p = sub.add_parser("serve", help="Start FastAPI + Git Smart HTTP server")
    serve_p.add_argument("--host", default=None)
    serve_p.add_argument("--port", type=int, default=None)
    serve_p.add_argument("--reload", action="store_true")
    serve_p.set_defaults(func=_cmd_serve)

    seed_p = sub.add_parser("seed", help="Initialize schema and seed demo data idempotently")
    seed_p.set_defaults(func=_cmd_seed)

    ver_p = sub.add_parser("version", help="Print AnvilGit version")
    ver_p.set_defaults(func=_cmd_version)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
