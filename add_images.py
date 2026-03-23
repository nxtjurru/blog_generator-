#!/usr/bin/env python3
"""
add_images.py — Fetches featured images from Pexels for each queue entry.

CAN run IN PARALLEL with generate.py (reads queue.json, not output.json).

USAGE:
  python add_images.py              → fetch images for all queue entries
  python add_images.py --overwrite  → replace ALL images, even existing ones
  python add_images.py --dry-run    → show search queries without fetching

WHAT IT DOES:
  For each entry in queue.json (original data):
  1. Extracts the core subject from the title (most important signal)
  2. Enriches with meta_title/meta_description if title is too short
  3. Falls back to excerpt/category keywords when needed
  4. Searches Pexels for a matching stock photo
  5. Ensures no duplicate images across blogs
  6. Saves results to images.json (original_index → image URL)

After generate.py finishes, run.py merges images.json into output.json.

"""

import argparse
import json
import os
import re
import sys
import requests
from dotenv import load_dotenv

# Load .env file (API keys)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

# Shared stop words from consolidated constants module
from src.constants import IMAGE_NOISE_WORDS, SLUG_NOISE_WORDS
from src.pexels_key_rotator import PexelsKeyRotator

# Import new keyword extractor (priority-based, configurable)
try:
    from keyword_extractor import build_search_query_from_blog
    KEYWORD_EXTRACTOR_AVAILABLE = True
except ImportError:
    KEYWORD_EXTRACTOR_AVAILABLE = False


def enable_utf8_output():
    """Enable UTF-8 output encoding on Windows for Unicode characters (✓, ✗, etc.)."""
    if os.name == 'nt':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


# ──────────────────────────────────────────────────────────────────
# PEXELS API
# ──────────────────────────────────────────────────────────────────

def search_pexels(query, rotator, used_urls=None, page=1, image_size="large"):
    """
    Searches Pexels for a landscape photo matching the query.

    Fetches up to 10 results and picks the one with the best
    aspect ratio for a blog banner (closest to 16:9),
    skipping any URLs already in used_urls.

    image_size options:
      - "original": Full resolution (highest quality, larger file)
      - "large2x":  Very large (~1880px wide)
      - "large":    Large (~940px wide) - RECOMMENDED for blogs
      - "medium":   Medium (~350px wide)
      - "small":    Small (~130px wide)

    Returns the image URL if found, empty string if not.
    """
    if used_urls is None:
        used_urls = set()

    # Validate image size
    valid_sizes = ["original", "large2x", "large", "medium", "small"]
    if image_size not in valid_sizes:
        image_size = "large"

    api_key = rotator.get_current_key()
    try:
        resp = requests.get(
            'https://api.pexels.com/v1/search',
            headers={'Authorization': api_key},
            params={
                'query': query,
                'orientation': 'landscape',
                'per_page': 30,
                'size': 'large',  # Request large pool, we pick size from src
                'page': page,
            },
            timeout=10
        )

        rotator.record_call()

        if resp.status_code != 200:
            print(f"    Pexels API error: {resp.status_code}")
            return ""

        data = resp.json()
        photos = data.get('photos', [])

        if not photos:
            return ""

        # Pick the photo closest to 16:9 that hasn't been used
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

    except requests.exceptions.RequestException as e:
        # Network error — request never reached Pexels, don't count or sleep
        print(f"    Pexels network error (not counted): {e}")
        return ""
    except Exception as e:
        print(f"    Pexels request failed: {e}")
        return ""


# ──────────────────────────────────────────────────────────────────
# SEARCH QUERY BUILDER
#
# Builds precise Pexels search queries by prioritizing the SLUG
# (cleanest signal — no noise, just the core topic), then enriching
# with title/meta fields. Uses category-specific scene mappings
# for abstract topics that don't photograph well.
# ──────────────────────────────────────────────────────────────────

# Words that add no visual meaning for a stock photo search
# Imported from src.constants as IMAGE_NOISE_WORDS (single source of truth)
NOISE_WORDS = IMAGE_NOISE_WORDS

# Slug-specific noise words
# Imported from src.constants as SLUG_NOISE_WORDS (single source of truth)
SLUG_NOISE = SLUG_NOISE_WORDS

# Category-to-scene mapping for abstract topics
# When the slug/title produces abstract results, use these scene-based queries
CATEGORY_SCENES = {
    'traffic & regulations': 'Indian traffic road cars',
    'car safety': 'car safety crash test',
    'car maintenance': 'car mechanic workshop service',
    'car buying guide': 'car showroom dealership',
    'electric vehicles': 'electric car charging station',
    'automotive': 'car road driving',
    'car reviews': 'car road test drive',
}

