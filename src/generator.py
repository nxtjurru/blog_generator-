"""
src/generator.py — Builds prompts, calls the AI, parses responses.

THIS IS THE CORE MODULE. It connects everything:
  preprocessor (queue data) → prompt template → AI provider → parsed output

KEY FUNCTIONS:
  - build_prompt():      fills {placeholders} in the prompt template
  - parse_response():    extracts valid JSON from the AI's response
  - generate_blog():     orchestrates one complete blog generation

RETRY LOGIC:
  Each blog gets up to 3 attempts (1 original + 2 retries):
  - Parse error → wait 3s, retry (AI sometimes returns malformed JSON)
  - Rate limit  → wait 60s, retry (API throttling)
  - Other error → wait 3s, retry
  After 3 failures, the blog is skipped and logged.

IMPORTANT: This module never imports gemini.py or ollama.py directly.
It only talks to the provider through the BaseProvider interface.
This is what makes provider switching work with zero code changes.
"""

import json
import re
import time
from .providers.base import RateLimitError, MaxRequestsReached
from .logger import log_error, log_skip


# Maximum retry attempts per blog (including the first try)
MAX_RETRIES = 3

# Wait times between retries
RETRY_WAIT_SECONDS = 3       # After a general error
RATE_LIMIT_WAIT_SECONDS = 60  # After a rate limit (429) error

# Banned meta description starting phrases — trigger a retry if AI uses these
BANNED_META_STARTS = (
    "explore", "discover", "learn", "understand", "analyze", "dive",
    "find", "get", "check", "uncover", "delve", "in this",
)

# Banned title starting phrases — trigger a retry if AI uses these
BANNED_TITLE_STARTS = (
    "navigating", "exploring", "unveiling", "delving", "beyond the",
    "the dawn of", "the shifting", "a deep dive", "the future of",
    "understanding the",
)


def _truncate_content(blog_dict, target_word_count):
    """
    Truncates blog content if it exceeds the target by >20%.
    Handles both Markdown and HTML content by stripping tags for word counting.
    Modifies blog_dict in place.
    """
    content = blog_dict.get("content", "")
    # Strip HTML tags for accurate word counting
    plain_text = re.sub(r'<[^>]+>', ' ', content)
    word_count = len(plain_text.split())
    max_allowed = int(target_word_count * 1.2)
    if word_count > max_allowed:
        # Walk through original content, counting only non-tag words
        words_found = 0
        i = 0
        cut_pos = len(content)
        while i < len(content):
            if content[i] == '<':
                # Skip entire HTML tag
                end = content.find('>', i)
                i = end + 1 if end != -1 else i + 1
            elif content[i] in (' ', '\n', '\t'):
                i += 1
            else:
                # Start of a word — advance past it
                while i < len(content) and content[i] not in (' ', '\n', '\t') and content[i] != '<':
                    i += 1
                words_found += 1
                if words_found >= max_allowed:
                    cut_pos = i
                    break
        blog_dict["content"] = content[:cut_pos]


def build_prompt(template, custom_instructions, blog_data):
    """
    Fills {placeholders} in the prompt template with actual blog data.

    PLACEHOLDERS SUPPORTED:
      {title}              → source blog title
      {excerpt}            → source blog excerpt/summary
      {content_type}       → detected type (listicle, guide, article, etc.)
      {key_themes}         → extracted keywords (or keywords if themes empty)
      {source_snippet}     → first 150 words of plain text content
      {word_count}         → target word count for the generated blog
      {category}           → auto-detected or source category
      {primary_keyword}    → first (most frequent) keyword for SEO optimization
      {custom_instructions}→ any extra rules from prompts.json
    """
    # Use key_themes if available, fall back to keywords
    themes = blog_data.get("key_themes", "") or blog_data.get("keywords", "")

    # Primary keyword = first keyword (highest frequency) for SEO optimization
    if themes:
        primary_keyword = themes.split(",")[0].strip()
    else:
        title_words = blog_data.get("title", "").split()
        primary_keyword = title_words[0] if title_words else "guide"

    prompt = template.replace("{title}", blog_data.get("title", ""))
    prompt = prompt.replace("{excerpt}", blog_data.get("excerpt", ""))
    prompt = prompt.replace("{content_type}", blog_data.get("content_type", "article"))
    prompt = prompt.replace("{key_themes}", themes)
    prompt = prompt.replace("{source_snippet}", blog_data.get("source_snippet", ""))
    prompt = prompt.replace("{word_count}", str(blog_data.get("target_word_count", 800)))
    prompt = prompt.replace("{category}", blog_data.get("category", ""))
    prompt = prompt.replace("{primary_keyword}", primary_keyword)
    prompt = prompt.replace("{custom_instructions}", custom_instructions or "")

    return prompt


