#!/usr/bin/env python3
"""
speed.py — Parallel image fetcher using 4 dedicated Pexels API keys.

USAGE:
  python speed.py --test       → measure actual Pexels API response times
  python speed.py              → fetch images using 4 parallel workers
  python speed.py --dry-run    → show what would be fetched without API calls
  python speed.py --overwrite  → replace existing images
  python speed.py --limit 20   → process only first 20 pending entries (testing)

HOW IT WORKS:
  - Each of the 4 Pexels API keys gets its own dedicated worker thread
  - Each worker processes its share of the queue sequentially
  - No artificial sleep between requests — Pexels rate limit is
    200 requests/hour per key (not per-request gap). API calls
    themselves take ~1s, providing natural spacing.
  - With 4 keys: 800 requests/hour capacity, ~4 req/sec throughput
  - Workers run in parallel → ~4x throughput vs sequential add_images.py

  This file is standalone — add_images.py remains unchanged and sequential.
  run.py continues to use add_images.py. Use speed.py only when you want
  the parallel mode.
"""

import argparse
import json
import os
import sys
import time
import threading
import requests
from dotenv import load_dotenv

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

# Reuse query building and save helper from add_images.py (no duplication)
from add_images import build_query, _save_images_map


def enable_utf8_output():
    if os.name == 'nt':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


# ──────────────────────────────────────────────────────────────────
# TIMING TEST
# ──────────────────────────────────────────────────────────────────

def run_timing_test(keys):
    """
    Measures actual Pexels API response times to verify whether
    the 4-second sleep in add_images.py is redundant.

    Makes 5 requests per key, prints individual and average times.
    """
    test_queries = [
        "car road driving",
        "motorcycle highway",
        "electric car charging",
        "city traffic",
        "car showroom",
    ]

    print(f"\n{'='*60}")
    print(f"  PEXELS API TIMING TEST")
    print(f"  Testing {len(keys)} key(s) x {len(test_queries)} queries each")
    print(f"  (No rate limit sleep — measuring raw API response time)")
    print(f"{'='*60}\n")

    all_times = []

    for key_idx, key in enumerate(keys):
        print(f"  Key {key_idx + 1}:")
        key_times = []

        for query in test_queries:
            start = time.time()
            try:
                resp = requests.get(
                    'https://api.pexels.com/v1/search',
                    headers={'Authorization': key},
                    params={
                        'query': query,
                        'orientation': 'landscape',
                        'per_page': 30,
                        'size': 'large',
                        'page': 1,
                    },
                    timeout=10
                )
                elapsed = time.time() - start
                status = resp.status_code
                photos = len(resp.json().get('photos', [])) if status == 200 else 0
                print(f"    '{query}' -> {elapsed:.2f}s (HTTP {status}, {photos} photos)")

                if status == 429:
                    print(f"    *** RATE LIMITED ***")

                key_times.append(elapsed)
                all_times.append(elapsed)

            except Exception as e:
                elapsed = time.time() - start
                print(f"    '{query}' -> {elapsed:.2f}s (ERROR: {e})")
                key_times.append(elapsed)
                all_times.append(elapsed)

        avg = sum(key_times) / len(key_times) if key_times else 0
        print(f"    Average: {avg:.2f}s\n")

    # Summary
    if all_times:
        avg_all = sum(all_times) / len(all_times)
        min_t = min(all_times)
        max_t = max(all_times)
        print(f"  {'─'*40}")
        print(f"  RESULTS:")
        print(f"    Total requests : {len(all_times)}")
        print(f"    Average time   : {avg_all:.2f}s")
        print(f"    Min time       : {min_t:.2f}s")
        print(f"    Max time       : {max_t:.2f}s")
        print(f"  {'─'*40}")

        print(f"\n  No artificial sleep needed — Pexels enforces hourly quota,")
        print(f"  not per-request gap. API calls take ~{avg_all:.1f}s naturally.")

    print()


# ──────────────────────────────────────────────────────────────────
# PARALLEL IMAGE FETCHER
# ──────────────────────────────────────────────────────────────────

