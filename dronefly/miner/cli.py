import argparse
import sys

from dronefly.miner.cpu import UnsupportedCPUError
from dronefly.miner.fts import load_fts_data


def build():
    load_fts_data()


def main() -> int:
    parser = argparse.ArgumentParser(prog="dronefly-miner")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "build", help="Load FTS taxa into the database for all languages."
    )

    args = parser.parse_args()

    if args.command == "build":
        try:
            build()
        except UnsupportedCPUError as exc:
            print(f"dronefly-miner: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
