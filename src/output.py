"""
src/output.py — Crash-safe output file management and content format handling.

FORMAT HANDLING:
  Gemini may output HTML directly or Markdown depending on the prompt.
  If content is already HTML (detected by _is_html()), it passes through unchanged.
  If content is Markdown, it's converted to HTML using Python's markdown library.

I/O STRATEGY:
  During generation, blogs are appended to a JSONL working file (.wip)
  as one JSON object per line. This is an O(1) append — no reading or
  rewriting the entire file. After generation, finalize_output() converts
  the JSONL to a standard JSON array (output.json).

  Previous approach: read-modify-write the entire JSON array per blog.
  For 1,500 blogs = ~4.5 GB total I/O. For 30,000 blogs = ~900 GB.
  New approach: O(1) appends + one final conversion = ~60 MB total.

  Crash safety: each JSONL line is a complete record. If the machine
  crashes, you lose at most the blog being written at that moment.

FINAL OUTPUT FORMAT:
  The final output.json is a standard JSON array (unchanged from before).
  Only the intermediate working file uses JSONL format.
"""

import json
import os
import markdown as md


def _is_html(text):
    """
    Detects whether content is already HTML (vs Markdown).
    Checks for common HTML block tags that Gemini outputs when asked for HTML.
    """
    html_indicators = ('<h2>', '<h2 ', '<h3>', '<h3 ', '<p>', '<p ', '<ul>', '<ol>')
    text_lower = text[:500].lower()
    return any(tag in text_lower for tag in html_indicators)


def markdown_to_html(markdown_text):
    """
    Converts Markdown text to HTML. Skips conversion if content is already HTML.

    WHAT IT CONVERTS:
      ## Heading      → <h2>Heading</h2>
      ### Subheading  → <h3>Subheading</h3>
      **bold text**   → <strong>bold text</strong>
      - bullet item   → <li>bullet item</li> (in <ul>)
      Regular text    → <p>Regular text</p>

    Args:
        markdown_text: Markdown-formatted or HTML string from Gemini

    Returns:
        str: HTML-formatted string ready for the output file
    """
    if not markdown_text:
        return ""
    # Skip conversion if content is already HTML
    if _is_html(markdown_text):
        return markdown_text
    # Convert Markdown with common extensions for better formatting
    return md.markdown(markdown_text, extensions=['extra'])


def _wip_path(output_file):
    """
    Returns the JSONL working file path.
    The .wip file uses JSONL format (one JSON object per line) for O(1) appends.
    """
    return output_file + ".wip"


def init_output_file(output_file):
    """
    Prepares the working file for blog generation.

    Three scenarios:
      1. Fresh start: creates an empty .wip file
      2. Resuming interrupted run: .wip exists, keep it as-is
      3. Continuing after completed run: converts existing output.json
         to JSONL in .wip for appending new blogs
    """
    abs_path = os.path.abspath(output_file)
    dir_name = os.path.dirname(abs_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)

    wip = _wip_path(output_file)

    if os.path.exists(wip):
        # Resuming from an interrupted run — .wip has partial data
        return

    if os.path.exists(output_file):
        # Previous run completed — convert existing JSON array to JSONL
        # so we can append new blogs from a continued queue
        with open(output_file, 'r', encoding='utf-8') as f:
            blogs = json.load(f)
        with open(wip, 'w', encoding='utf-8') as f:
            for blog in blogs:
                f.write(json.dumps(blog, ensure_ascii=False) + '\n')
    else:
        # Fresh start — create empty working file
        with open(wip, 'w', encoding='utf-8') as f:
            pass  # empty file


def append_blog(output_file, blog_dict):
    """
    Adds one generated blog to the working JSONL file.

    PROCESS:
      1. Convert the blog's Markdown content to HTML
      2. Append as a single JSON line to the .wip file

    This is O(1) — no reading or rewriting existing data.
    Each line is a complete JSON object, so partial writes are safe.

    Args:
        output_file: path to the output JSON file (we use .wip suffix internally)
        blog_dict:   the generated blog data to append
    """
    wip = _wip_path(output_file)

    # Convert Markdown content to HTML
    if "content" in blog_dict and blog_dict["content"]:
        blog_dict["content"] = markdown_to_html(blog_dict["content"])

    # Append as JSONL (one JSON object per line) — O(1) operation
    with open(wip, 'a', encoding='utf-8') as f:
        f.write(json.dumps(blog_dict, ensure_ascii=False) + '\n')


def get_count(output_file):
    """
    Returns the number of blogs currently generated.

    Checks the .wip file first (active generation), then falls back
    to the final output.json (completed run).

    Returns 0 if neither file exists (generation hasn't started).
    """
    wip = _wip_path(output_file)

    if os.path.exists(wip):
        count = 0
        with open(wip, 'r', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    count += 1
        return count

    if os.path.exists(output_file):
        with open(output_file, 'r', encoding='utf-8') as f:
            return len(json.load(f))

    return 0


def finalize_output(output_file):
    """
    Converts the JSONL working file to the final JSON array format.

    Called at the end of generate.py to produce the standard output.json
    that downstream tools (merge_images, filter) expect.

    Returns the total number of blogs in the final file.
    """
    wip = _wip_path(output_file)

    if not os.path.exists(wip):
        return 0

    # Read JSONL into a list
    blogs = []
    with open(wip, 'r', encoding='utf-8') as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                blogs.append(json.loads(stripped))

    # Write final JSON array (atomic write)
    tmp_path = output_file + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(blogs, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, output_file)

    # Clean up working file
    os.remove(wip)

    return len(blogs)
