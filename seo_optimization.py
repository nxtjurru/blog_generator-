"""
seo_optimization.py — Post-processing SEO optimizer for output.json

Fixes SEO issues in already-generated blog content WITHOUT calling any API.
All transformations are local Python — zero cost, instant execution.

WHAT IT FIXES:
  1. Broken HTML structure (753/900 blogs have flat text instead of proper HTML)
  2. AI phrase contamination (removes/replaces overused LLM phrases)
  3. Image alt text (replaces generic "Related illustration" with descriptive text)
  4. Cross-linking (adds Related Articles section based on keyword overlap)
  5. Long paragraph splitting (breaks <p> blocks over 800 chars at sentence boundaries)

WHAT IT CANNOT FIX (needs API regeneration):
  - Meta description banned starts ("Explore the...", "Discover the...")
  - Banned title starts ("Navigating the...", "Unveiling the...")
  - These require rewriting the sentence, not just find-and-replace

USAGE:
  python seo_optimization.py                          # processes default output path from config.json
  python seo_optimization.py --input data/output.json # custom input path
  python seo_optimization.py --dry-run                # show stats without modifying file

OUTPUT:
  - Overwrites output.json with optimized content (atomic write via tmp file)
  - Creates seo_optimization_report.txt with before/after stats
"""

import json
import os
import re
import sys
import argparse
import markdown as md
from collections import Counter


# ──────────────────────────────────────────────────────────────────
# CONFIGURATION
# ──────────────────────────────────────────────────────────────────

# Ordered list — LONGER phrases first to prevent partial matches.
# Each tuple: (phrase, replacement). Empty replacement = delete.
AI_PHRASES_TO_REMOVE = [
    # Multi-word phrases first (longest first to avoid partial replacement)
    ("the rapidly evolving landscape", "the fast-changing market"),
    ("the evolving landscape", "the current market"),
    ("the competitive landscape", "the competitive market"),
    ("the automotive landscape", "the automotive market"),
    ("the dynamic landscape", "the current market"),
    ("the current landscape", "the current market"),
    ("evolving ev landscape", "changing EV market"),
    ("evolving automotive landscape", "changing automotive market"),
    ("evolving electric landscape", "changing electric vehicle market"),
    ("electric scooter landscape", "electric scooter market"),
    ("electric vehicle landscape", "electric vehicle market"),
    ("electric suv landscape", "electric SUV market"),
    ("compact suv landscape", "compact SUV market"),
    ("luxury suv landscape", "luxury SUV market"),
    ("urban mobility landscape", "urban mobility market"),
    ("this landscape", "this market"),
    ("the landscape", "the market"),
    ("a landscape", "a market"),
    ("mobility landscape", "mobility market"),
    ("competitive landscape", "competitive market"),
    ("automotive exchange landscape", "automotive exchange market"),
    ("scooter launch landscape", "scooter launch market"),
    ("ev landscape", "EV market"),
    ("suv landscape", "SUV market"),
    ("regulatory landscape", "regulatory environment"),
    ("technology landscape", "technology sector"),
    ("digital landscape", "digital space"),
    ("pricing landscape", "pricing environment"),
    ("industry landscape", "industry"),
    ("market landscape", "market"),
    ("automotive landscape", "automotive market"),
    ("car landscape", "car market"),
    ("bike landscape", "bike market"),
    ("auto landscape", "auto market"),
    ("automobile landscape", "automobile market"),
    ("motorcycle landscape", "motorcycle market"),
    ("two-wheeler landscape", "two-wheeler market"),
    ("vehicle landscape", "vehicle market"),
    ("transport landscape", "transport market"),
    ("commercial landscape", "commercial market"),
    ("insurance landscape", "insurance market"),
    ("financing landscape", "financing market"),
    ("lending landscape", "lending market"),
    ("Indian landscape", "Indian market"),
    ("global landscape", "global market"),
    ("domestic landscape", "domestic market"),
    ("changing landscape", "changing market"),
    ("shifting landscape", "shifting market"),
    ("growing landscape", "growing market"),
    ("broader landscape", "broader market"),
    ("entire landscape", "entire market"),
    ("complex landscape", "complex market"),
    ("new landscape", "new market"),
    ("landscape of", "market of"),
    ("landscape sometimes", "market sometimes"),
    ("landscape is", "market is"),
    ("landscape continues", "market continues"),
    ("landscape has", "market has"),
    ("landscape today", "market today"),
    ("landscape remains", "market remains"),
    ("landscape where", "market where"),
    ("landscape with", "market with"),
    ("landscape for", "market for"),
    ("landscape that", "market that"),
    ("landscape in", "market in"),
    ("comprehensive ecosystem", "complete system"),
    ("seamless integration", "smooth connection"),
    ("it's important to note", ""),
    ("it's worth noting", ""),
    ("at the end of the day", "ultimately"),
    ("the evolving perception", "the changing perception"),
    ("the evolving", "the changing"),
    ("ever-evolving", "changing"),
    ("a testament to", "a result of"),
    ("the pinnacle of", "the highest level of"),
    ("a glimpse into", "a look at"),
    ("the broader vision", "the bigger picture"),
    ("the road ahead", "what comes next"),
    ("the dawn of", "the start of"),
    ("paving the way", "setting the stage"),
    ("looking ahead", "going forward"),
    ("without a doubt", ""),
    ("in the realm of", "in"),
    ("in today's", "in the current"),
    ("shifting sands", "changing conditions"),
    ("at the forefront", "leading"),
    ("next-generation", "newer"),
    ("seismic shift", "major change"),
    ("game-changer", "significant development"),
    ("cutting-edge", "advanced"),
    ("serves as a", "is a"),
    ("poised to", "expected to"),
    ("slated to", "expected to"),
    ("navigate the", "handle the"),
    ("delve into", "examine"),
    ("dive into", "examine"),
    ("delve", "look"),
    ("robust", "strong"),
    ("seamlessly", "smoothly"),
    ("groundbreaking", "notable"),
    ("transformative", "significant"),
    ("the sheer", "the"),
    ("holistic", "complete"),
    ("synergy", "collaboration"),
    ("paradigm", "model"),
    ("leverage", "use"),
    ("harness", "use"),
    ("empower", "enable"),
    ("unlock", "access"),
    ("supercharge", "boost"),
]

