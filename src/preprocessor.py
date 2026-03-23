"""
src/preprocessor.py — Turns raw scraped blog JSON into a clean generation queue.

THE PIPELINE:
  Raw JSON → strip HTML → count words → detect content type →
  extract headings → extract keywords → filter short blogs →
  filter missing context → remove duplicates → build queue entries

WHAT EACH QUEUE ENTRY CONTAINS:
  - original_index: position in queue (for tracking and image matching later)
  - title, excerpt, category: from the source blog
  - word_count: actual word count of the source content
  - content_type: detected type (listicle, guide, article, etc.)
  - keywords: top 8 meaningful words extracted locally (free, no API)
  - source_snippet: first 150 words of plain text (gives Gemini real substance)
  - source_image_url: best image URL from source (for image matching later)
  - target_word_count: how many words Gemini should aim for
  - token_limit: max output tokens for this blog
"""

import json
import os
import re
from bs4 import BeautifulSoup
from .constants import STOP_WORDS


# ──────────────────────────────────────────────────────────────────
# HTML PROCESSING
# These functions clean the raw HTML from scraped blogs.
# ──────────────────────────────────────────────────────────────────

def strip_html(html_string):
    """
    Removes ALL HTML tags and returns clean plain text.

    WHY: Raw blog content is full HTML (<p>, <div>, <article>, etc.).
    We need plain text for word counting, keyword extraction, and
    creating the source snippet that goes into the prompt.

    HOW: BeautifulSoup parses the HTML tree, get_text() extracts just
    the human-readable text. Then we collapse multiple whitespace
    (newlines, tabs, double spaces) into single spaces.

    Example:
      Input:  '<p>Hello <strong>world</strong></p>'
      Output: 'Hello world'
    """
    if not html_string:
        return ""
    soup = BeautifulSoup(html_string, "lxml")
    text = soup.get_text(separator=" ")
    # Collapse all whitespace (newlines, tabs, multi-spaces) into one space
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def count_words(text):
    """
    Counts words by splitting on whitespace.

    WHY: We need word count to:
    1. Filter out too-short blogs (under 150 words)
    2. Tell Gemini how many words to write (match the original)
    3. Calculate token limits for the API call

    Returns 0 for empty/None input instead of crashing.
    """
    if not text:
        return 0
    return len(text.split())


def strip_boilerplate(text):
    """
    Removes common navigation/header boilerplate from the beginning
    of the stripped HTML text.

    Many blogs start with massive navigation menus like:
    'New Delhi NEW CARS ... 1 min read Jan 07, 2023, 06:26 PM Follow us on'
    This wastes tokens and gives the LLM bad context.

    If the text has 'Follow us on ' within the first 1000 characters,
    we strip everything before it, assuming the real article starts after it.
    """
    if not text:
        return ""

    # Split on the first occurrence of 'Follow us on ' (case insensitive)
    parts = re.split(r'follow us on\s+', text, maxsplit=1, flags=re.IGNORECASE)

    if len(parts) > 1 and len(parts[0]) < 1000:
        # Boilerplate found and it's at the start of the file
        return parts[1].strip()

    return text.strip()


# ──────────────────────────────────────────────────────────────────
# CONTENT ANALYSIS
# These functions extract useful metadata from each blog.
# All run locally — no API calls, no cost.
# ──────────────────────────────────────────────────────────────────

def detect_content_type(title):
    """
    Determines what kind of article this is, based on its title.

    WHY: If the source was a listicle ("10 Tips for..."), we tell Gemini
    that, so it can write a DIFFERENT format (maybe a guide or case study).
    This prevents the generated blog from just being a reshuffled version
    of the same structure.

    DETECTION RULES (checked in order, first match wins):
      1. Starts with a number OR has "X ways/tips/steps" → listicle
      2. "how [someone] used/achieved/transformed" → case_study
      3. "how to", "guide", "complete", "ultimate" → guide
      4. "research", "report", "statistics" → data_report
      5. Starts with "what is" or "what are" → definition
      6. Everything else → article

    No LLM needed — just simple regex pattern matching.
    """
    if not title:
        return "article"

    t = title.lower().strip()

    # Listicle: starts with number OR "X ways/tips/steps" anywhere
    if re.match(r'^\d+\s', t):
        return "listicle"
    if re.search(r'\d+\s+(ways|tips|steps|reasons|things|mistakes|strategies|trends|examples|lessons)', t):
        return "listicle"

    # Case study: "how [company] used/achieved/transformed..."
    if re.match(r'how\s+\w+\s+(used|helped|achieved|transformed|improved|boosted|grew|scaled)', t):
        return "case_study"

    # Guide: how-to articles and comprehensive guides
    if re.search(r'(how to|guide|complete|ultimate|step.by.step|beginner)', t):
        return "guide"

    # Data report: research and statistics-heavy content
    if re.search(r'(research|report|statistic|survey|study|data|\d+%)', t):
        return "data_report"

    # Definition: "what is X" / "what are X" explainer articles
    if re.match(r'what (is|are)\s', t):
        return "definition"

    # Default: generic article
    return "article"


