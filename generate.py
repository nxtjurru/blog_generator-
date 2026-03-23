#!/usr/bin/env python3
"""
generate.py — Entry point #2. Run this AFTER preprocess.py.

USAGE:
  python generate.py            → start or resume generation
  python generate.py --reset    → clear checkpoint and start fresh
  python generate.py --dry-run  → show what would happen without calling API

WHAT IT DOES:
  1. Loads config, queue, prompt template, and checkpoint
  2. Initializes the AI provider (Gemini) and budget tracker
  3. Processes blogs in batches using the Batch API (50% cost savings):
     - Build prompts for batch_size blogs at a time
     - Submit batch to Gemini Batch API
     - Parse all responses
     - Retry any individually failed items
     - Save results and update checkpoint
  4. Prints progress after each batch and summary at the end

RESUME BEHAVIOR:
  The checkpoint records the last completed queue index.
  If you stop the tool and run it again, it picks up from the next blog.
"""

import argparse
import json
import os
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)


def enable_utf8_output():
    """Enable UTF-8 output encoding on Windows for Unicode characters."""
    if os.name == 'nt':
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


from src.budget import BudgetTracker
from src import checkpoint
from src.generator import generate_blog, build_prompt, parse_response, _truncate_content
from src.output import init_output_file, append_blog, get_count, finalize_output
from src.providers.base import MaxRequestsReached, RateLimitError
from src.logger import (
    log_startup, log_progress, log_budget_hit,
    log_complete, log_interrupt
)


def load_provider(config):
    """
    Creates the AI provider instance based on config.json settings.
    """
    provider_name = config.get("provider", "gemini")

    if provider_name == "gemini":
        from src.providers.gemini import GeminiProvider
        return GeminiProvider(config)
    else:
        print(f"  ERROR: Unknown provider '{provider_name}'. Check config.json.")
        sys.exit(1)


def log_to_skipped(skipped_log, title, reason):
    """
    Appends a skipped blog entry to the skipped.log file.
    """
    abs_path = os.path.abspath(skipped_log)
    dir_name = os.path.dirname(abs_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)

    with open(skipped_log, 'a', encoding='utf-8') as f:
        f.write(f"{title} | {reason}\n")