# Minimum word overlap score for cross-linking
CROSS_LINK_MIN_SCORE = 0.10
CROSS_LINK_MAX_PER_BLOG = 3

# Slug noise words (for alt text and cross-linking)
SLUG_NOISE_WORDS = {
    'the', 'a', 'an', 'and', 'or', 'in', 'on', 'at', 'to', 'for',
    'of', 'with', 'by', 'from', 'is', 'it', 'as', 'its', 'all', 'your',
    'comparison', 'vs', 'guide', 'review', 'launch', 'launched',
    'buying', 'should', 'you', 'buy', 'everything', 'need', 'know',
    'best', 'top', 'how', 'what', 'why', 'complete', 'detailed',
    'explained', 'choose', 'india', 'new', 'old',
}


# ──────────────────────────────────────────────────────────────────
# FIX 1: BROKEN HTML STRUCTURE
# ──────────────────────────────────────────────────────────────────

def fix_html_structure(content):
    """
    Converts broken flat content into proper HTML.
    
    The broken pattern: <h2>Title</h2> followed by flat text with
    ## and ### markers but no <p>, <ul>, or other HTML tags.
    The entire body is one continuous string with zero newlines.
    
    Working blogs already have <h2>, </h2>, <p>, </p> throughout
    and are left untouched.
    """
    # Skip if already properly formatted HTML
    # Check for <p> tags (most common) or multiple HTML block tags
    if '<p>' in content and '</p>' in content:
        p_count = content.count('<p>')
        if p_count >= 3:
            return content
    # Also skip if content has multiple <h2> tags with proper HTML structure
    # (catches HTML output without many <p> tags, e.g., list-heavy content)
    h2_count = content.count('<h2>')
    has_lists = '<ul>' in content or '<ol>' in content
    if h2_count >= 2 and has_lists:
        return content

    # Step 1: Restore newlines before ## and ### markers
    # These markers exist in the flat text but have no preceding newline
    content = re.sub(r'\s*(#{2,3})\s+', r'\n\n\1 ', content)

    # Step 2: Restore newlines before bullet points (- at start of sentence)
    content = re.sub(r'(?<=[.!?])\s+(-\s)', r'\n\1', content)

    # Step 3: Restore paragraph breaks after sentence-ending punctuation
    # followed by a capital letter (paragraph boundary heuristic)
    content = re.sub(r'([.!?])\s+([A-Z])', r'\1\n\n\2', content)

    # Step 4: Now convert the restored Markdown to HTML
    # First, strip any existing partial HTML tags to avoid double-wrapping
    # Remove lone <h2>...</h2> that wraps the entire content
    if content.count('<h2>') == 1 and content.count('</h2>') == 1:
        h2_start = content.find('<h2>')
        h2_end = content.find('</h2>')
        # If the single h2 wraps a huge block (>500 chars), it's the broken pattern
        if h2_end - h2_start > 500:
            h2_text_end = content.find(' ', h2_start + 4, h2_start + 200)
            if h2_text_end == -1:
                h2_text_end = h2_start + 100
            # Extract just the heading text, close it, then keep the rest
            heading_text = content[h2_start + 4:h2_text_end]
            rest = content[h2_text_end:]
            content = f"## {heading_text}\n\n{rest}"
        else:
            # Normal single h2 — strip the tags so markdown can re-process
            inner = content[h2_start + 4:h2_end]
            before = content[:h2_start]
            after = content[h2_end + 5:]
            content = f"{before}## {inner}\n\n{after}"

    # Step 5: Convert Markdown to HTML using the markdown library
    html = md.markdown(content, extensions=['extra'])

    # Step 6: Validate — if conversion produced at least 2 <h2> and 3 <p>, use it
    if html.count('<h2>') >= 1 and html.count('<p>') >= 3:
        return html

    # Fallback: if markdown conversion failed, do manual wrapping
    return _manual_html_wrap(content)