def _try_repair_json(json_str):
    """
    Attempts to repair truncated JSON from token-limited responses.

    When the model hits the token limit, the JSON gets cut off mid-field.
    This tries to close open strings and braces to salvage the response.
    """
    # Count unmatched braces and brackets
    open_braces = json_str.count('{') - json_str.count('}')
    open_brackets = json_str.count('[') - json_str.count(']')

    # If JSON appears complete, return as-is
    if open_braces == 0 and open_brackets == 0:
        return json_str

    repaired = json_str.rstrip()

    # If we're inside an unclosed string, close it
    # Count unescaped quotes
    in_string = False
    for i, ch in enumerate(repaired):
        if ch == '"' and (i == 0 or repaired[i-1] != '\\'):
            in_string = not in_string

    if in_string:
        # Strip trailing partial word, close the string
        repaired = repaired.rstrip()
        if not repaired.endswith('"'):
            repaired += '"'

    # Close any open brackets and braces
    repaired += ']' * max(0, open_brackets)
    repaired += '}' * max(0, open_braces)

    return repaired


def parse_response(response_text):
    """
    Extracts a valid JSON object from the AI's response text.

    Handles:
    - Markdown code fences wrapping
    - Truncated JSON from token limits (attempts repair)
    - Missing fields validation
    - SEO field length enforcement
    """
    text = response_text.strip()

    # Step 1: Strip markdown code fences if present
    text = re.sub(r'^```(?:json)?\s*\n?', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n?```\s*$', '', text, flags=re.MULTILINE)
    text = text.strip()

    # Step 2: Find the JSON object boundaries
    start = text.find('{')
    end = text.rfind('}')

    if start == -1:
        raise ValueError(f"No JSON object found in response: {text[:200]}")

    # If no closing brace found, the response was truncated
    if end == -1 or end <= start:
        json_str = text[start:]
    else:
        json_str = text[start:end + 1]

    # Step 3: Parse JSON (with repair attempt on failure)
    try:
        data = json.loads(json_str)
    except json.JSONDecodeError:
        # Try to repair truncated JSON
        repaired = _try_repair_json(json_str)
        try:
            data = json.loads(repaired)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON (even after repair): {e}. Raw: {json_str[:300]}")

    # Step 4: Validate required fields
    required_fields = ["title", "slug", "excerpt", "metaTitle", "metaDescription", "content"]
    missing = [f for f in required_fields if f not in data]
    if missing:
        raise ValueError(f"Missing required fields: {missing}")

    # Step 5: Enforce SEO length limits
    if len(data.get("metaTitle", "")) > 60:
        data["metaTitle"] = data["metaTitle"][:57] + "..."
    if len(data.get("metaDescription", "")) > 160:
        data["metaDescription"] = data["metaDescription"][:157] + "..."

    # Ensure category field exists
    if "category" not in data:
        data["category"] = ""

    # Step 6: Fix banned meta description starts (strip the phrase, no retry needed)
    meta_desc = data.get("metaDescription", "").strip()
    for banned in BANNED_META_STARTS:
        if meta_desc.lower().startswith(banned):
            # Strip the banned phrase and capitalize what remains
            stripped = meta_desc[len(banned):].lstrip(" ,;:-")
            if stripped:
                data["metaDescription"] = stripped[0].upper() + stripped[1:]
            break

    # Step 6b: Reject banned title starts (retry — titles rarely trigger this)
    title_lower = data.get("title", "").strip().lower()
    for banned in BANNED_TITLE_STARTS:
        if title_lower.startswith(banned):
            raise ValueError(f"title starts with banned phrase '{banned}'")

    return data


def _detect_hallucinations(content):
    """
    Scans generated blog content for patterns commonly associated with
    AI hallucinations. Returns a list of warning strings.

    These are NOT errors — the blog still gets saved. But the warnings
    are attached as a 'hallucination_warnings' field so the user can
    review flagged blogs manually.

    Detected patterns:
      - Invented percentages (e.g. "increases by 40%", "67% of businesses")
      - Suspicious specific years (e.g. "introduced in 2019", "since 2017")
      - Fake form/section numbers (e.g. "Form 29", "Section 144")
      - Vague authority claims (e.g. "studies show", "research suggests")
      - Invented rankings (e.g. "ranked #1", "number one")
    """
    if not content:
        return []

    warnings = []

    # 1. Invented percentages: "40%", "increases by 67%", "2.5x faster"
    pct_matches = re.findall(r'\b\d+(?:\.\d+)?\s*%', content)
    if pct_matches:
        warnings.append(f"Possible invented percentages: {', '.join(pct_matches[:3])}")

    multiplier_matches = re.findall(r'\b\d+(?:\.\d+)?x\s+(?:faster|slower|more|better|higher|lower|greater)', content, re.IGNORECASE)
    if multiplier_matches:
        warnings.append(f"Possible invented multipliers: {', '.join(multiplier_matches[:3])}")

    # 2. Suspicious specific years (2010-2026 range, in context like "in 2019", "since 2021")
    year_matches = re.findall(r'(?:in|since|from|launched in|introduced in|started in|established in|founded in)\s+(20[1-2]\d)', content, re.IGNORECASE)
    if year_matches:
        warnings.append(f"Possibly invented years: {', '.join(year_matches[:3])}")

    # 3. Fake form/section/article numbers
    form_matches = re.findall(r'(?:Form|Section|Article|Clause|Rule|Regulation)\s+\d+[A-Za-z]?', content, re.IGNORECASE)
    if form_matches:
        warnings.append(f"Possibly invented legal references: {', '.join(form_matches[:3])}")

    # 4. Vague authority claims (AI red flags)
    vague_patterns = [
        r'(?:studies|research|surveys?)\s+(?:show|suggest|indicate|reveal|confirm|demonstrate|prove)',
        r'according to (?:experts?|analysts?|industry leaders?|specialists?)',
        r'(?:experts?|analysts?)\s+(?:say|believe|recommend|suggest|agree|predict)',
        r'(?:a|one)\s+(?:recent|new|landmark|major)\s+(?:study|survey|report|analysis)',
    ]
    for pattern in vague_patterns:
        matches = re.findall(pattern, content, re.IGNORECASE)
        if matches:
            warnings.append(f"Vague authority claim: '{matches[0]}'")
            break  # One warning is enough for this category

    # 5. Invented rankings
    rank_matches = re.findall(r'(?:ranked?|rated)\s+#?\d|number\s+(?:one|1)\s+(?:in|for|among)', content, re.IGNORECASE)
    if rank_matches:
        warnings.append(f"Possibly invented ranking: '{rank_matches[0]}'")

    return warnings


def generate_blog(provider, prompt_template, custom_instructions, blog_data):
    """
    Generates one complete blog post. This is the main function that
    generate.py calls for each blog in the queue.

    FLOW:
      1. Build the prompt from template + blog data
      2. Call the AI provider
      3. Parse and validate the response
      4. Add original_index to the result (critical for image matching later)
      5. Return the complete blog dict

    RETRY LOGIC:
      - Up to MAX_RETRIES attempts (default: 3)
      - Rate limit error → wait 60 seconds, retry
      - Other error → wait 3 seconds, retry
      - All retries failed → return None (blog gets skipped)

    Args:
        provider:             AI provider instance (GeminiProvider, etc.)
        prompt_template:      prompt string with {placeholders}
        custom_instructions:  extra rules string (can be empty)
        blog_data:            one queue entry dict from queue.json

    Returns:
        dict: the generated blog data (with original_index), or None if all retries failed
    """
    title = blog_data.get("title", "Unknown")

    # Build the complete prompt
    prompt = build_prompt(prompt_template, custom_instructions, blog_data)

    # Attempt generation with retries
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # Call the AI
            response_text = provider.generate(prompt)

            # Parse and validate the response
            blog_dict = parse_response(response_text)

            # Safety net: truncate content if it exceeds target by >20%
            target_wc = blog_data.get("target_word_count", 800)
            _truncate_content(blog_dict, target_wc)

            # CRITICAL: Attach original_index from the queue entry.
            blog_dict["original_index"] = blog_data.get("original_index", -1)

            # Ensure featuredImage exists (filled later by add_images.py)
            blog_dict["featuredImage"] = ""

            return blog_dict

        except MaxRequestsReached:
            # Hit the per-run request limit — stop immediately, don't retry
            raise

        except RateLimitError as e:
            # Rate limited — wait longer before retry
            log_error(title, str(e), attempt, MAX_RETRIES)
            if attempt < MAX_RETRIES:
                time.sleep(RATE_LIMIT_WAIT_SECONDS)

        except Exception as e:
            # Parse error, network error, or anything else
            log_error(title, str(e), attempt, MAX_RETRIES)
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_WAIT_SECONDS)

    # All retries exhausted — skip this blog
    log_skip(title, f"Failed after {MAX_RETRIES} attempts")
    return None