def process_batch(provider, prompts, custom_instructions, batch_items,
                  budget, output_file, skipped_log, progress_file, provider_name):
    """
    Processes a batch of blog items through the Batch API.

    Steps:
      1. Build prompts for all items in the batch (selecting template by generation_mode)
      2. Submit to Batch API
      3. Parse responses
      4. Retry any failures individually
      5. Save results and update checkpoint

    Returns:
        (blogs_generated, blogs_skipped, should_stop) — counts for this batch
        and a flag to signal the main loop to stop.
    """
    blogs_generated = 0
    blogs_skipped = 0

    # Build prompts for the batch, selecting template based on generation_mode
    prompt_list = []
    for queue_idx, blog_data in batch_items:
        generation_mode = blog_data.get("generation_mode", "rewrite")
        if generation_mode == "generate":
            prompt_template = prompts.get("metadata_only", prompts.get("default", ""))
        else:
            prompt_template = prompts.get("default", "")
        prompt = build_prompt(prompt_template, custom_instructions, blog_data)
        prompt_list.append(prompt)

    # Submit to provider (mode determines batch vs individual processing)
    try:
        print(f"\n  Processing {len(prompt_list)} blogs...")
        responses = provider.generate_batch(prompt_list)
    except MaxRequestsReached as e:
        print(f"\n  Stopped: {e}")
        print(f"  Progress saved. Run again to continue.")
        return blogs_generated, blogs_skipped, True  # signal to stop
    except RateLimitError as e:
        print(f"\n  Rate limited: {e}")
        print(f"  Waiting 60 seconds before retrying...")
        time.sleep(60)
        try:
            responses = provider.generate_batch(prompt_list)
        except RateLimitError as retry_e:
            # Both attempts hit rate limits — quota is exhausted, stop entirely
            print(f"\n  Still rate limited after wait: {retry_e}")
            print(f"  API quota exhausted. Progress saved. Run again later.")
            return blogs_generated, blogs_skipped, True  # signal to stop
        except Exception as retry_e:
            print(f"  Retry failed: {retry_e}")
            # Fall back to None responses
            responses = [None] * len(prompt_list)
    except Exception as e:
        print(f"\n  Processing failed: {e}")
        print(f"  Will retry items individually...")
        responses = [None] * len(prompt_list)

    # Process responses
    for idx, ((queue_idx, blog_data), response_text) in enumerate(zip(batch_items, responses)):
        title = blog_data.get("title", "Unknown")

        if response_text:
            # Try to parse the batch response
            try:
                blog_dict = parse_response(response_text)

                # Safety net: truncate content if it exceeds target by >20%
                target_wc = blog_data.get("target_word_count", 800)
                _truncate_content(blog_dict, target_wc)

                blog_dict["original_index"] = blog_data.get("original_index", -1)
                blog_dict["featuredImage"] = ""

                budget.record_call()
                append_blog(output_file, blog_dict)
                blogs_generated += 1

                log_progress(
                    budget.calls_made,
                    budget.max_api_calls,
                    blog_dict.get("title", title),
                    provider=provider_name,
                    cost=budget.get_cost_string(),
                )

            except Exception as parse_err:
                print(f"    Parse error for \"{title[:50]}\": {parse_err}")
                # Try individual retry
                result = _retry_individual(provider, prompts, custom_instructions,
                                          blog_data, budget)
                if result:
                    budget.record_call()
                    append_blog(output_file, result)
                    blogs_generated += 1
                    log_progress(budget.calls_made, budget.max_api_calls, result.get("title", title),
                                provider=provider_name, cost=budget.get_cost_string())
                else:
                    blogs_skipped += 1
                    log_to_skipped(skipped_log, title, "Failed after batch + retry")
        else:
            # Batch returned None for this item — try individual
            print(f"    Batch returned no response for \"{title[:50]}\" — retrying individually...")
            result = _retry_individual(provider, prompts, custom_instructions,
                                      blog_data, budget)
            if result:
                budget.record_call()
                append_blog(output_file, result)
                blogs_generated += 1
                log_progress(budget.calls_made, budget.max_api_calls, result.get("title", title),
                            provider=provider_name, cost=budget.get_cost_string())
            else:
                blogs_skipped += 1
                log_to_skipped(skipped_log, title, "Failed after batch + individual retry")

        # Save checkpoint every 10 items and on last item (balances safety vs I/O)
        is_last = (idx == len(batch_items) - 1)
        if (idx + 1) % 10 == 0 or is_last:
            checkpoint.save(progress_file, {
                "last_completed_index": queue_idx,
                "budget": budget.to_dict()
            })

    return blogs_generated, blogs_skipped, False  # no stop signal


def _retry_individual(provider, prompts, custom_instructions, blog_data, budget):
    """
    Retries a single blog generation using the individual API.
    Used as fallback when batch processing fails for specific items.
    Selects the appropriate prompt template based on generation_mode.
    """
    try:
        can_go, reason = budget.can_make_call()
        if not can_go:
            return None

        # Select template based on generation_mode
        generation_mode = blog_data.get("generation_mode", "rewrite")
        if generation_mode == "generate":
            prompt_template = prompts.get("metadata_only", prompts.get("default", ""))
        else:
            prompt_template = prompts.get("default", "")

        result = generate_blog(
            provider=provider,
            prompt_template=prompt_template,
            custom_instructions=custom_instructions,
            blog_data=blog_data
        )
        return result
    except MaxRequestsReached:
        return None
    except Exception as e:
        print(f"    Individual retry also failed: {e}")
        return None


