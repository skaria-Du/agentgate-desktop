"""Start the local approval window or run a mock-only scenario."""
import argparse
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--demo", action="store_true", help="execute local mock acceptance scenarios and exit")
    p.add_argument("--db", type=Path, default=Path("agentgate-demo.sqlite"),
                   help="path to the local mock-only SQLite database")
    args = p.parse_args()
    if args.demo:
        from .demo import run_demo

        return run_demo()
    from .ui import run

    return run(args.db)


if __name__ == "__main__":
    raise SystemExit(main())