def _manual_html_wrap(content):
    """
    Fallback HTML wrapper when markdown conversion doesn't produce good results.
    Splits on double-newlines and wraps each block appropriately.
    """
    # Split on double newlines (paragraph boundaries)
    blocks = re.split(r'\n\n+', content.strip())
    html_parts = []

    for block in blocks:
        block = block.strip()
        if not block:
            continue

        # Heading detection
        if block.startswith('### '):
            text = block[4:].strip()
            html_parts.append(f'<h3>{text}</h3>')
        elif block.startswith('## '):
            text = block[3:].strip()
            html_parts.append(f'<h2>{text}</h2>')
        elif block.startswith('# '):
            text = block[2:].strip()
            html_parts.append(f'<h2>{text}</h2>')
        # Bullet list detection
        elif block.startswith('- ') or block.startswith('* '):
            items = re.split(r'\n[-*]\s+', block)
            items[0] = re.sub(r'^[-*]\s+', '', items[0])
            li_items = ''.join(f'<li>{item.strip()}</li>' for item in items if item.strip())
            html_parts.append(f'<ul>{li_items}</ul>')
        # Numbered list detection
        elif re.match(r'^\d+[.)]\s', block):
            items = re.split(r'\n\d+[.)]\s+', block)
            items[0] = re.sub(r'^\d+[.)]\s+', '', items[0])
            li_items = ''.join(f'<li>{item.strip()}</li>' for item in items if item.strip())
            html_parts.append(f'<ol>{li_items}</ol>')
        # Regular paragraph
        else:
            # Convert **bold** to <strong>bold</strong>
            text = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', block)
            html_parts.append(f'<p>{text}</p>')

    return '\n'.join(html_parts)


# ──────────────────────────────────────────────────────────────────
# FIX 2: AI PHRASE REMOVAL
# ──────────────────────────────────────────────────────────────────

def fix_ai_phrases(content):
    """
    Replaces overused AI phrases with neutral alternatives.
    Processes longer phrases first to prevent partial matches.
    Returns (fixed_content, list_of_replacements_made).
    """
    replacements = []

    for phrase, replacement in AI_PHRASES_TO_REMOVE:
        pattern = re.compile(re.escape(phrase), re.IGNORECASE)
        matches = pattern.findall(content)
        if matches:
            if replacement:
                content = pattern.sub(replacement, content)
                replacements.append(f"'{phrase}' → '{replacement}' ({len(matches)}x)")
            else:
                content = pattern.sub('', content)
                content = re.sub(r'\s{2,}', ' ', content)
                replacements.append(f"'{phrase}' removed ({len(matches)}x)")

    # Catch-all: replace any remaining 'landscape' in running text with 'market'.
    # Protected from matching inside URLs (href="...-landscape-...") and HTML
    # attributes by excluding chars that surround words in those contexts.
    _landscape_catchall = re.compile(
        r"""(?<![a-zA-Z0-9_"'-])landscape(?![a-zA-Z0-9_"'-])""",
        re.IGNORECASE,
    )
    remaining = _landscape_catchall.findall(content)
    if remaining:
        content = _landscape_catchall.sub("market", content)
        replacements.append(f"'landscape' catch-all ({len(remaining)}x)")

    # Clean up double spaces and orphaned punctuation
    content = re.sub(r'\s{2,}', ' ', content)
    content = re.sub(r'\s+([.,;:!?])', r'\1', content)

    return content, replacements