def main():
    enable_utf8_output()  # Fix Windows Unicode output

    # ── Parse command-line flags ──
    parser = argparse.ArgumentParser(description="Generate blogs from the preprocessed queue")
    parser.add_argument('--reset', action='store_true',
                        help='Clear checkpoint and start generation from the beginning')
    parser.add_argument('--dry-run', action='store_true',
                        help='Show what would be generated without making API calls')
    args = parser.parse_args()

    # ── Load config ──
    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    # ── Resolve file paths ──
    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    queue_file = resolve("queue_file")
    output_file = resolve("output_file")
    progress_file = resolve("progress_file")
    skipped_log = resolve("skipped_log")

    # ── Load prompt templates ──
    prompts_path = os.path.join(SCRIPT_DIR, 'prompts.json')
    with open(prompts_path, 'r', encoding='utf-8') as f:
        prompts = json.load(f)

    custom_instructions = prompts.get("custom_instructions", "")

    # ── Load queue ──
    if not os.path.exists(queue_file):
        print("  ERROR: Queue file not found. Run preprocess.py first.")
        sys.exit(1)

    with open(queue_file, 'r', encoding='utf-8') as f:
        queue = json.load(f)

    if not queue:
        print("  ERROR: Queue is empty. Run preprocess.py first.")
        sys.exit(1)

    # ── Handle --reset flag ──
    if args.reset:
        print("  Resetting: clearing checkpoint and output...")
        for filepath in [progress_file, output_file, output_file + ".wip"]:
            if os.path.exists(filepath):
                os.remove(filepath)
                print(f"    Deleted: {os.path.basename(filepath)}")
        if os.path.exists(skipped_log):
            os.remove(skipped_log)
            print(f"    Deleted: {os.path.basename(skipped_log)}")
        print()

    # ── Initialize budget tracker ──
    provider_name = config.get("provider", "gemini")
    provider_config = config.get(provider_name, {})

    # Use max_requests from provider's paid_tier config as the single limit
    paid_tier = provider_config.get("paid_tier", {})
    max_calls = paid_tier.get("max_requests", config.get("max_api_calls", 1500))

    budget = BudgetTracker(
        max_api_calls=max_calls,
    )

    # ── Load checkpoint (resume from previous run) ──
    resume_index = -1

    saved_progress = checkpoint.load(progress_file)
    if saved_progress:
        resume_index = saved_progress.get("last_completed_index", -1)
        budget.restore(saved_progress.get("budget", {}))
        print(f"  Resuming from queue position {resume_index + 1} "
              f"(already completed: {resume_index + 1}/{len(queue)})")
        print(f"  API calls used so far: {budget.calls_made} (est. cost: {budget.get_cost_string()})")
        print()

    # ── Initialize output file ──
    init_output_file(output_file)

    # ── Print startup banner ──
    log_startup(config)

    # ── Get batch size from config ──
    batch_size = provider_config.get("batch_size", 50)
    print(f"  Batch size: {batch_size}")
    print()

    # ── Dry run mode ──
    if args.dry_run:
        start_from = resume_index + 1
        remaining = len(queue) - start_from
        num_batches = (remaining + batch_size - 1) // batch_size
        print(f"  DRY RUN: Would generate {remaining} blogs in {num_batches} batch(es)")
        print(f"  Starting from queue position {start_from}")
        print(f'  First blog: "{queue[start_from]["title"][:60]}"')
        if remaining > 1:
            print(f'  Last blog:  "{queue[-1]["title"][:60]}"')
        print("  No API calls will be made.")
        return

    # ── Initialize provider ──
    provider = load_provider(config)

    # ── Main generation loop (batched) ──
    total_generated = 0
    total_skipped = 0
    start_idx = resume_index + 1

    try:
        while start_idx < len(queue):
            # Budget check before each batch
            can_go, reason = budget.can_make_call()
            if not can_go:
                log_budget_hit(reason, budget.calls_made, output_file)
                break

            # Build the next batch
            end_idx = min(start_idx + batch_size, len(queue))
            batch_items = [(i, queue[i]) for i in range(start_idx, end_idx)]

            print(f"\n{'='*50}")
            print(f"  BATCH: Processing queue items {start_idx} to {end_idx - 1}")
            print(f"  ({end_idx - start_idx} blogs, {len(queue) - end_idx} remaining after this batch)")
            print(f"{'='*50}")

            # Process the batch
            gen, skip, should_stop = process_batch(
                provider=provider,
                prompts=prompts,
                custom_instructions=custom_instructions,
                batch_items=batch_items,
                budget=budget,
                output_file=output_file,
                skipped_log=skipped_log,
                progress_file=progress_file,
                provider_name=provider_name,
            )

            total_generated += gen
            total_skipped += skip
            start_idx = end_idx

            if should_stop:
                print(f"  Generation stopped. Progress saved. Run again to continue.")
                break

        else:
            # Loop completed without hitting budget limit
            log_complete(
                budget.calls_made,
                output_file,
                provider=provider_name,
            )

    except KeyboardInterrupt:
        log_interrupt()

    # ── Finalize output: convert JSONL working file to JSON array ──
    finalized_count = finalize_output(output_file)
    if finalized_count:
        print(f"\n  Finalized: {finalized_count} blogs written to {os.path.basename(output_file)}")

    # ── Print final summary ──
    total_output = finalized_count or get_count(output_file)
    print(f"\n  Session summary:")
    print(f"    Blogs generated this run : {total_generated}")
    print(f"    Blogs skipped this run   : {total_skipped}")
    print(f"    Total in output file     : {total_output}")
    budget.print_summary()
    print(f"    Queue remaining          : {len(queue) - start_idx}")
    print()


if __name__ == "__main__":
    main()
