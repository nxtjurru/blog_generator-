# Blog Generator Pipeline

An automated blog content generation and optimization system. It ingests raw blog data, rewrites content using the Gemini AI API, fetches featured images from Pexels, post-processes for SEO, and classifies each blog into a category — producing a final, publish-ready JSON output.

---

## Table of Contents

1. [Overview](#overview)
2. [Pipeline Architecture](#pipeline-architecture)
3. [Project Structure](#project-structure)
4. [Configuration](#configuration)
5. [Components](#components)
6. [Data Flow](#data-flow)
7. [Output Format](#output-format)
8. [Key Design Decisions](#key-design-decisions)
9. [Strengths](#strengths)
10. [Limitations](#limitations)

---

## Overview

**What it does:** Takes a folder of raw blog JSON files, rewrites each one using Gemini, finds a relevant featured image, fixes HTML/SEO issues, and assigns a category — all in one automated pipeline.

**Who it is for:** Content teams or developers who need to generate large volumes of SEO-optimized blog articles at scale without manual writing.

**Tech stack:**
- Python 3.10+
- Google Gemini API (`google-genai` SDK) — content generation
- Pexels API — featured image fetching
- BeautifulSoup4 — HTML parsing and fixing
- `markdown` library — format conversion

---

## Pipeline Architecture

The pipeline runs 6 steps in order. Steps 2 and 2b run in parallel.

```
INPUT (raw JSON files)
        │
        ▼
┌─────────────────┐
│  1. PREPROCESS  │  Filters, deduplicates, and builds generation queue
└────────┬────────┘
         │
         ▼
┌─────────────────┐   ┌─────────────────────┐
│  2. GENERATE    │───│ 2b. ADD IMAGES       │  (run in parallel)
│  (Gemini API)   │   │ (Pexels API)         │
└────────┬────────┘   └──────────┬──────────┘
         │                       │
         └─────────┬─────────────┘
                   ▼
         ┌──────────────────┐
         │  3. MERGE IMAGES │  Joins image URLs into output.json
         └────────┬─────────┘
                  │
                  ▼
         ┌──────────────────┐
         │  4. FILTER       │  Splits into with-image / no-image files
         └────────┬─────────┘
                  │
                  ▼
         ┌──────────────────┐
         │  5. SEO OPTIMIZE │  Fixes HTML, phrases, alt text, cross-links
         └────────┬─────────┘
                  │
                  ▼
         ┌──────────────────┐
         │  6. CATEGORIZE   │  Classifies + renames fields to final format
         └────────┬─────────┘
                  │
                  ▼
        OUTPUT (classified.json)
```

### Run Commands

```bash
python run.py                  # Full pipeline
python run.py --skip-images    # Skip image fetching (Steps 2b, 3, 4 skipped)
python run.py --dry-run        # Preview only — no API calls, no Steps 5 & 6
python run.py --rebuild        # Force reprocess all source files
python run.py --reset          # Clear previous run state, start fresh
```

You can also run individual steps manually:

```bash
python preprocess.py
python generate.py
python add_images.py
python filter.py
python seo_optimization.py
python category/category.py
```

---

## Project Structure

```
new_blog_generator/
│
├── run.py                      # Pipeline orchestrator — runs all 6 steps
├── preprocess.py               # Step 1 entry point
├── generate.py                 # Step 2 entry point
├── add_images.py               # Step 2b — sequential image fetching
├── speed.py                    # Step 2b alt — parallel image fetching (4 workers)
├── filter.py                   # Step 4 — split by image presence
├── seo_optimization.py         # Step 5 — SEO post-processing
├── reset.py                    # Utility: clear progress and output files
├── merge_images.py             # Utility: manual image merge
├── retry_images.py             # Utility: re-fetch missing images
│
├── keyword_extractor.py        # Priority-based keyword scorer
├── keyword_manager.py          # CLI tool to edit keyword_config.json
│
├── config.json                 # All runtime settings
├── prompts.json                # AI prompt templates
├── keyword_config.json         # Keyword profiles for image search
├── requirements.txt            # Python dependencies
├── .env                        # API keys (not committed)
│
├── src/                        # Core library modules
│   ├── generator.py            # Prompt building, API calls, response parsing
│   ├── preprocessor.py         # Queue building logic
│   ├── budget.py               # API call/cost tracking
│   ├── checkpoint.py           # Progress save/load
│   ├── logger.py               # Standardized terminal output
│   ├── output.py               # JSONL writing and finalization
│   ├── pexels_key_rotator.py   # Pexels API key rotation
│   ├── constants.py            # Shared stop words and noise word lists
│   └── providers/
│       ├── base.py             # Abstract provider interface
│       └── gemini.py           # Gemini provider implementation
│
├── category/
│   ├── category.py             # Classification + field renaming
│   └── blogs_categories.json   # 33 categories with IDs and slugs
│
└── data/                       # Runtime state (auto-created)
    ├── queue.json              # Preprocessed blogs awaiting generation
    ├── progress.json           # Checkpoint (last completed index)
    ├── images.json             # original_index → image URL map
    ├── images.json.wip         # Working file during image fetching
    ├── processed_sources.json  # Which input files have been preprocessed
    ├── pexels_rotation.json    # Pexels API key state
    └── skipped.log             # Blogs that failed with reasons
```

---

## Configuration

All behavior is controlled by `config.json`. The most important settings:

### AI Provider Settings (`gemini` block)

| Key | Default | Description |
|---|---|---|
| `model` | `gemini-2.5-flash-lite` | Gemini model to use |
| `max_output_tokens` | `8192` | Hard cap on response size |
| `max_word_count_cap` | `1200` | Max words in generated content |
| `temperature` | `0.7` | Creativity (0 = deterministic, 1 = creative) |
| `use_batch` | `false` | Use Batch API (50% cheaper, ~2× slower) |
| `batch_size` | `50` | Items per batch submission |
| `concurrent_workers` | `5` | Parallel workers for individual mode |
| `paid_tier.max_requests` | `6000` | Hard limit on API calls for this run |

### File Paths

| Key | Description |
|---|---|
| `input_file` | Folder (or single file) of raw blog JSON to process |
| `output_file` | Where generated blogs are written |
| `no_image_file` | Blogs without featured images after filter step |
| `classified_file` | Final output after category classification |
| `queue_file` | Internal queue (auto-managed) |
| `progress_file` | Checkpoint file (auto-managed) |
| `images_file` | Image URL map (auto-managed) |

### Image Fetching

| Key | Default | Description |
|---|---|---|
| `skip_images` | `false` | Disable image fetching entirely |
| `image_mode` | `sequential` | `"sequential"` (add_images.py) or `"parallel"` (speed.py) |
| `image_size` | `large` | Pexels size: `original`, `large2x`, `large`, `medium`, `small` |
| `pexels_api_key_1..4` | `""` | Up to 4 Pexels API keys |
| `pexels_key_slot_limit` | `200` | API calls per key before rotation |
| `use_keyword_extractor` | `true` | Use priority-based keyword extraction for image queries |
| `use_ai_image_queries` | `true` | Let Gemini suggest image search queries |

### Preprocessing Filters

| Key | Default | Description |
|---|---|---|
| `min_word_count` | `150` | Discard source blogs shorter than this |
| `dedup_similarity_threshold` | `0.6` | Similarity score (0–1) above which a blog is a duplicate |
| `source_snippet_length` | `500` | Characters of source content sent to AI as context |

---

## Components

### Step 1: Preprocess (`preprocess.py`, `src/preprocessor.py`)

Reads all raw JSON files from `input_file`, applies filters, and writes `queue.json`.

**What it does:**
- Strips HTML tags from source content
- Counts words to filter out short blogs (< `min_word_count`)
- Detects content type (article, listicle, guide, interview, etc.)
- Extracts top 8 keywords locally (no API needed)
- Checks that title and excerpt are present
- Deduplicates using title + excerpt similarity scoring
- Tracks which source files have been processed (`processed_sources.json`) so re-runs only add new files

**Incremental behavior:** On a re-run, only new source files are processed. Use `--rebuild` to force reprocess all files.

**Outputs per queue entry:**
```
original_index, title, excerpt, category, slug, word_count,
content_type, keywords, source_snippet, generation_mode,
target_word_count, token_limit
```

---

### Step 2: Generate (`generate.py`, `src/generator.py`, `src/providers/gemini.py`)

Reads `queue.json` and calls the Gemini API to rewrite each blog.

**Two generation modes:**

| Mode | Trigger | Behavior |
|---|---|---|
| `rewrite` | Source content exists | Uses source title + excerpt + snippet as context |
| `generate` | No source content | Writes original blog from topic alone |

**Individual vs Batch API:**

| Mode | Speed | Cost | Config |
|---|---|---|---|
| Individual | Fast (5 parallel workers) | Full price | `use_batch: false` |
| Batch | ~2× slower | 50% discount | `use_batch: true` |

**Retry logic:** Each blog gets 3 attempts. On parse failure (bad JSON), it retries with a repair prompt. On HTTP 429, it waits 60 seconds.

**Checkpoint/resume:** Progress is saved to `progress.json` every ~10 blogs. A crash or interruption resumes from the last saved position with no wasted API calls.

**Working file format:** During generation, blogs are appended one-at-a-time to a `.wip` JSONL file (one JSON object per line). On completion, it is converted to a proper JSON array in `output.json`. This means a crash never corrupts the output file.

---

### Step 2b: Add Images (`add_images.py` or `speed.py`)

Fetches a featured image for each blog from Pexels. Runs in parallel with Step 2.

**Image search query priority:**
1. Slug — cleanest, most specific signal
2. Extracted keywords from title
3. Category name (fallback for abstract topics)
4. Retry with broader/simpler query if first attempt returns nothing

**Key rotation:** Distributes Pexels API calls across up to 4 keys. Rotates after each key hits `pexels_key_slot_limit` (default 200). State is persisted to `pexels_rotation.json` across runs.

**Deduplication:** Tracks used image URLs so the same image is never used twice.

**Sequential vs Parallel modes** (set `image_mode` in config.json):

| Mode | Script | Behavior |
|---|---|---|
| `sequential` | `add_images.py` | One request at a time, single key rotator |
| `parallel` | `speed.py` | 4 worker threads, one per API key |

---

### Step 3: Merge Images (`run.py` → `merge_images()`)

Joins `images.json` (original_index → URL map) into `output.json` by matching `original_index`. Only fills in `featuredImage` if the field is currently empty.

---

### Step 4: Filter (`filter.py`)

Reads `output.json`, splits into:
- Blogs **with** `featuredImage` — stays in `output.json`
- Blogs **without** `featuredImage` — written to `no_image_file`

---

### Step 5: SEO Optimization (`seo_optimization.py`)

Applies 5 fixes to every blog in `output.json`. No API calls — entirely local processing.

**Fix 1 — HTML Structure:** Converts flat `<br>` / markdown content to properly nested HTML with `<h2>`, `<h3>`, `<p>`, `<ul>`, `<li>` tags.

**Fix 2 — AI Phrase Removal:** Replaces 150+ overused LLM-generated phrases. Examples:
- "landscape" → "market"
- "robust" → "strong"
- "delve into" → "explore"
- "it is worth noting that" → (removed)
- "in conclusion" → (removed)

**Fix 3 — Alt Text:** Replaces generic `alt="Related illustration"` with descriptive text derived from the blog slug. For example, slug `how-to-buy-used-cars` → `alt="How To Buy Used Cars"`.

**Fix 4 — Cross-Linking:** Compares every blog pair using keyword overlap scoring (O(n²)). Adds a "Related Articles" section to each blog linking to the 2 most similar others.

**Fix 5 — Long Paragraph Splitting:** Breaks paragraphs longer than 800 characters at sentence boundaries to improve readability.

---

### Step 6: Categorize (`category/category.py`)

Classifies each blog into one of 33 predefined categories and renames fields to the final API format.

**Classification algorithm (rule-based, priority-ordered):**

1. Detect vehicle type from title keywords:
   - Scooty: activa, jupiter, ather, ola, etc.
   - Bike: pulsar, enfield, ktm, r15, etc.
   - EV: electric, ev, battery, charging, etc.
   - Car: (default if no other vehicle type matches)

2. Detect content type from title keywords:
   - Insurance, loan, rules/regulation
   - Used, buying, selling, ownership, care
   - Comparison, best-list, review
   - Launch/new, news

3. Combine vehicle + content type → category slug

4. Look up slug in `blogs_categories.json` to get `CategoryId`

**Hard constraint:** Only slugs present in `blogs_categories.json` can be assigned. If the classifier attempts to assign an unknown slug, startup validation (`validate_slugs()`) catches it and exits with an error.

**Field renaming (final API format):**

| Internal field | Output field |
|---|---|
| (category lookup) | `CategoryId` |
| `title` | `Title` |
| `slug` | `ShortDescription` |
| `featuredImage` | `Image` |
| `metaTitle` | `MetaTitle` |
| `metaDescription` | `MetaDescription` |
| `excerpt` | `MetaKeywords` |
| `content` | `Content` |

---

### Prompts (`prompts.json`)

Three prompt templates, selected by `active_prompt` in config.json:

| Template | Use case |
|---|---|
| `default` | Rewrite an existing blog with source context |
| `metadata_only` | Generate a blog with no source content |
| `custom_instructions` | E-E-A-T compliance writing style rules |

All templates include:
- Banned phrase lists (AI filler words to avoid)
- Keyword optimization rules (use target keywords naturally)
- Required output JSON structure
- E-E-A-T writing principles (Experience, Expertise, Authoritativeness, Trustworthiness)

---

### Keyword Extraction (`keyword_extractor.py`, `keyword_config.json`)

A priority-based scorer that extracts the most useful keywords for image search. It avoids generic words by assigning weights:

| Type | Weight | Examples |
|---|---|---|
| Subjects | 4× | car, bike, scooty, vehicle |
| Brands | 2× | honda, suzuki, yamaha |
| Modifiers | 1.5× | electric, new, used |
| Contexts | 1× | insurance, loan, review |

Profiles in `keyword_config.json` define which words belong to which category. The default profile is `automotive`.

---

### Budget Tracking (`src/budget.py`)

Tracks every API call and estimates cost in real time.

- Cost model: $0.10/M input tokens, $0.40/M output tokens (Gemini 2.5 Flash Lite)
- Estimated tokens: ~1,000 input + ~1,200 output per blog
- `can_make_call()` is checked before every API call
- Budget state is included in `progress.json` and carried across resumed runs
- When budget is exhausted, the pipeline stops gracefully and saves progress

---

## Data Flow

```
input_file/
  └── *.json (raw blogs)
           │
           ▼ preprocess.py
data/queue.json
  │         │
  │         ▼ generate.py
  │    output.json.wip (JSONL)
  │         │ (finalize)
  │         ▼
  │    output.json
  │
  └──────────────────────────────────────────────
                                                  │
                                                  ▼ add_images.py
                                             data/images.json
                                                  │
                                        ──────────┘
                                       │
                                       ▼ merge (in run.py)
                                  output.json (with featuredImage)
                                       │
                                       ▼ filter.py
                          ┌────────────┴─────────────┐
                          │                           │
                     output.json                no_image_file
                   (with images)              (without images)
                          │
                          ▼ seo_optimization.py
                     output.json (SEO-fixed)
                          │
                          ▼ category/category.py
                    classified_file
                  (final publish-ready)
```

---

## Output Format

The final `classified_file` (e.g., `classified.json`) is a JSON array:

```json
[
  {
    "CategoryId": "64a1b2c3d4e5f6a7b8c9d0e1",
    "Title": "Best Electric Scooters in India 2025",
    "ShortDescription": "best-electric-scooters-india-2025",
    "Image": "https://images.pexels.com/photos/12345/photo.jpeg?auto=compress&cs=tinysrgb&w=1280",
    "MetaTitle": "Best Electric Scooters in India 2025 | Top Picks",
    "MetaDescription": "Looking for the best electric scooters in India? Here are our top picks for 2025 with price, range, and specs.",
    "MetaKeywords": "A roundup of the top electric scooters available in India in 2025, with detailed comparisons.",
    "Content": "<h2>Top Electric Scooters in India</h2><p>The electric scooter market in...</p>..."
  },
  ...
]
```

---

## Key Design Decisions

### Why JSONL during generation?
Appending one line to a text file is O(1) and safe. Writing a JSON array requires reading the whole file, adding an element, and rewriting it — which is O(n) and can corrupt the file on crash. The `.wip` JSONL file is converted to a JSON array only when generation is fully complete.

### Why atomic writes?
Every file write uses a temp file + `os.replace()`. This is an atomic operation on all modern OSes — the file either fully replaces or the old version is left intact. No half-written files.

### Why rule-based classification instead of Gemini?
- Deterministic and auditable — same input always gives same output
- Zero API cost — no extra calls
- Validated at startup — `validate_slugs()` catches missing categories before any work is done
- The 33-category taxonomy is narrow enough that rules outperform a general-purpose LLM

### Why parallel generation + image fetching?
Both are I/O-bound (waiting on external APIs). Running them in parallel cuts total wall-clock time roughly in half. The two processes are fully independent — they don't share state — so there are no race conditions.

### Why 4 Pexels API keys?
The free tier is limited to ~200 requests per hour per key. With 4 keys, up to ~800 images can be fetched per hour. The `PexelsKeyRotator` distributes load evenly and persists state across runs.

---

## Strengths

- **Fully resumable.** A crash, power cut, or API outage at any point loses at most ~10 blogs of work. The pipeline resumes exactly from where it left off.

- **Cost-controlled.** `max_requests` in config acts as a hard budget cap. The pipeline stops gracefully and saves progress when the limit is reached.

- **Crash-safe output.** JSONL + atomic writes mean no output file is ever corrupted by an interrupted write.

- **Scalable.** Parallel execution (5 concurrent Gemini workers + 4 image fetch workers) makes the pipeline fast at scale. Tested at 5,000+ blogs.

- **Zero-cost SEO pass.** The 5-fix SEO optimization step runs locally with no API calls. It consistently improves all blogs without additional cost.

- **Modular steps.** Each step is an independent script that can be run, inspected, or rerun in isolation. A failure in Step 5 does not require regenerating content.

- **Validated categories.** `validate_slugs()` at startup catches any classifier → category mismatch before processing begins, not mid-run.

- **Configurable image strategy.** Switch between sequential and parallel image fetching with one config value.

---

## Limitations

- **English-only.** The keyword extractor, stop word lists, SEO phrase replacements, and prompts are all in English. Non-English content would need separate profiles and prompt translations.

- **Automotive domain-specific.** The classifier, keyword profiles, and prompt examples are tuned for car/bike/scooty content. Adapting to a different domain requires rewriting `category/category.py` rules, `blogs_categories.json`, and the keyword profiles.

- **Gemini-only AI provider.** The provider abstraction (`src/providers/base.py`) is designed to be swappable, but only Gemini is implemented. Adding another provider (e.g., OpenAI) requires implementing the `BaseProvider` interface.

- **No content validation.** The pipeline checks that the AI returned valid JSON and a minimum length, but does not verify factual accuracy, check for hallucinations, or validate that the content matches the original topic.

- **Cross-linking is O(n²).** The SEO cross-linking step compares every blog pair, which works fine up to a few thousand blogs but will slow down significantly for very large batches (10,000+).

- **Image search is best-effort.** If no relevant Pexels image is found for a blog after retries, the blog gets no image and goes into `no_image_file`. There is no fallback to a placeholder or secondary image source (Pixabay integration exists in `retry_images.py` but is not in the main pipeline).

- **Batch API mode is slow.** The Gemini Batch API has asynchronous processing with no guaranteed time — batches can sit for hours. Use individual mode for time-sensitive runs.

- **Pexels API rate limits.** The Pexels free tier enforces hourly quotas. With 4 keys at 200 req/hour each, the maximum image fetch rate is ~800/hour. Large runs may require waiting for key quota resets.

- **No web interface.** The pipeline is command-line only. Monitoring progress requires watching terminal output or reading `progress.json` manually.