# ──────────────────────────────────────────────────────────────────
# FIX 3: IMAGE ALT TEXT
# ──────────────────────────────────────────────────────────────────

def derive_alt_text(blog):
    """Generates descriptive alt text from the blog's slug and title."""
    slug = blog.get("slug", "")
    slug_words = [w.capitalize() for w in slug.split("-")
                  if len(w) > 2 and w.lower() not in SLUG_NOISE_WORDS][:5]
    alt = " ".join(slug_words) if slug_words else blog.get("title", "")[:80]

    if alt.lower() in ("related illustration", "image", "photo", "illustration", ""):
        alt = blog.get("title", "")[:80]

    return alt


def fix_alt_text(blog):
    """Replaces generic alt text with descriptive slug-based text."""
    content = blog.get("content", "")
    changes = 0

    generic_alts = ['Related illustration', 'related illustration',
                    'Image', 'image', 'Photo', 'photo',
                    'Illustration', 'illustration']

    alt_text = derive_alt_text(blog)

    for generic in generic_alts:
        old = f'alt="{generic}"'
        if old in content:
            content = content.replace(old, f'alt="{alt_text}"')
            changes += 1

    # Also fix empty alt tags
    content = re.sub(r'alt=""', f'alt="{alt_text}"', content)

    blog["content"] = content
    return changes


# ──────────────────────────────────────────────────────────────────
# FIX 4: CROSS-LINKING
# ──────────────────────────────────────────────────────────────────