def detect_category(title, keywords=""):
    """
    Auto-detects a category from the blog title and keywords.

    WHY: Many source datasets have empty or inconsistent categories.
    Without guidance, Gemini invents its own categories inconsistently
    (e.g. 'Automotive', 'Automobile', 'Car Reviews', 'Vehicles').

    This function maps title/keyword signals to a small fixed set of
    categories, ensuring consistency across all generated blogs.

    COST: Zero — pure Python string matching, no API call.

    NOTE: This category map is tuned for an automotive niche dataset.
    Update the CATEGORY_RULES if you switch to a different niche.
    """
    # Each rule: (category_name, list_of_trigger_words)
    # Checked in order — first match wins. More specific categories first.
    CATEGORY_RULES = [
        ("Electric Vehicles", [
            "electric", "ev", "hybrid", "battery", "charging",
            "plug-in", "phev", "bev", "tesla", "e-vehicle"
        ]),
        ("Car Safety", [
            "safety", "ncap", "airbag", "crash", "abs", "esc",
            "accident", "collision", "braking", "adas"
        ]),
        ("Car Maintenance", [
            "maintenance", "service", "repair", "oil", "tyre", "tire",
            "engine", "brake", "filter", "warranty", "mileage",
            "fuel", "petrol", "diesel"
        ]),
        ("Traffic & Regulations", [
            "traffic", "rule", "regulation", "fine", "challan",
            "license", "licence", "rto", "permit", "registration",
            "toll", "law", "penalty"
        ]),
        ("Car Reviews", [
            "review", "test drive", "first look", "impression",
            "launch", "launched", "unveiled", "reveal",
            "features", "specs", "specification"
        ]),
        ("Car Technology", [
            "technology", "infotainment", "display", "sensor",
            "autonomous", "self-driving", "connected", "smart",
            "software", "update", "android", "carplay"
        ]),
        # Car Buying Guide last — its triggers (price, vs, best) are
        # generic and would steal matches from more specific categories
        ("Car Buying Guide", [
            "buy", "price", "cost", "budget", "affordable", "loan",
            "emi", "finance", "insurance", "resale", "comparison",
            "vs", "versus", "alternative", "best"
        ]),
    ]

    # Default if nothing matches
    DEFAULT_CATEGORY = "Automotive"

    # Combine title + keywords for matching
    combined = f"{title} {keywords}".lower()

    for category_name, triggers in CATEGORY_RULES:
        for trigger in triggers:
            if trigger in combined:
                return category_name

    return DEFAULT_CATEGORY



def extract_image_urls(html_string, featured_image=""):
    """
    Collects all meaningful image URLs from the blog.
    Returns a list with the best candidate first.

    Priority order:
    1. The featuredImage field (usually the blog's hero/banner image)
    2. Images found inside the HTML content

    Filters out tracking pixels and tiny icons (width or height < 50px)
    because those are analytics trackers, not real blog images.

    WHY: Later, add_images.py will use the first URL to find a
    visually similar replacement image. We need the best quality
    source image for that to work well.
    """
    urls = []

    # Featured image gets top priority
    if featured_image and featured_image.strip():
        urls.append(featured_image.strip())

    if html_string:
        soup = BeautifulSoup(html_string, "lxml")
        for img in soup.find_all('img'):
            src = img.get('src', '').strip()
            if not src:
                continue

            # Skip tracking pixels and tiny icons
            width = img.get('width', '')
            height = img.get('height', '')
            try:
                if width and int(width) < 50:
                    continue
                if height and int(height) < 50:
                    continue
            except ValueError:
                pass  # Non-numeric dimensions — keep the image

            if src not in urls:
                urls.append(src)

    return urls


