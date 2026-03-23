"""
src/checkpoint.py — Save and load generation progress.

WHY THIS EXISTS:
  If you're generating 1500 blogs and your machine crashes at blog #743,
  you don't want to start over. The checkpoint file records exactly where
  you left off, so the next run picks up at blog #744.

HOW IT WORKS:
  - checkpoint.save() is called after EVERY successful blog generation
  - checkpoint.load() is called once at startup to check for existing progress
  - The checkpoint file is a small JSON file (progress.json)

WHAT'S SAVED:
  - last_completed_index: position in queue.json (-1 means nothing done)
  - budget state: calls_made, calls_today, current_date
  - These are enough to fully restore the pipeline state

CRITICAL: Save happens after EVERY blog, not in batches.
This means at most 1 blog of work is lost on crash.
"""

import json
import os


def load(progress_file):
    """
    Loads the checkpoint from disk.

    Returns the saved dict if the file exists,
    or None if there's no checkpoint (first run).

    The returned dict contains:
    - last_completed_index: int (-1 if nothing completed)
    - calls_made: int
    - calls_today: int
    - current_date: str (YYYY-MM-DD)
    """
    if not os.path.exists(progress_file):
        return None

    with open(progress_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def save(progress_file, data):
    """
    Saves the current progress to disk.

    Uses atomic write: writes to a .tmp file first, then renames.
    This prevents a half-written file if the machine crashes
    mid-write. You either get the old file or the new file,
    never a corrupted one.

    Args:
        progress_file: path to save (usually data/progress.json)
        data: dict with last_completed_index and budget state
    """
    # Ensure the directory exists
    abs_path = os.path.abspath(progress_file)
    dir_name = os.path.dirname(abs_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)

    # Atomic write: write to temp file, then rename
    tmp_path = progress_file + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)

    # os.replace() is atomic on both Linux and Windows
    os.replace(tmp_path, progress_file)
