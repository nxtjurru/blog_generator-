#!/usr/bin/env python3
"""
run.py — Runs the full blog generation pipeline.

USAGE:
  python run.py               → full pipeline (all 6 steps)
  python run.py --skip-images → skip image fetching (steps 1, 2, 5, 6 only)
  python run.py --dry-run     → pass --dry-run to generate.py, skip steps 5 & 6
  python run.py --rebuild     → pass --rebuild to preprocess.py

WHAT IT DOES:
  1. preprocess.py      — builds/updates the generation queue
  2. generate.py        — generates blogs (parallel with add_images.py)
     add_images.py      — fetches featured images (parallel with generate.py)
  3. merge              — merges images.json into output.json
  4. filter.py          — splits output.json into with-image / no-image files
  5. seo_optimization.py — fixes HTML, AI phrases, alt text, cross-links
  6. category/category.py — classifies blogs and renames fields to final format

Terminal output is color-coded:
  🟦 BLUE  = Blog generation
  🟩 GREEN = Image fetching
"""

import argparse
import json
import subprocess
import sys
import os
import threading

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ──────────────────────────────────────────────────────────────────
# ANSI color codes
# ──────────────────────────────────────────────────────────────────
BLUE = "\033[94m"
GREEN = "\033[92m"
CYAN = "\033[96m"
YELLOW = "\033[93m"
RED = "\033[91m"
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"

# Labels
GEN_TAG = f"{BLUE}{BOLD}[BLOG]{RESET}{BLUE}"
IMG_TAG = f"{GREEN}{BOLD}[IMG] {RESET}{GREEN}"


def enable_ansi_colors():
    """Enable ANSI escape code support and UTF-8 output on Windows 10+."""
    if os.name == 'nt':
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            # Enable ENABLE_VIRTUAL_TERMINAL_PROCESSING
            kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
        except Exception:
            pass
        # Ensure stdout/stderr use UTF-8 encoding for Unicode characters
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


# ──────────────────────────────────────────────────────────────────
# SEQUENTIAL STEP RUNNER
# ──────────────────────────────────────────────────────────────────

def run_step(label, command):
    """
    Runs a pipeline step synchronously and returns True if it succeeded.
    """
    print(f"\n{'='*60}")
    print(f"  STEP: {label}")
    print(f"  Command: {' '.join(command)}")
    print(f"{'='*60}\n")

    result = subprocess.run(command, cwd=SCRIPT_DIR)

    if result.returncode != 0:
        print(f"\n  ERROR: {label} failed with exit code {result.returncode}")
        return False

    print(f"\n  ✓ {label} completed successfully")
    return True


# ──────────────────────────────────────────────────────────────────
# PARALLEL OUTPUT READER
# Reads lines from a subprocess pipe and prints with a colored tag.
# ──────────────────────────────────────────────────────────────────

def stream_output(proc, tag, _color, log_lines, lock):
    """
    Reads stdout from a subprocess line-by-line,
    prefixes each line with a colored tag, and prints it.
    Thread-safe via lock.
    """
    try:
        for raw_line in iter(proc.stdout.readline, ''):
            line = raw_line.rstrip('\n\r')
            if not line.strip():
                continue  # skip blank lines for cleaner output

            log_lines.append(line)

            with lock:
                print(f"  {tag} {line}{RESET}")
    except Exception:
        pass


# ──────────────────────────────────────────────────────────────────
# MERGE IMAGES INTO OUTPUT
# ──────────────────────────────────────────────────────────────────

def merge_images(config):
    """
    Merges images.json into output.json.
    """
    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    output_file = resolve("output_file")
    images_file = resolve("images_file")

    if not os.path.exists(images_file):
        print(f"  {DIM}No images.json found — skipping merge.{RESET}")
        return True

    if not os.path.exists(output_file):
        print(f"  {DIM}No output.json found — skipping merge.{RESET}")
        return True

    with open(images_file, 'r', encoding='utf-8') as f:
        images_map = json.load(f)

    with open(output_file, 'r', encoding='utf-8') as f:
        blogs = json.load(f)

    if not images_map:
        print(f"  {DIM}Images map is empty — nothing to merge.{RESET}")
        return True

    applied = 0
    for blog in blogs:
        original_index = str(blog.get("original_index", -1))
        if original_index in images_map:
            image_url = images_map[original_index]
            if image_url and (not blog.get("featuredImage", "").strip()):
                blog["featuredImage"] = image_url
                applied += 1

    if applied > 0:
        tmp_path = output_file + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(blogs, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, output_file)

    print(f"  ✓ Merged {applied} images into output.json")
    return True


# ──────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────