def extract_heading_snippet(html_string, max_words):
    if not html_string:
        return ""
    try:
        soup = BeautifulSoup(html_string, "lxml")
        snippet_parts = []
        current_words = 0
        
        headings = soup.find_all(['h2', 'h3'])
        if not headings:
            return ""
            
        for heading in headings:
            heading_text = heading.get_text(strip=True)
            if not heading_text:
                continue
                
            p_tag = heading.find_next('p')
            if p_tag:
                p_text = p_tag.get_text(separator=" ").strip()
                if not p_text:
                    part = heading_text
                elif '.' in p_text:
                    first_sentence = p_text.split('.')[0].strip() + "."
                    part = f"{heading_text}: {first_sentence}"
                else:
                    first_sentence = " ".join(p_text.split()[:30])
                    part = f"{heading_text}: {first_sentence}"
            else:
                part = heading_text
                
            snippet_parts.append(part)
            current_words += len(part.split())
            
            if current_words >= max_words:
                break
                
        return " ".join(snippet_parts)
    except Exception:
        return ""


def extract_keywords(text, top_n=8):
    """
    Finds the top N most frequent meaningful words in the text.
    Returns as comma-separated string: "sales, customer, pipeline, data"

    HOW IT WORKS:
    1. Convert to lowercase, remove punctuation
    2. Split into individual words
    3. Filter out stop words (the, and, is, etc.) and very short words
    4. Count frequency of each remaining word
    5. Return top N by frequency

    WHY: These keywords go into the prompt as "Key themes to cover."
    It gives Gemini a quick summary of what the blog is about
    without having to figure it out from the 400-word snippet alone.

    COST: Zero — this is pure Python string processing, no API call.
    """
    if not text:
        return ""

    # Uses shared STOP_WORDS from src.constants (single source of truth)

    # Clean text: lowercase, letters only, split into words
    words = re.sub(r'[^a-z\s]', '', text.lower()).split()

    # Count frequency of meaningful words (skip stop words and tiny words)
    freq = {}
    for word in words:
        if word not in STOP_WORDS and len(word) > 2:
            freq[word] = freq.get(word, 0) + 1

    # Sort by frequency (most common first), take top N
    sorted_words = sorted(freq.items(), key=lambda x: x[1], reverse=True)
    return ", ".join(word for word, count in sorted_words[:top_n])


# ──────────────────────────────────────────────────────────────────
# TOKEN AND WORD COUNT TARGETS
# Calculates how many words Gemini should write for each blog.
# ──────────────────────────────────────────────────────────────────

def calculate_generation_targets(word_count, max_word_count_cap, max_output_tokens):
    """
    Determines the target word count and token limit for a blog.

    LOGIC:
    - target_word_count = max_word_count_cap (always)
      All generated blogs should aim for the same consistent length,
      regardless of how long or short the source blog was.

    - token_limit = (target_words * 1.5) + 200
      Why 1.5x? Tokens ≈ words × 1.3 for English, but we add buffer
      for JSON field names, formatting, and punctuation.
      The +200 covers the JSON structure overhead (field names, braces).

    Returns dict with both values, used when building each queue entry.
    """
    target_words = max_word_count_cap

    # Calculate token budget: 1.5 tokens per word + JSON overhead
    token_limit = int(target_words * 1.5) + 200

    # Never exceed the model's max output token setting
    token_limit = min(token_limit, max_output_tokens)

    return {
        "target_word_count": target_words,
        "token_limit": token_limit
    }


# ──────────────────────────────────────────────────────────────────
# FILTERING FUNCTIONS
# These decide which blogs are worth processing and which aren't.
# ──────────────────────────────────────────────────────────────────

def is_too_short(word_count, min_word_count):
    """
    Returns True if the blog doesn't have enough content to work with.

    WHY: A 50-word blog is basically just a title and a sentence.
    Gemini can't generate a meaningful original article from that.
    The default threshold is 150 words (configurable in config.json).
    """
    return word_count < min_word_count


