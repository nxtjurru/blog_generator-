#!/usr/bin/env python3
"""
preprocess.py — Entry point #1. Run this FIRST before generate.py.

USAGE:
  python preprocess.py            → process new source files, append to queue
  python preprocess.py --rebuild  → delete existing queue, reprocess everything

WHAT IT DOES:
  1. Reads config.json from the same directory as this script
  2. Finds all JSON files at the input_file path (single file or folder)
  3. Skips files that were already processed (tracked in processed_sources.json)
  4. Runs each source file through the preprocessing pipeline
  5. Prints a summary showing how many blogs survived each filter

WHY --rebuild EXISTS:
  Normally, running preprocess.py again only processes NEW source files.
  But if you change config settings (like min_word_count or dedup_threshold),
  you want to reprocess everything. --rebuild clears the queue and starts fresh.
"""

import argparse
import json
import os
import sys

# Add this script's directory to Python's import path
# so "from src.preprocessor import ..." works regardless of
# which directory you run the command from
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from src.preprocessor import build_queue
from src.logger import log_preprocess_summary


def resolve_input_file(path):
    """
    Accepts either a single JSON file path or a folder path.
    Returns a sorted list of absolute paths to all JSON files found.

    WHY SUPPORT FOLDERS:
    For 30,000 blogs, you might have multiple source files
    (batch1.json, batch2.json, etc.). Point input_file at the folder
    and the tool processes all of them alphabetically.
    """
    abs_path = os.path.abspath(path)

    if os.path.isfile(abs_path):
        return [abs_path]
    elif os.path.isdir(abs_path):
        files = []
        for fname in sorted(os.listdir(abs_path)):
            if fname.lower().endswith('.json'):
                files.append(os.path.join(abs_path, fname))
        return files
    else:
        print(f"ERROR: Input path not found: {abs_path}")
        sys.exit(1)


def load_processed_sources(file_path):
    """
    Loads the list of source files that have already been preprocessed.
    Returns empty list if the tracking file doesn't exist yet (first run).
    """
    if os.path.exists(file_path):
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def save_processed_sources(file_path, sources):
    """
    Saves the updated list of processed source files.
    Called after each source file is successfully preprocessed.
    """
    abs_path = os.path.abspath(file_path)
    dir_name = os.path.dirname(abs_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    with open(file_path, 'w', encoding='utf-8') as f:
        json.dump(sources, f, indent=2)


def main():
    # ── Parse command-line flags ──
    parser = argparse.ArgumentParser(
        description="Preprocess raw blog JSON files into a generation queue"
    )
    parser.add_argument(
        '--rebuild', action='store_true',
        help='Delete existing queue and reprocess all source files from scratch'
    )
    args = parser.parse_args()

    # ── Load config ──
    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # ── Resolve all file paths relative to the script directory ──
    # This ensures the tool works whether you run it from the project
    # folder or from somewhere else (e.g., "python /path/to/preprocess.py")
    def resolve_path(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    input_path = resolve_path("input_file")
    queue_file = resolve_path("queue_file")
    processed_sources_file = resolve_path("processed_sources_file")

    # Get provider-specific settings for generation target calculation
    provider_name = config.get("provider", "gemini")
    provider_config = config.get(provider_name, {})

    config_params = {
        "max_word_count_cap": provider_config.get("max_word_count_cap", 2000),
        "max_output_tokens": provider_config.get("max_output_tokens", 3000),
        "metadata_only_word_count": provider_config.get("metadata_only_word_count", 600),
        "source_snippet_length": config.get("source_snippet_length", 500),
        "discarded_short_file": resolve_path("discarded_short_file"),
        "discarded_duplicates_file": resolve_path("discarded_duplicates_file"),
    }

    # ── Handle --rebuild flag ──
    if args.rebuild:
        print("  Rebuilding: clearing existing queue and processed sources list...")
        for filepath in [queue_file, processed_sources_file]:
            if os.path.exists(filepath):
                os.remove(filepath)
                print(f"    Deleted: {os.path.basename(filepath)}")
        print()

    # ── Find source files ──
    input_files = resolve_input_file(input_path)
    print(f"  Found {len(input_files)} source file(s)")

    # ── Load already-processed tracker ──
    processed = load_processed_sources(processed_sources_file)

    # ── Process each source file ──
    total_stats = {"total": 0, "after_length": 0, "metadata_only": 0, "after_context": 0, "after_dedup": 0}

    for source_file in input_files:
        if source_file in processed:
            print(f"    Skipping (already processed): {os.path.basename(source_file)}")
            continue

        print(f"    Processing: {os.path.basename(source_file)}...")

        stats = build_queue(
            input_file=source_file,
            queue_file=queue_file,
            min_word_count=config.get("min_word_count", 150),
            dedup_threshold=config.get("dedup_similarity_threshold", 0.6),
            config_params=config_params
        )

        # Accumulate stats (supports multiple source files)
        for key in total_stats:
            total_stats[key] += stats.get(key, 0)

        # Mark this file as processed so it's skipped next time
        processed.append(source_file)
        save_processed_sources(processed_sources_file, processed)

    # ── Print summary ──
    log_preprocess_summary(
        total_stats["total"],
        total_stats["after_length"],
        total_stats["after_context"],
        total_stats["after_dedup"],
        total_stats["metadata_only"]
    )


if __name__ == "__main__":
    main()
