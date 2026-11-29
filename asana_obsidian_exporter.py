#!/usr/bin/env python3
"""
Asana to Obsidian Vault Exporter — wrapper for ``python3 -m src.cli export``.
"""

import sys

from src import cli


def main() -> None:
    cli.main(["export", *sys.argv[1:]])


if __name__ == "__main__":
    main()
