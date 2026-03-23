#!/usr/bin/env python3
"""
reset.py — Clears all generated data for a fresh run.

USAGE:
  python reset.py

WHAT IT DELETES:
  - All files in the data/ folder (queue, progress, images, etc.)
  - The __pycache__/ folder (compiled Python bytecode)
  - The output file (from config.json → output_file)
"""

import json
import os
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    print("\n  RESET: Clearing all generated data...\n")

    deleted = 0

    # ── Delete all files in data/ folder ──
    data_dir = os.path.join(SCRIPT_DIR, "data")
    if os.path.exists(data_dir):
        for filename in os.listdir(data_dir):
            filepath = os.path.join(data_dir, filename)
            if os.path.isfile(filepath):
                os.remove(filepath)
                print(f"    Deleted: data/{filename}")
                deleted += 1
        print()

    # ── Delete __pycache__ folders ──
    for root, dirs, files in os.walk(SCRIPT_DIR):
        for d in dirs:
            if d == "__pycache__":
                cache_path = os.path.join(root, d)
                rel_path = os.path.relpath(cache_path, SCRIPT_DIR)
                shutil.rmtree(cache_path)
                print(f"    Deleted: {rel_path}/")
                deleted += 1
    print()

    # ── Delete output file (path from config.json) ──
    config_path = os.path.join(SCRIPT_DIR, "config.json")
    if os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)

        output_file = config.get("output_file", "")
        if output_file and os.path.exists(output_file):
            os.remove(output_file)
            print(f"    Deleted: {output_file}")
            deleted += 1

        # Also delete the .tmp and .wip files if they exist
        for suffix in [".tmp", ".wip"]:
            extra_file = output_file + suffix
            if extra_file and os.path.exists(extra_file):
                os.remove(extra_file)
                print(f"    Deleted: {extra_file}")
                deleted += 1

    # ── Summary ──
    print(f"\n  Done. Deleted {deleted} items. Ready for a fresh run.\n")


if __name__ == "__main__":
    main()