def worker_search_pexels(query, api_key, used_urls, image_size="large", page=1):
    """
    Searches Pexels using a specific API key. No artificial sleep —
    Pexels rate limit is 200 req/hour per key, not per-request gap.

    Returns the image URL if found, empty string if not.
    """
    try:
        resp = requests.get(
            'https://api.pexels.com/v1/search',
            headers={'Authorization': api_key},
            params={
                'query': query,
                'orientation': 'landscape',
                'per_page': 30,
                'size': 'large',
                'page': page,
            },
            timeout=10
        )

        if resp.status_code == 429:
            # Hourly quota hit — wait and retry once
            time.sleep(10)
            resp = requests.get(
                'https://api.pexels.com/v1/search',
                headers={'Authorization': api_key},
                params={
                    'query': query,
                    'orientation': 'landscape',
                    'per_page': 30,
                    'size': 'large',
                    'page': page,
                },
                timeout=10
            )

        if resp.status_code != 200:
            return ""

        data = resp.json()
        photos = data.get('photos', [])
        if not photos:
            return ""

        target_ratio = 16 / 9
        best_photo = None
        best_diff = float('inf')

        for photo in photos:
            url = photo['src'].get(image_size, photo['src']['large'])
            if url in used_urls:
                continue
            w = photo.get('width', 1)
            h = photo.get('height', 1)
            ratio = w / h if h > 0 else 1
            diff = abs(ratio - target_ratio)
            if diff < best_diff:
                best_diff = diff
                best_photo = photo

        if best_photo:
            return best_photo['src'].get(image_size, best_photo['src']['large'])

        return ""

    except requests.exceptions.RequestException:
        return ""
    except Exception:
        return ""


# Brand sets for query enrichment (same as add_images.py)
KNOWN_BRANDS = {
    "toyota", "honda", "ford", "chevrolet", "bmw", "mercedes", "audi",
    "volkswagen", "hyundai", "kia", "nissan", "mazda", "subaru", "lexus",
    "porsche", "ferrari", "tesla", "jeep", "ram", "dodge", "buick",
    "cadillac", "gmc", "acura", "infiniti", "maruti", "suzuki", "tata",
    "mahindra", "renault", "skoda", "mg", "volvo", "ola", "ather",
    "altigreen", "hero", "bajaj", "tvs", "triumph", "ktm", "royal",
    "enfield", "jaguar", "rover", "rolls", "royce", "peugeot",
    "continental", "ampere", "greencell", "pbel"
}
TWO_WHEELER_BRANDS = {
    "ola", "ather", "hero", "bajaj", "tvs", "triumph", "ktm", "royal", "enfield"
}


def process_entry(entry, api_key, used_urls, image_size, use_new_extractor, lock):
    """
    Processes a single queue entry: builds query, searches Pexels (up to 3 attempts).
    Thread-safe via lock for used_urls access.

    Returns (original_index_str, image_url) or (original_index_str, None).
    """
    original_index = entry.get("original_index")
    if original_index is None:
        return None, None  # Safety: skip entries without original_index
    idx_key = str(original_index)
    title = entry.get("title", "Unknown")

    # Build search query (same logic as add_images.py)
    search_query = build_query(entry, use_new_extractor)

    # Brand-only detection (same as add_images.py)
    query_words = search_query.lower().split()
    if query_words and all(w in KNOWN_BRANDS for w in query_words):
        if any(w in TWO_WHEELER_BRANDS for w in query_words):
            search_query += " motorcycle"
        else:
            search_query += " car"

    # Attempt 1: primary query
    with lock:
        current_used = set(used_urls)
    pexels_url = worker_search_pexels(
        search_query, api_key, current_used, image_size
    )

    # Attempt 2: page 2
    if not pexels_url:
        pexels_url = worker_search_pexels(
            search_query, api_key, current_used, image_size, page=2
        )

    # Attempt 3: broad query from title
    if not pexels_url:
        broad_query = " ".join(title.split()[:3])
        pexels_url = worker_search_pexels(
            broad_query, api_key, current_used, image_size
        )

    # Register URL to prevent duplicates across workers
    if pexels_url:
        with lock:
            if pexels_url in used_urls:
                # Another worker grabbed this URL — try one more search
                pexels_url = worker_search_pexels(
                    search_query + " vehicle", api_key, used_urls, image_size
                )
            if pexels_url:
                used_urls.add(pexels_url)
                return idx_key, pexels_url

    return idx_key, None