def main():
    enable_ansi_colors()

    parser = argparse.ArgumentParser(description="Run the full blog generation pipeline")
    parser.add_argument('--skip-images', action='store_true',
                        help='Skip the image fetching step')
    parser.add_argument('--dry-run', action='store_true',
                        help='Pass --dry-run to generate.py')
    parser.add_argument('--rebuild', action='store_true',
                        help='Pass --rebuild to preprocess.py')
    parser.add_argument('--reset', action='store_true',
                        help='Pass --reset to generate.py')
    args = parser.parse_args()

    python = sys.executable

    # ── Load config (needed for merge step) ──
    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # Check if images should be skipped (config or command-line flag)
    skip_images = args.skip_images or config.get("skip_images", False)
    if skip_images and not args.skip_images:
        print(f"  {DIM}Note: Image generation disabled in config.json{RESET}")

    # Determine image fetching mode from config
    # "sequential" → add_images.py (one request at a time, single key rotator)
    # "parallel"   → speed.py      (4 worker threads, one per API key)
    image_mode = config.get("image_mode", "sequential")
    if image_mode == "parallel":
        images_script = os.path.join(SCRIPT_DIR, "speed.py")
        img_mode_label = f"parallel (speed.py — 4 workers)"
    else:
        images_script = os.path.join(SCRIPT_DIR, "add_images.py")
        img_mode_label = f"sequential (add_images.py)"
        if image_mode != "sequential":
            print(f"  {YELLOW}Warning: Unknown image_mode '{image_mode}' — defaulting to sequential{RESET}")

    # Step 1: Preprocess (sequential — must finish before generation starts)
    preprocess_cmd = [python, os.path.join(SCRIPT_DIR, "preprocess.py")]
    if args.rebuild:
        preprocess_cmd.append("--rebuild")

    if not run_step("Preprocessing", preprocess_cmd):
        sys.exit(1)

    # Step 2: Generate + Add Images
    generate_cmd = [python, "-u", os.path.join(SCRIPT_DIR, "generate.py")]
    if args.dry_run:
        generate_cmd.append("--dry-run")
    if args.reset:
        generate_cmd.append("--reset")

    if skip_images or args.dry_run:
        # Sequential: just run generate
        if not run_step("Generation", generate_cmd):
            sys.exit(1)
    else:
        # ── PARALLEL execution with clean, labeled output ──
        images_cmd = [python, "-u", images_script]

        print(f"\n{'='*60}")
        print(f"  {BOLD}PARALLEL: Blog Generation + Image Fetching{RESET}")
        print(f"  {BLUE}[BLOG]{RESET} = Blog generation    "
              f"{GREEN}[IMG]{RESET}  = Image fetching ({img_mode_label})")
        print(f"{'='*60}\n")

        # Start both processes with piped stdout
        gen_proc = subprocess.Popen(
            generate_cmd, cwd=SCRIPT_DIR,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding='utf-8', errors='replace',
            bufsize=1,
        )
        img_proc = subprocess.Popen(
            images_cmd, cwd=SCRIPT_DIR,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding='utf-8', errors='replace',
            bufsize=1,
        )

        # Shared lock for thread-safe printing
        print_lock = threading.Lock()
        gen_log = []
        img_log = []

        # Stream output from both processes in parallel threads
        gen_thread = threading.Thread(
            target=stream_output,
            args=(gen_proc, GEN_TAG, BLUE, gen_log, print_lock),
            daemon=True,
        )
        img_thread = threading.Thread(
            target=stream_output,
            args=(img_proc, IMG_TAG, GREEN, img_log, print_lock),
            daemon=True,
        )

        gen_thread.start()
        img_thread.start()

        # Wait for both processes to finish
        gen_rc = gen_proc.wait()
        img_rc = img_proc.wait()
        gen_thread.join(timeout=5)
        img_thread.join(timeout=5)

        # ── Status report ──
        print(f"\n{'='*60}")
        if gen_rc == 0:
            print(f"  {BLUE}✓ Blog generation completed{RESET}")
        else:
            print(f"  {RED}✗ Blog generation FAILED (exit code {gen_rc}){RESET}")

        if img_rc == 0:
            print(f"  {GREEN}✓ Image fetching completed{RESET}")
        else:
            print(f"  {YELLOW}⚠ Image fetching failed (exit code {img_rc}){RESET}")
        print(f"{'='*60}")

        if gen_rc != 0:
            sys.exit(1)

        # Step 3: Merge images into output
        if img_rc == 0:
            print(f"\n  Merging images into output...")
            merge_images(config)

        # Step 4: Filter blogs with/without images into separate files
        print(f"\n  Filtering blogs by image status...")
        filter_cmd = [python, os.path.join(SCRIPT_DIR, "filter.py")]
        subprocess.run(filter_cmd, cwd=SCRIPT_DIR)

    # Step 5: SEO Optimization
    if not args.dry_run:
        seo_cmd = [python, os.path.join(SCRIPT_DIR, "seo_optimization.py")]
        if not run_step("SEO Optimization", seo_cmd):
            sys.exit(1)

    # Step 6: Category Classification + Field Rename
    if not args.dry_run:
        category_cmd = [python, os.path.join(SCRIPT_DIR, "category", "category.py")]
        if not run_step("Category Classification", category_cmd):
            sys.exit(1)

    # Done
    print(f"\n{'='*60}")
    print(f"  {BOLD}PIPELINE COMPLETE{RESET}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
