"""Compatibility entry point: preview additive copies instead of replacing folders."""

import sys

from ai_sync_engine import main

if __name__ == "__main__":
    raise SystemExit(main(["sync", "--skills", *sys.argv[1:]]))