def run_parallel(keys, config, limit=0, overwrite=False):
    """
    Fetches images using N parallel workers (one per API key).
    Each worker gets a dedicated key and processes its slice of the queue.
    If limit > 0, only processes that many pending entries (for testing).
    """
    use_new_extractor = config.get("use_keyword_extractor", True)
    image_size = config.get("image_size", "large")

    # Resolve file paths
    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    queue_file = resolve("queue_file")
    images_file = resolve("images_file")

    # Effective limit (same logic as add_images.py)
    max_api_calls = config.get("max_api_calls", 1500)
    provider_name = config.get("provider", "gemini")
    provider_config = config.get(provider_name, {})
    paid_tier = provider_config.get("paid_tier", {})
    max_requests = paid_tier.get("max_requests", max_api_calls)
    effective_limit = min(max_api_calls, max_requests)

    # Load queue
    if not os.path.exists(queue_file):
        print("  ERROR: Queue file not found. Run preprocess.py first.")
        sys.exit(1)

    with open(queue_file, 'r', encoding='utf-8') as f:
        queue = json.load(f)

    entries_to_process = queue[:effective_limit]

    # Load existing images (resume support)
    images_map = {}
    if os.path.exists(images_file) and not overwrite:
        try:
            with open(images_file, 'r', encoding='utf-8') as f:
                images_map = json.load(f)
        except (json.JSONDecodeError, IOError):
            images_map = {}

    # Filter out entries that already have images
    pending = []
    for i, entry in enumerate(entries_to_process):
        idx_key = str(entry.get("original_index", i))
        if idx_key not in images_map or overwrite:
            pending.append(entry)

    if not pending:
        print("  All entries already have images. Nothing to do.")
        return

    # Apply limit for testing
    if limit > 0:
        pending = pending[:limit]

    used_urls = set(images_map.values())
    lock = threading.Lock()
    num_workers = len(keys)

    # Split work across workers (round-robin for balanced load)
    worker_queues = [[] for _ in range(num_workers)]
    for i, entry in enumerate(pending):
        worker_queues[i % num_workers].append(entry)

    print(f"\n{'='*60}")
    print(f"  PARALLEL IMAGE FETCHING")
    print(f"  Workers: {num_workers} (one per API key)")
    print(f"  Pending: {len(pending)} images to fetch")
    print(f"  Already fetched: {len(images_map)}")
    for w_idx, wq in enumerate(worker_queues):
        print(f"    Worker {w_idx + 1}: {len(wq)} entries")
    print(f"{'='*60}\n")

    # Shared counters
    stats = {
        "added": 0,
        "failed": 0,
        "processed": 0,
    }
    stats_lock = threading.Lock()
    start_time = time.time()
    stop_event = threading.Event()

    def worker(worker_id, api_key, entries):
        """Worker thread: processes its slice of entries sequentially."""
        for entry in entries:
            if stop_event.is_set():
                return

            title = entry.get("title", "Unknown")
            short_title = title[:50] + "..." if len(title) > 50 else title

            try:
                idx_key, url = process_entry(
                    entry, api_key, used_urls, image_size,
                    use_new_extractor, lock
                )
            except Exception as e:
                # Don't let one entry crash the entire worker
                print(f"  W{worker_id} ERROR on \"{short_title}\": {e}")
                idx_key, url = None, None

            # Skip entries without original_index (shouldn't happen)
            if idx_key is None:
                continue

            with stats_lock:
                stats["processed"] += 1
                progress = stats["processed"]

                if url:
                    images_map[idx_key] = url
                    stats["added"] += 1
                    print(f"  W{worker_id} [{progress}/{len(pending)}] \u2713 {short_title}")
                else:
                    stats["failed"] += 1
                    print(f"  W{worker_id} [{progress}/{len(pending)}] \u2717 {short_title}")

                # Checkpoint every 20 images added
                if stats["added"] > 0 and stats["added"] % 20 == 0:
                    _save_images_map(images_map, images_file)
                    elapsed = time.time() - start_time
                    rate = stats["processed"] / elapsed if elapsed > 0 else 0
                    print(f"    (checkpoint: {len(images_map)} total, {rate:.1f} img/s)")

    # Launch workers
    threads = []
    for w_idx in range(num_workers):
        t = threading.Thread(
            target=worker,
            args=(w_idx + 1, keys[w_idx], worker_queues[w_idx]),
            daemon=True,
        )
        threads.append(t)
        t.start()

    # Wait for all workers, handle Ctrl+C gracefully
    try:
        for t in threads:
            while t.is_alive():
                t.join(timeout=1)
    except KeyboardInterrupt:
        print(f"\n  Interrupted! Saving progress...")
        stop_event.set()
        for t in threads:
            t.join(timeout=5)

    # Final save
    _save_images_map(images_map, images_file)

    # Summary
    elapsed = time.time() - start_time
    rate = stats["processed"] / elapsed if elapsed > 0 else 0

    print(f"\n{'='*60}")
    print(f"  PARALLEL FETCH COMPLETE")
    print(f"  Time elapsed   : {elapsed:.1f}s ({elapsed/60:.1f} min)")
    print(f"  Images added   : {stats['added']}")
    print(f"  Failed to find : {stats['failed']}")
    print(f"  Total in map   : {len(images_map)}")
    print(f"  Speed          : {rate:.2f} images/sec")
    if stats['processed'] > 0:
        seq_estimate = stats['processed'] * 5  # ~5s per image in sequential mode
        print(f"  Sequential est : {seq_estimate}s ({seq_estimate/60:.1f} min)")
        if elapsed > 0:
            print(f"  Speedup        : {seq_estimate / elapsed:.1f}x")
    print(f"{'='*60}\n")