# Regex patterns to strip from text before extracting keywords
TEXT_STRIP_PATTERNS = [
    r'^\d{4}\s+',              # Leading year: "2026 ..."
    r'\brs\.?\s*[\d,.]+\s*(lakh|crore|cr)\b',  # Prices: "Rs 10.98 lakh"
    r'₹\s*[\d,.]+\s*(lakh|crore|cr)?\b',       # ₹ prices
    r'\btop\s+\d+\b',          # "Top 10", "Top 5"
    r'^\d+\s+',                # Leading number: "10 Best..."
    r'\(\s*\d{4}\s*\)',        # Year in parens: "(2026)"
    r'\b\d{4}\b',              # Standalone year
    r'[:\-–—|]+',              # Colons, dashes, pipes
    r'\b(everything|all)\s+you\s+(need|must|should)\s+to\s+know\b',
]


def _clean_text(text):
    """Strips noise patterns from text, leaving the core subject."""
    cleaned = text
    for pattern in TEXT_STRIP_PATTERNS:
        cleaned = re.sub(pattern, ' ', cleaned, flags=re.IGNORECASE)
    return re.sub(r'\s+', ' ', cleaned).strip()


def _extract_subject_words(text, max_words=4):
    """
    Extracts the most meaningful words from text.
    Removes noise words, short words (≤2 chars), and returns
    up to max_words content words that describe the core subject.
    """
    words = text.split()
    subject = []
    for word in words:
        clean = word.strip('.,!?;:\"\'-()[]{}')
        if not clean or len(clean) <= 2:
            continue
        if clean.lower() in NOISE_WORDS:
            continue
        subject.append(clean)
        if len(subject) >= max_words:
            break
    return subject


def _extract_slug_keywords(slug, max_words=4):
    """
    Extracts meaningful keywords from a URL slug.

    Slug is the cleanest signal — it's already stripped of noise by
    whoever created the URL. We just need to split on hyphens and
    filter out common slug noise words.

    Examples:
      "hyundai-creta-vs-kia-seltos" → ["hyundai", "creta", "kia", "seltos"]
      "comparison-renault-duster-vs-tata-curvv" → ["renault", "duster", "tata", "curvv"]
      "tata-punch-ev-facelift" → ["tata", "punch"]
      "e-challan-status-and-payment-online" → ["challan"]
    """
    if not slug:
        return []

    parts = slug.split('-')
    keywords = []
    seen = set()
    for part in parts:
        if not part or len(part) <= 1:
            continue
        if part.lower() in SLUG_NOISE:
            continue
        # Skip pure numbers (years, prices)
        if part.isdigit():
            continue
        # Deduplicate (e.g. "tata-punch-vs-old-tata-punch")
        if part.lower() in seen:
            continue
        seen.add(part.lower())
        keywords.append(part.capitalize())
        if len(keywords) >= max_words:
            break
    return keywords


def build_search_query(queue_entry):
    """
    Builds a precise Pexels search query from original queue data.

    STRATEGY (priority order):
      1. SLUG — cleanest signal, already noise-free (e.g. "hyundai-creta-vs-kia-seltos")
      2. TITLE — specific nouns: brand names, car models, places
      3. META TITLE / META DESCRIPTION — additional specific subjects
      4. CATEGORY SCENE — for abstract topics, use a photographable scene
      5. RAW KEYWORDS — absolute fallback

    Returns a search query string (2-4 words, focused on the subject).
    """
    slug = queue_entry.get("slug", "")
    title = queue_entry.get("title", "")
    meta_title = queue_entry.get("meta_title", "")
    meta_description = queue_entry.get("meta_description", "")
    category = queue_entry.get("category", "")
    keywords = queue_entry.get("keywords", "")

    # ── Step 1: Slug is the primary signal ──
    slug_words = _extract_slug_keywords(slug, max_words=4)

    if len(slug_words) >= 2:
        return " ".join(slug_words[:4])

    # ── Step 2: Enrich slug with title keywords ──
    cleaned_title = _clean_text(title)
    title_words = _extract_subject_words(cleaned_title, max_words=4)

    combined = list(slug_words)
    seen = {w.lower() for w in combined}
    for w in title_words:
        if w.lower() not in seen:
            combined.append(w)
            seen.add(w.lower())
        if len(combined) >= 4:
            break

    if len(combined) >= 2:
        return " ".join(combined[:4])

    # ── Step 3: Enrich with meta_title / meta_description ──
    for meta_field in [meta_title, meta_description]:
        if meta_field and len(meta_field) > 15:
            cleaned_meta = _clean_text(meta_field)
            meta_words = _extract_subject_words(cleaned_meta, max_words=4)
            for w in meta_words:
                if w.lower() not in seen:
                    combined.append(w)
                    seen.add(w.lower())
                if len(combined) >= 4:
                    break
            if len(combined) >= 2:
                return " ".join(combined[:4])

    # ── Step 4: Category scene mapping (for abstract topics) ──
    if category:
        scene = CATEGORY_SCENES.get(category.lower().strip())
        if scene:
            return scene

    # ── Step 5: Raw keywords fallback ──
    if keywords:
        kw_list = [w.strip().capitalize() for w in keywords.split(",")
                   if len(w.strip()) >= 3 and w.strip().lower() not in NOISE_WORDS]
        if kw_list:
            return " ".join(kw_list[:3])

    # ── Step 6: Absolute fallback ──
    return "car automobile road"