def _overlap_score(text_a, text_b):
    """Fraction of the smaller word set shared between two strings."""
    def words(s):
        return set(w for w in re.sub(r'[^a-z0-9\s]', '', s.lower()).split()
                   if len(w) > 2 and w not in SLUG_NOISE_WORDS)
    wa, wb = words(text_a), words(text_b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def add_cross_links(blogs, base_url="/blog/"):
    """
    Adds a Related Articles section to each blog based on keyword overlap.
    Inserts before the closing content or replaces <!-- RELATED_ARTICLES_PLACEHOLDER -->.
    """
    # Build corpus for scoring
    corpus = [{"title": b.get("title", ""), "slug": b.get("slug", ""),
               "category": b.get("category", "")} for b in blogs]

    linked_count = 0

    for blog in blogs:
        content = blog.get("content", "")

        # Skip if already has Related Articles
        if "Related Articles" in content:
            continue

        current_slug = blog.get("slug", "")
        current_text = f"{blog.get('title', '')} {blog.get('category', '')}"

        # Score all candidates
        scored = []
        for c in corpus:
            if c["slug"] == current_slug:
                continue
            score = _overlap_score(current_text,
                                   f"{c['title']} {c['category']}")
            if score >= CROSS_LINK_MIN_SCORE:
                scored.append((score, c))

        scored.sort(key=lambda x: x[0], reverse=True)
        selected = [c for _, c in scored[:CROSS_LINK_MAX_PER_BLOG]]

        # Fallback: slug token overlap for thin categories
        if len(selected) < CROSS_LINK_MAX_PER_BLOG:
            slug_tokens_a = set(current_slug.split("-")) - SLUG_NOISE_WORDS
            already = {c["slug"] for c in selected}
            for c in corpus:
                if c["slug"] in already or c["slug"] == current_slug:
                    continue
                slug_tokens_b = set(c.get("slug", "").split("-")) - SLUG_NOISE_WORDS
                if len(slug_tokens_a & slug_tokens_b) >= 2:
                    selected.append(c)
                if len(selected) >= CROSS_LINK_MAX_PER_BLOG:
                    break

        if not selected:
            continue

        # Build HTML
        html = "\n<h2>Related Articles</h2>\n<ul>\n"
        for s in selected:
            link = f"{base_url.rstrip('/')}/{s['slug'].lstrip('/')}"
            html += f'<li><a href="{link}">{s["title"]}</a></li>\n'
        html += "</ul>"

        # Insert: replace placeholder or append before end
        if "<!-- RELATED_ARTICLES_PLACEHOLDER -->" in content:
            content = content.replace("<!-- RELATED_ARTICLES_PLACEHOLDER -->", html)
        else:
            content = content + "\n" + html

        blog["content"] = content
        linked_count += 1

    return linked_count


# ──────────────────────────────────────────────────────────────────
# FIX 5: LONG PARAGRAPH SPLITTING
# ──────────────────────────────────────────────────────────────────

def fix_long_paragraphs(content, max_chars=800):
    """
    Splits <p> blocks exceeding max_chars at sentence boundaries.
    """
    def split_paragraph(match):
        inner = match.group(1)
        if len(inner) <= max_chars:
            return match.group(0)

        # Split at sentence boundaries
        sentences = re.split(r'(?<=[.!?])\s+', inner)
        if len(sentences) <= 1:
            return match.group(0)

        # Build paragraphs that stay under the limit
        parts = []
        current = []
        current_len = 0

        for sentence in sentences:
            if current_len + len(sentence) > max_chars and current:
                parts.append(' '.join(current))
                current = [sentence]
                current_len = len(sentence)
            else:
                current.append(sentence)
                current_len += len(sentence) + 1

        if current:
            parts.append(' '.join(current))

        return ''.join(f'<p>{part}</p>' for part in parts)

    return re.sub(r'<p>(.*?)</p>', split_paragraph, content, flags=re.DOTALL | re.IGNORECASE)


# ──────────────────────────────────────────────────────────────────
# AUDIT & REPORTING
# ──────────────────────────────────────────────────────────────────

def generate_report(blogs_before, blogs_after):
    """Generates a before/after comparison report."""
    lines = []
    lines.append("=" * 70)
    lines.append("SEO OPTIMIZATION REPORT")
    lines.append("=" * 70)
    lines.append(f"Total blogs processed: {len(blogs_after)}")
    lines.append("")

    # HTML structure
    before_no_p = sum(1 for d in blogs_before if '<p>' not in d.get('content', ''))
    after_no_p = sum(1 for d in blogs_after if '<p>' not in d.get('content', ''))
    lines.append(f"[HTML Structure]")
    lines.append(f"  Before: {before_no_p} blogs missing <p> tags")
    lines.append(f"  After:  {after_no_p} blogs missing <p> tags")
    lines.append("")

    # AI phrases
    phrases_to_check = ["landscape", "robust", "a testament to", "cutting-edge",
                        "leverage", "holistic", "seamlessly", "the evolving"]
    lines.append(f"[AI Phrase Contamination]")
    for phrase in phrases_to_check:
        before_count = sum(1 for d in blogs_before if phrase in d.get('content', '').lower())
        after_count = sum(1 for d in blogs_after if phrase in d.get('content', '').lower())
        lines.append(f"  '{phrase}': {before_count} → {after_count}")
    lines.append("")

    # Alt text
    before_generic = sum(1 for d in blogs_before
                         for alt in re.findall(r'alt="([^"]*)"', d.get('content', ''))
                         if alt.lower() in ('related illustration', 'image', 'photo', ''))
    after_generic = sum(1 for d in blogs_after
                        for alt in re.findall(r'alt="([^"]*)"', d.get('content', ''))
                        if alt.lower() in ('related illustration', 'image', 'photo', ''))
    lines.append(f"[Image Alt Text]")
    lines.append(f"  Generic alt text: {before_generic} → {after_generic}")
    lines.append("")

    # Cross-links
    before_links = sum(1 for d in blogs_before if 'Related Articles' in d.get('content', ''))
    after_links = sum(1 for d in blogs_after if 'Related Articles' in d.get('content', ''))
    lines.append(f"[Cross-Linking]")
    lines.append(f"  Blogs with Related Articles: {before_links} → {after_links}")
    lines.append("")

    # Long paragraphs
    def count_long_p(blogs):
        count = 0
        for d in blogs:
            for p in re.findall(r'<p>(.*?)</p>', d.get('content', ''), re.DOTALL):
                if len(re.sub(r'<[^>]+>', '', p)) > 800:
                    count += 1
                    break
        return count

    before_long = count_long_p(blogs_before)
    after_long = count_long_p(blogs_after)
    lines.append(f"[Long Paragraphs]")
    lines.append(f"  Blogs with >800 char paragraphs: {before_long} → {after_long}")
    lines.append("")

    lines.append("=" * 70)
    return "\n".join(lines)


# ──────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────

def main():
    if os.name == 'nt':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Post-process output.json for SEO optimization")
    parser.add_argument('--input', type=str, default=None,
                        help='Path to output.json (default: reads from config.json)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show stats without modifying the file')
    parser.add_argument('--base-url', type=str, default='/blog/',
                        help='Base URL for cross-links (default: /blog/)')
    parser.add_argument('--no-crosslink', action='store_true',
                        help='Skip cross-linking step')
    args = parser.parse_args()

    # Resolve input path
    if args.input:
        input_path = args.input
    else:
        config_path = os.path.join(os.path.dirname(__file__), 'config.json')
        if os.path.exists(config_path):
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            input_path = config.get('output_file', 'data/output.json')
            if not os.path.isabs(input_path):
                input_path = os.path.join(os.path.dirname(__file__), input_path)
        else:
            input_path = 'data/output.json'

    if not os.path.exists(input_path):
        print(f"Error: {input_path} not found.")
        sys.exit(1)

    # Load blogs
    print(f"Loading {input_path}...")
    with open(input_path, 'r', encoding='utf-8') as f:
        blogs = json.load(f)

    print(f"Loaded {len(blogs)} blogs.")

    # Save a deep copy for the report
    import copy
    blogs_before = copy.deepcopy(blogs)

    # ── Fix 1: HTML Structure ──
    print("\n[1/5] Fixing HTML structure...")
    html_fixed = 0
    for blog in blogs:
        content = blog.get("content", "")
        if not content:
            continue
        fixed = fix_html_structure(content)
        if fixed != content:
            blog["content"] = fixed
            html_fixed += 1
    print(f"  Fixed {html_fixed} blogs")

    # ── Fix 2: AI Phrases ──
    print("\n[2/5] Removing AI phrases...")
    phrase_blogs_fixed = 0
    total_replacements = 0
    for blog in blogs:
        content = blog.get("content", "")
        if not content:
            continue
        fixed, replacements = fix_ai_phrases(content)
        if replacements:
            blog["content"] = fixed
            phrase_blogs_fixed += 1
            total_replacements += len(replacements)

    # Also clean AI phrases from excerpts and meta descriptions
    for blog in blogs:
        excerpt = blog.get("excerpt", "")
        if excerpt:
            fixed, _ = fix_ai_phrases(excerpt)
            blog["excerpt"] = fixed
        meta_desc = blog.get("metaDescription", "")
        if meta_desc:
            fixed, _ = fix_ai_phrases(meta_desc)
            blog["metaDescription"] = fixed

    print(f"  Fixed {phrase_blogs_fixed} blogs ({total_replacements} total replacements)")

    # ── Fix 3: Alt Text ──
    print("\n[3/5] Fixing image alt text...")
    alt_fixed = 0
    for blog in blogs:
        changes = fix_alt_text(blog)
        alt_fixed += changes
    print(f"  Fixed {alt_fixed} alt text instances")

    # ── Fix 4: Cross-Linking ──
    if not args.no_crosslink:
        print("\n[4/5] Adding cross-links...")
        linked = add_cross_links(blogs, base_url=args.base_url)
        print(f"  Added Related Articles to {linked} blogs")
    else:
        print("\n[4/5] Cross-linking skipped (--no-crosslink)")

    # ── Fix 5: Long Paragraphs ──
    print("\n[5/5] Splitting long paragraphs...")
    para_fixed = 0
    for blog in blogs:
        content = blog.get("content", "")
        if not content:
            continue
        fixed = fix_long_paragraphs(content)
        if fixed != content:
            blog["content"] = fixed
            para_fixed += 1
    print(f"  Fixed {para_fixed} blogs")

    # ── Generate Report ──
    report = generate_report(blogs_before, blogs)
    print(f"\n{report}")

    # Save report
    report_path = os.path.join(os.path.dirname(input_path), "seo_optimization_report.txt")
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(report)
    print(f"Report saved to {report_path}")

    # ── Save optimized output ──
    if args.dry_run:
        print("\n[DRY RUN] No changes written to disk.")
    else:
        tmp_path = input_path + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(blogs, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, input_path)
        print(f"\nOptimized output saved to {input_path}")


if __name__ == "__main__":
    main()