def has_minimum_metadata(blog):
    """
    Returns True if the blog has enough metadata to generate content from.

    For "metadata-only" generation mode, we need at least a title.
    Having an excerpt or metaDescription provides additional context.

    Returns:
        (bool, int): (has_minimum, combined_word_count)
    """
    title = blog.get("title", "").strip()
    excerpt = blog.get("excerpt", "").strip()
    meta_desc = blog.get("metaDescription", "").strip()

    # Must have at least a title
    if not title:
        return False, 0

    # Calculate combined word count from all metadata fields
    combined_text = f"{title} {excerpt} {meta_desc}"
    combined_words = count_words(combined_text)

    # Minimum 10 words of combined metadata to have something to work with
    return combined_words >= 10, combined_words


def is_missing_context(blog):
    """
    Returns True if BOTH category AND excerpt are empty.

    WHY: If we have neither a category nor an excerpt, there's
    almost no context for Gemini beyond the raw content snippet.
    This is a safety filter.

    NOTE: In your salesforceblog.json dataset, ALL 644 blogs have
    empty category but ALL have non-empty excerpt. So this filter
    will catch 0 blogs for your data — but it's here for safety
    if you ever use a different source dataset.
    """
    has_category = bool(blog.get("category", "").strip())
    has_excerpt = bool(blog.get("excerpt", "").strip())
    return not has_category and not has_excerpt


def are_similar(title_a, title_b, threshold):
    """
    Checks if two blog titles are similar enough to be near-duplicates.

    HOW: Extracts meaningful keywords from each title, then calculates
    what fraction of the smaller set appears in both. This is a
    Jaccard-like similarity measure.

    EXAMPLE:
      "10 Sales Tips for 2024" → keywords: {sales, tips, 2024}
      "Top 10 Sales Tips"      → keywords: {top, sales, tips}
      Overlap: {sales, tips} = 2 out of 3 = 0.67 → DUPLICATE (> 0.6)

    The threshold (default 0.6) is configurable in config.json.
    Lower = more aggressive filtering, higher = more permissive.
    """
    if not title_a or not title_b:
        return False

    # Uses shared STOP_WORDS from src.constants (single source of truth)
    def keywords(title):
        """Extract meaningful words (3+ chars) from a title."""
        words = re.sub(r'[^a-z0-9\s]', '', title.lower()).split()
        return set(w for w in words if w not in STOP_WORDS and len(w) > 2)

    set_a = keywords(title_a)
    set_b = keywords(title_b)

    if not set_a or not set_b:
        return False

    overlap = len(set_a & set_b)
    smaller = min(len(set_a), len(set_b))

    return (overlap / smaller) >= threshold if smaller > 0 else False


def deduplicate_with_tracking(blogs, threshold):
    """
    Removes near-duplicate blogs and returns both lists.

    HOW: For each blog, compare its title against all previously-kept
    titles. If any match above the threshold, it's a duplicate.

    Returns:
      (kept_blogs, duplicate_blogs)

    WHY RETURN BOTH: The kept list becomes the work queue. The
    duplicate list gets saved to a separate file (configurable path)
    so you can review what was filtered out.

    PERFORMANCE: O(n²) comparison, but fine for <1000 blogs.
    For your 644 blogs, this takes under 1 second.
    """
    kept = []
    duplicates = []
    kept_titles_normalized = set()

    for blog in blogs:
        title = blog.get("title", "")
        title_normalized = title.lower().strip()
        is_dupe = False

        # Fast path: exact string match (O(1) lookup, skips expensive similarity call)
        if title_normalized in kept_titles_normalized:
            is_dupe = True
        else:
            # Slow path: similarity check (only runs if exact match missed)
            for kept_blog in kept:
                if are_similar(title, kept_blog.get("title", ""), threshold):
                    is_dupe = True
                    break

        if is_dupe:
            duplicates.append(blog)
        else:
            kept.append(blog)
            kept_titles_normalized.add(title_normalized)

    return kept, duplicates


# ──────────────────────────────────────────────────────────────────
# FILE HELPERS
# ──────────────────────────────────────────────────────────────────

def _ensure_dir(file_path):
    """
    Creates the parent directory for a file path if it doesn't exist.

    Uses os.path.abspath() first — this is critical on Windows where
    relative paths like 'data/queue.json' can break os.makedirs()
    if the current working directory isn't what you expect.
    """
    abs_path = os.path.abspath(file_path)
    dir_name = os.path.dirname(abs_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)


# ──────────────────────────────────────────────────────────────────
# MAIN PIPELINE
# This is the function that preprocess.py calls.
# ──────────────────────────────────────────────────────────────────

