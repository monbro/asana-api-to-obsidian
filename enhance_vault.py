#!/usr/bin/env python3
"""
Vault enhancement — wrapper for ``python3 -m src.cli enhance``.
"""

import sys

from src import cli


def main() -> None:
    cli.main(["enhance", *sys.argv[1:]])


if __name__ == "__main__":
    main()
