"""
src/logger.py — All terminal output goes through this module.

WHY:
  Instead of scattering print() calls everywhere, every module calls
  these functions. This means:
  - Consistent formatting across the entire tool
  - Easy to change what info is shown (e.g., hide costs on free tier)
  - No accidental debug prints left in production code

RULE: No other file inside src/ should use print() directly.
      preprocess.py and generate.py (entry points) may use print()
      for their own simple status messages.
"""

import sys
import time

_start_time = time.time()

def _elapsed():
    s = int(time.time() - _start_time)
    return f"[+{s//3600:02d}:{s%3600//60:02d}:{s%60:02d}]"


def log_startup(config):
    """
    Prints the startup banner when generate.py begins.

    This is the first thing the user sees. It confirms which provider,
    model, and limits are active BEFORE any API call happens.
    If something looks wrong, user can Ctrl+C before wasting any calls.
    """
    provider = config.get("provider", "unknown")
    provider_config = config.get(provider, {})
    model = provider_config.get("model", "unknown")

    print("\n" + "=" * 60)
    print("  BLOG GENERATOR")
    print("=" * 60)
    print(f"  Provider : {provider}")
    print(f"  Model    : {model}")
    print(f"  Max calls: {config.get('max_api_calls', '?')}")
    print(f"  Output   : {config.get('output_file', '?')}")
    print("=" * 60 + "\n")


def log_preprocess_summary(total, after_length, after_context, after_dedup, metadata_only=0):
    """
    Prints the filtering results after preprocessing completes.

    Shows a clear breakdown: how many blogs we started with,
    how many each filter removed, and the final queue size.
    This is how you verify preprocessing worked correctly.

    Args:
        total:         original number of blogs loaded from the file
        after_length:  count remaining after removing too-short blogs (rewrite mode only)
        after_context: count remaining after removing missing-context blogs
        after_dedup:   count remaining after removing duplicates (= final queue)
        metadata_only: count of blogs routed to metadata-only generation mode
    """
    # Calculate how many were truly discarded (no content AND no usable metadata)
    short_discarded = total - after_length - metadata_only
    missing = after_length - after_context
    dupes = after_context + metadata_only - after_dedup

    print("\n" + "-" * 40)
    print("  PREPROCESSING SUMMARY")
    print("-" * 40)
    print(f"  Total loaded        : {total}")
    print(f"  Rewrite mode        : {after_length} (has content)")
    print(f"  Metadata-only mode  : {metadata_only} (generate from title/excerpt)")
    print(f"  Discarded (no data) : {short_discarded}")
    print(f"  Missing context     : {missing} removed")
    print(f"  Near-duplicates     : {dupes} removed")
    print(f"  Final queue size    : {after_dedup}")
    print("-" * 40 + "\n")


def log_progress(calls_made, max_calls, blog_title, provider=None, cost=None):
    """
    Prints one line per successful blog generation.

    This is the main progress indicator — the line the user watches
    scrolling in their terminal to know things are working.

    Example:  [3/1500] $0.0012 Generated: "How to Build a Sales Pipeline"
    """
    # Truncate long titles so the terminal line doesn't wrap
    short_title = blog_title[:50] + "..." if len(blog_title) > 50 else blog_title
    cost_str = f" {cost}" if cost else ""
    print(f'  {_elapsed()} [{calls_made}/{max_calls}]{cost_str} Generated: "{short_title}"')


def log_budget_hit(reason, calls_made, output_file):
    """
    Prints when the API call limit is reached and generation stops.

    This is NOT an error — it's the expected way a large run pauses.
    The message tells the user their work is saved and they can resume.
    """
    print(f"\n  LIMIT REACHED: {reason}  {_elapsed()}")
    print(f"  Calls made: {calls_made}")
    print(f"  Output saved to: {output_file}")
    print("  Run again to resume from where you left off.\n")


def log_complete(calls_made, output_file, provider=None):
    """
    Prints when ALL queued blogs have been processed.

    This means the entire job is finished — different from a budget stop.
    """
    print("\n" + "=" * 60)
    print("  GENERATION COMPLETE")
    print("=" * 60)
    print(f"  Total API calls : {calls_made}")
    print(f"  Elapsed time    : {_elapsed()}")
    print(f"  Output file     : {output_file}")
    print("=" * 60 + "\n")


def log_error(blog_title, error_message, attempt, max_retries):
    """
    Prints when a single blog generation attempt fails.

    Shows the retry count so the user knows if the tool will
    try again or give up on this blog and move to the next.
    Output goes to stderr so it's visually distinct.
    """
    short_title = blog_title[:50] + "..." if len(blog_title) > 50 else blog_title
    print(f'  ERROR [{attempt}/{max_retries}] "{short_title}": {error_message}', file=sys.stderr)


def log_skip(blog_title, reason):
    """
    Prints when a blog is permanently skipped (all retries exhausted).

    The blog title and reason are also written to skipped.log by
    the generator, so you have a record of what was missed.
    """
    short_title = blog_title[:50] + "..." if len(blog_title) > 50 else blog_title
    print(f'  SKIPPED: "{short_title}" -- {reason}')


def log_rate_wait(seconds):
    """
    Prints when the tool is pausing to respect API rate limits.

    Without this message, the user would think the tool froze.
    """
    print(f"  Rate limit: waiting {seconds:.0f}s...")


def log_interrupt():
    """
    Prints when the user presses Ctrl+C.

    Reassures them that all completed work has been saved.
    The checkpoint system means they can resume anytime.
    """
    print(f"\n  INTERRUPTED: Progress saved. Run again to resume.  {_elapsed()}\n")
