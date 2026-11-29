#!/usr/bin/env python3
"""
Setup verification — wrapper for ``python3 -m src.cli verify``.
"""

import sys

from src import cli


def main() -> None:
    cli.main(["verify", *sys.argv[1:]])


if __name__ == "__main__":
    main()