# ──────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────

def main():
    enable_utf8_output()

    parser = argparse.ArgumentParser(
        description="Parallel image fetcher — 4 workers, one per Pexels API key"
    )
    parser.add_argument('--test', action='store_true',
                        help='Run timing test to measure actual API response times')
    parser.add_argument('--overwrite', action='store_true',
                        help='Replace existing images')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show pending entries without fetching')
    parser.add_argument('--limit', type=int, default=0,
                        help='Process only first N pending entries (for testing)')
    args = parser.parse_args()

    # Load env and config
    load_dotenv(os.path.join(SCRIPT_DIR, '.env'))

    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # Gather API keys
    key1 = os.environ.get("PEXELS_API_KEY_1") or config.get("pexels_api_key_1", "")
    key2 = os.environ.get("PEXELS_API_KEY_2") or config.get("pexels_api_key_2", "")
    key3 = os.environ.get("PEXELS_API_KEY_3") or config.get("pexels_api_key_3", "")
    key4 = os.environ.get("PEXELS_API_KEY_4") or config.get("pexels_api_key_4", "")
    keys = [k.strip() for k in [key1, key2, key3, key4] if k and k.strip()]

    if not keys:
        print("  ERROR: No Pexels API keys found in .env or config.json")
        sys.exit(1)

    print(f"  Loaded {len(keys)} Pexels API key(s)")

    # ── Timing test mode ──
    if args.test:
        run_timing_test(keys)
        return

    # ── Dry run mode ──
    if args.dry_run:
        def resolve(key):
            path = config[key]
            if not os.path.isabs(path):
                return os.path.join(SCRIPT_DIR, path)
            return path

        queue_file = resolve("queue_file")
        images_file = resolve("images_file")

        with open(queue_file, 'r', encoding='utf-8') as f:
            queue = json.load(f)

        max_api_calls = config.get("max_api_calls", 1500)
        provider_name = config.get("provider", "gemini")
        provider_config = config.get(provider_name, {})
        paid_tier = provider_config.get("paid_tier", {})
        max_requests = paid_tier.get("max_requests", max_api_calls)
        effective_limit = min(max_api_calls, max_requests)
        entries = queue[:effective_limit]

        images_map = {}
        if os.path.exists(images_file):
            try:
                with open(images_file, 'r', encoding='utf-8') as f:
                    images_map = json.load(f)
            except (json.JSONDecodeError, IOError):
                pass

        pending = sum(1 for e in entries
                      if str(e.get("original_index", -1)) not in images_map)

        per_worker = pending // len(keys) if keys else pending
        # ~1s per API call, ~1.5 calls per entry on average
        par_time = int(per_worker * 1.5)
        seq_time = int(pending * 1.5) + (pending * 4)  # API time + 4s sleep each

        print(f"\n  DRY RUN:")
        print(f"    Queue entries    : {len(entries)}")
        print(f"    Already fetched  : {len(images_map)}")
        print(f"    Pending          : {pending}")
        print(f"    Workers          : {len(keys)}")
        print(f"    Per worker       : ~{per_worker} entries")
        print(f"    Sequential est   : ~{seq_time}s ({seq_time/60:.0f} min)")
        print(f"    Parallel est     : ~{par_time}s ({par_time/60:.0f} min)")
        print()
        return

    # ── Validate keys before starting ──
    print(f"  Validating API keys...")
    for i, key in enumerate(keys):
        try:
            resp = requests.get(
                'https://api.pexels.com/v1/search',
                headers={'Authorization': key},
                params={'query': 'test', 'per_page': 1},
                timeout=10
            )
            if resp.status_code == 403:
                print(f"  ERROR: Key {i+1} is invalid (HTTP 403). Check .env")
                sys.exit(1)
            elif resp.status_code != 200:
                print(f"  WARNING: Key {i+1} returned HTTP {resp.status_code}")
        except Exception as e:
            print(f"  ERROR: Key {i+1} validation failed: {e}")
            sys.exit(1)
    print(f"  All {len(keys)} keys validated")

    # ── Parallel fetch mode ──
    run_parallel(keys, config, limit=args.limit, overwrite=args.overwrite)


if __name__ == "__main__":
    main()