def build_queue(input_file, queue_file, min_word_count, dedup_threshold, config_params):
    """
    The main preprocessing pipeline. Reads raw blog JSON, applies all
    filters, and writes the clean generation queue.

    PIPELINE (in order):
      1. Load raw blogs from the input JSON file
      2. Strip HTML, count words for each blog
      3. ROUTE: blogs with enough content → "rewrite" mode
               blogs with minimal content but good metadata → "generate" mode
               blogs with neither → discarded
      4. FILTER: remove blogs missing both category and excerpt (for rewrite mode)
      5. FILTER: remove near-duplicate titles → save to discarded_duplicates_file
      6. BUILD: create enriched queue entries with all extracted metadata
      7. WRITE: append new entries to the queue file

    WHY APPEND (not overwrite):
      You might have multiple source JSON files. Running preprocess.py
      on each one adds to the same queue. Use --rebuild flag to start fresh.

    Args:
        input_file:       path to the raw blog JSON file
        queue_file:       path to write the generation queue
        min_word_count:   threshold for "too short" filter
        dedup_threshold:  similarity threshold for duplicate detection (0-1)
        config_params:    dict with max_word_count_cap, max_output_tokens,
                          and paths for discarded files

    Returns:
        dict with counts: total, after_length, after_context, after_dedup, metadata_only
    """
    max_word_count_cap = config_params.get("max_word_count_cap", 2000)
    max_output_tokens = config_params.get("max_output_tokens", 3000)
    metadata_only_word_count = config_params.get("metadata_only_word_count", 600)
    source_snippet_length = config_params.get("source_snippet_length", 500)
    discarded_short_file = config_params.get("discarded_short_file", "data/too_short.json")
    discarded_duplicates_file = config_params.get("discarded_duplicates_file", "data/duplicates.json")

    # ── Step 1: Load raw blogs (supports both JSON array and NDJSON formats) ──
    with open(input_file, 'r', encoding='utf-8') as f:
        try:
            raw_blogs = json.load(f)
        except json.JSONDecodeError:
            # Fall back to NDJSON: one JSON object per line
            f.seek(0)
            raw_blogs = []
            for line in f:
                line = line.strip()
                if line:
                    raw_blogs.append(json.loads(line))

    total = len(raw_blogs)

    # ── Step 2 & 3: Strip HTML, count words, route to appropriate mode ──
    discarded_blogs = []      # Truly unusable (no content AND no metadata)
    length_passed = []        # Has enough content for "rewrite" mode
    metadata_only_blogs = []  # Short content but has metadata for "generate" mode

    for blog in raw_blogs:
        plain_text = strip_html(blog.get("content", ""))
        clean_text = strip_boilerplate(plain_text)
        wc = count_words(clean_text)

        if is_too_short(wc, min_word_count):
            # Content is too short — check if we can use metadata-only mode
            has_meta, meta_wc = has_minimum_metadata(blog)
            if has_meta:
                # Route to metadata-only generation
                blog["_plain_text"] = plain_text
                blog["_word_count"] = wc
                blog["_metadata_word_count"] = meta_wc
                blog["_generation_mode"] = "generate"
                metadata_only_blogs.append(blog)
            else:
                # No usable content or metadata — discard
                discarded_blogs.append(blog)
        else:
            # Enough content for rewrite mode
            blog["_plain_text"] = plain_text
            blog["_word_count"] = wc
            blog["_generation_mode"] = "rewrite"
            length_passed.append(blog)

    after_length = len(length_passed)
    metadata_only_count = len(metadata_only_blogs)

    # Save discarded blogs (no content AND no metadata)
    _ensure_dir(discarded_short_file)
    with open(discarded_short_file, 'w', encoding='utf-8') as f:
        json.dump(discarded_blogs, f, indent=2, ensure_ascii=False)

    # ── Step 4: Filter missing context (only for rewrite mode) ──
    # Metadata-only blogs don't need this check — they're already validated
    context_passed = [b for b in length_passed if not is_missing_context(b)]
    after_context = len(context_passed)

    # Combine rewrite and metadata-only blogs for deduplication
    all_blogs = context_passed + metadata_only_blogs

    # ── Step 5: Remove near-duplicates ──
    kept_blogs, duplicate_blogs = deduplicate_with_tracking(all_blogs, dedup_threshold)
    after_dedup = len(kept_blogs)

    # Count how many metadata-only blogs survived deduplication
    final_metadata_only = sum(1 for b in kept_blogs if b.get("_generation_mode") == "generate")

    # Save discarded duplicates to their own file
    _ensure_dir(discarded_duplicates_file)
    # Clean temporary fields before saving
    for blog in duplicate_blogs:
        blog.pop("_plain_text", None)
        blog.pop("_word_count", None)
        blog.pop("_generation_mode", None)
        blog.pop("_metadata_word_count", None)
    with open(discarded_duplicates_file, 'w', encoding='utf-8') as f:
        json.dump(duplicate_blogs, f, indent=2, ensure_ascii=False)

    # ── Step 6: Build enriched queue entries ──
    # Load existing queue (supports appending from multiple source files)
    existing_queue = []
    if os.path.exists(queue_file):
        with open(queue_file, 'r', encoding='utf-8') as f:
            existing_queue = json.load(f)

    next_index = len(existing_queue)

    queue_entries = []
    for i, blog in enumerate(kept_blogs):
        # Pop temporary fields
        plain_text = blog.pop("_plain_text")
        word_count = blog.pop("_word_count")
        generation_mode = blog.pop("_generation_mode")
        blog.pop("_metadata_word_count", None)

        # Restore clean_text and wc for loop iterations
        clean_text = strip_boilerplate(plain_text)
        wc = word_count

        # Determine target word count based on generation mode
        if generation_mode == "generate":
            # Metadata-only: use fixed target word count
            target_words = metadata_only_word_count
            token_limit = int(target_words * 1.5) + 200
            token_limit = min(token_limit, max_output_tokens)
            source_snippet = ""  # No usable source content
        else:
            # Rewrite mode: base on original content length
            targets = calculate_generation_targets(
                word_count, max_word_count_cap, max_output_tokens
            )
            target_words = targets["target_word_count"]
            token_limit = targets["token_limit"]
            
            # For large documents, try heading-based extraction first
            source_snippet = ""
            if word_count > 2000:
                source_snippet = extract_heading_snippet(
                    blog.get("content", ""), max_words=source_snippet_length
                )
            
            # Fall back to word-based if heading extraction returned too little
            if not source_snippet or len(source_snippet.split()) < 50:
                source_snippet = " ".join(clean_text.split()[:source_snippet_length])

        # Get the best image URL for later image matching
        image_urls = extract_image_urls(
            blog.get("content", ""),
            blog.get("featuredImage", "")
        )
        source_image_url = image_urls[0] if image_urls else ""

        # Extract keywords from title + excerpt for metadata-only mode
        if generation_mode == "generate":
            combined_text = f"{blog.get('title', '')} {blog.get('excerpt', '')} {blog.get('metaDescription', '')}"
            keywords = extract_keywords(combined_text)
        else:
            # Cap text used for keyword extraction - full 50,000 words not needed for top 8 keywords
            processing_text = " ".join(clean_text.split()[:5000]) if wc > 5000 else clean_text
            keywords = extract_keywords(processing_text)  # capped at 5000 words

        # Determine category: use source category if available,
        # otherwise auto-detect from title + keywords
        source_category = blog.get("category", "").strip()
        if source_category and source_category.lower() not in ("uncategorized", ""):
            category = source_category
        else:
            category = detect_category(blog.get("title", ""), keywords)

        # Build the queue entry with all extracted metadata
        entry = {
            "original_index": next_index + i,
            "generation_mode": generation_mode,
            "title": blog.get("title", ""),
            "slug": blog.get("slug", ""),
            "excerpt": blog.get("excerpt", ""),
            "meta_title": blog.get("metaTitle", ""),
            "meta_description": blog.get("metaDescription", ""),
            "category": category,
            "word_count": word_count,
            "content_type": detect_content_type(blog.get("title", "")),
            "keywords": keywords,
            "source_snippet": source_snippet,
            "source_image_url": source_image_url,
            "target_word_count": target_words,
            "token_limit": token_limit
        }
        queue_entries.append(entry)

    # ── Step 7: Write queue file ──
    combined_queue = existing_queue + queue_entries
    _ensure_dir(queue_file)
    with open(queue_file, 'w', encoding='utf-8') as f:
        json.dump(combined_queue, f, indent=2, ensure_ascii=False)

    return {
        "total": total,
        "after_length": after_length,
        "metadata_only": final_metadata_only,
        "after_context": after_context,
        "after_dedup": after_dedup
    }