def build_query(queue_entry, use_new_extractor=True):
    """
    Unified query builder - uses new priority-based extractor if available,
    falls back to the legacy rule-based builder.

    The new extractor uses configurable keyword profiles that can be
    customized via keyword_manager.py CLI tool.
    """
    if use_new_extractor and KEYWORD_EXTRACTOR_AVAILABLE:
        try:
            # Map queue_entry fields to the format expected by keyword_extractor
            blog = {
                "title": queue_entry.get("title", ""),
                "slug": queue_entry.get("slug", ""),
                "metaTitle": queue_entry.get("meta_title", ""),
                "category": queue_entry.get("category", ""),
            }
            query = build_search_query_from_blog(blog, max_words=3)
            if query and len(query) >= 3:
                return query
        except Exception as e:
            print(f"    Warning: New extractor failed ({e}), using legacy")

    # Fallback to legacy builder
    return build_search_query(queue_entry)


# ──────────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────────

def _save_images_map(images_map, images_file):
    """
    Saves the images map to disk using atomic write.
    Called periodically during processing to enable crash recovery.
    """
    tmp_path = images_file + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(images_map, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, images_file)


# ──────────────────────────────────────────────────────────────────
# MAIN PIPELINE
# ──────────────────────────────────────────────────────────────────

def main():
    enable_utf8_output()  # Fix Windows Unicode output

    parser = argparse.ArgumentParser(
        description="Fetch featured images from Pexels for queue entries"
    )
    parser.add_argument('--overwrite', action='store_true',
                        help='Replace existing images (default: skip entries that already have images)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show search queries without actually fetching images')
    args = parser.parse_args()

    # ── Load config ──
    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    key1 = os.environ.get("PEXELS_API_KEY_1") or config.get("pexels_api_key_1", "")
    key2 = os.environ.get("PEXELS_API_KEY_2") or config.get("pexels_api_key_2", "")
    key3 = os.environ.get("PEXELS_API_KEY_3") or config.get("pexels_api_key_3", "")
    key4 = os.environ.get("PEXELS_API_KEY_4") or config.get("pexels_api_key_4", "")
    keys = [k.strip() for k in [key1, key2, key3, key4] if k and k.strip()]

    if not keys:
        print("  ERROR: No Pexels API configs found in .env or config.json")
        sys.exit(1)

    use_new_extractor = config.get("use_keyword_extractor", True)
    image_size = config.get("image_size", "large")  # large recommended for blogs
    rotator = PexelsKeyRotator(
        keys=keys,
        state_file=os.path.join(SCRIPT_DIR, "data", "pexels_rotation.json"),
        slot_limit=config.get("pexels_key_slot_limit", 200)
    )
    if not args.dry_run:
        rotator.validate_keys()

    # ── Resolve file paths ──
    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    queue_file = resolve("queue_file")
    images_file = resolve("images_file")
    max_api_calls = config.get("max_api_calls", 1500)

    # Blog generation stops at the LOWER of max_api_calls and
    # provider's max_requests (e.g. gemini.paid_tier.max_requests).
    # Image generation must use the same effective limit.
    provider_name = config.get("provider", "gemini")
    provider_config = config.get(provider_name, {})
    paid_tier = provider_config.get("paid_tier", {})
    max_requests = paid_tier.get("max_requests", max_api_calls)
    effective_limit = min(max_api_calls, max_requests)

    # ── Load queue (original data) ──
    if not os.path.exists(queue_file):
        print("  ERROR: Queue file not found. Run preprocess.py first.")
        sys.exit(1)

    with open(queue_file, 'r', encoding='utf-8') as f:
        queue = json.load(f)

    # ── Load existing images (for resume support) ──
    images_map = {}
    if os.path.exists(images_file) and not args.overwrite:
        try:
            with open(images_file, 'r', encoding='utf-8') as f:
                images_map = json.load(f)
        except (json.JSONDecodeError, IOError):
            images_map = {}

    # Track all used URLs to prevent duplicates
    used_urls = set(images_map.values())

    # ── Cap to max_api_calls entries ──
    # Blog generation processes the queue sequentially and stops at effective_limit.
    # Image generation must process the SAME first N entries so that
    # image N always matches blog N (keyed by original_index).
    entries_to_process = queue[:effective_limit]

    extractor_mode = "priority-based" if (use_new_extractor and KEYWORD_EXTRACTOR_AVAILABLE) else "legacy"
    print(f"  Mode: {extractor_mode} keyword extraction (reading from queue.json)")
    print(f"  Image size: {image_size}")
    print(f"  Entries to process: {len(entries_to_process)}")
    print(f"  Effective limit: {effective_limit} (max_api_calls={max_api_calls}, max_requests={max_requests})")
    if images_map:
        print(f"  Already fetched: {len(images_map)} images (will skip)")
    print()

    # ── Process each queue entry ──
    images_added = 0
    images_skipped = 0
    images_failed = 0
    total_to_process = len(entries_to_process)

    for i, entry in enumerate(entries_to_process):
        original_index = entry.get("original_index", i)
        idx_key = str(original_index)
        title = entry.get("title", "Unknown")
        short_title = title[:55] + "..." if len(title) > 55 else title

        # Skip entries that already have images (unless --overwrite)
        if idx_key in images_map and not args.overwrite:
            images_skipped += 1
            continue

        # Build search query from original queue data
        search_query = build_query(entry, use_new_extractor)

        # ── Post-process: Brand-only query detection ──
        query_words = search_query.lower().split()
        known_brands = {
            "toyota", "honda", "ford", "chevrolet", "bmw", "mercedes", "audi", 
            "volkswagen", "hyundai", "kia", "nissan", "mazda", "subaru", "lexus", 
            "porsche", "ferrari", "tesla", "jeep", "ram", "dodge", "buick", 
            "cadillac", "gmc", "acura", "infiniti", "maruti", "suzuki", "tata", 
            "mahindra", "renault", "skoda", "mg", "volvo", "ola", "ather", 
            "altigreen", "hero", "bajaj", "tvs", "triumph", "ktm", "royal", 
            "enfield", "jaguar", "rover", "rolls", "royce", "peugeot", 
            "continental", "ampere", "greencell", "pbel"
        }
        two_wheeler_brands = {
            "ola", "ather", "hero", "bajaj", "tvs", "triumph", "ktm", "royal", "enfield"
        }
        
        if query_words and all(w in known_brands for w in query_words):
            if any(w in two_wheeler_brands for w in query_words):
                search_query += " motorcycle"
            else:
                search_query += " car"

        # ── Dry run ──
        if args.dry_run:
            print(f'  [{i+1}/{total_to_process}] "{short_title}"')
            print(f'    → Query: "{search_query}"')
            continue

        # ── Search Pexels ──
        pexels_url = search_pexels(search_query, rotator, used_urls, image_size=image_size)

        # If returned a duplicate or nothing, try page 2
        if not pexels_url:
            pexels_url = search_pexels(search_query, rotator, used_urls, page=2, image_size=image_size)

        # If still nothing, try a broader query from title words
        if not pexels_url:
            broad_query = " ".join(title.split()[:3])
            pexels_url = search_pexels(broad_query, rotator, used_urls, image_size=image_size)

        # ── Save result ──
        if pexels_url:
            images_map[idx_key] = pexels_url
            used_urls.add(pexels_url)
            print(f'  [{i+1}/{total_to_process}] ✓ Image for: "{short_title}"')
            images_added += 1
        else:
            images_failed += 1
            print(f'  [{i+1}/{total_to_process}] ✗ No image for: "{short_title}"')

        # Periodic save every 10 images for crash recovery
        if images_added > 0 and images_added % 10 == 0:
            _save_images_map(images_map, images_file)
            print(f'    (checkpoint: saved {len(images_map)} images to disk)')

    # ── Save images map (final atomic write) ──
    if not args.dry_run and images_added > 0:
        _save_images_map(images_map, images_file)

    # ── Print summary ──
    print()
    print("-" * 40)
    print("  IMAGE FETCHING SUMMARY")
    print("-" * 40)
    print(f"  Images fetched  : {images_added}")
    print(f"  Already had     : {images_skipped}")
    print(f"  Failed to find  : {images_failed}")
    print(f"  Total entries   : {len(queue)}")
    print(f"  Unique images   : {len(used_urls)}")
    print("-" * 40)
    rotator.print_summary()
    print()


if __name__ == "__main__":
    main()
