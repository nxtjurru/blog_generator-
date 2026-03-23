# Image Generation Improvements — Analysis & Proposed Changes

## Current Problems

After auditing all image-related code ([add_images.py](file:///c:/new_blog_generator/add_images.py), [prompts.json](file:///c:/new_blog_generator/prompts.json), [config.json](file:///c:/new_blog_generator/config.json), [run.py](file:///c:/new_blog_generator/run.py)), here are the root causes of random/inaccurate images:

### 🔴 Critical Issues

| # | Issue | Impact |
|---|-------|--------|
| 1 | **`image_search_prompt` is defined but NEVER USED**. [prompts.json](file:///c:/new_blog_generator/prompts.json) has a detailed prompt for building image queries, but [add_images.py](file:///c:/new_blog_generator/add_images.py) never reads it — it uses hardcoded keyword extraction rules instead. | The carefully crafted prompt is dead code |
| 2 | **No context-aware query building**. The slug-based approach produces queries like `"Challan"` or `"Mahindra Thar"` — too generic for Pexels to return relevant blog banner images. | Generic stock photos that don't match the blog's angle |
| 3 | **Broad fallback is too aggressive**. When slug/title extraction fails, line 451 falls back to the first 3 raw title words (e.g. `"Top 10 Best"`) — which are pure noise. | Completely random images on fallback |
| 4 | **Hardcoded absolute fallback** `"car automobile road"` (line 333) means any blog that doesn't match patterns gets a generic car photo. | One-size-fits-all for all failures |
| 5 | **Category scene map is too small** (only 7 entries at line 173). Any category not in the map falls through to the raw-keywords or absolute fallback. | Many categories get random images |

### 🟡 Secondary Issues

| # | Issue | Impact |
|---|-------|--------|
| 6 | No visual verification of results — images are blindly accepted by URL | Can't catch irrelevant results |
| 7 | No image alt-text / caption for SEO | Missed SEO value |
| 8 | Only Pexels as source — limited stock photo library | Some topics have poor coverage on Pexels |

---

## Proposed Changes

### 1. Use Gemini to Build Smart Search Queries (Highest Impact)

#### [MODIFY] [add_images.py](file:///c:/new_blog_generator/add_images.py)

Add a new function `build_ai_search_query()` that sends blog context (title, slug, category, meta description, excerpt) to Gemini with the existing `image_search_prompt` from [prompts.json](file:///c:/new_blog_generator/prompts.json), and receives a 2-4 word optimized Pexels search query.

- Load `image_search_prompt` from [prompts.json](file:///c:/new_blog_generator/prompts.json) at startup
- For each queue entry, format the prompt with the entry's fields (title, slug, meta_title, meta_description, category)
- Call Gemini API (same model from config) with the prompt
- Parse the returned query string
- Fall back to current [build_search_query()](file:///c:/new_blog_generator/add_images.py#263-334) if the API call fails
- Add a config flag `use_ai_image_queries: true` to toggle this on/off

> [!IMPORTANT]
> This will add **1 Gemini API call per blog** for image search queries. At the lite model tier this is inexpensive but does add to the API budget. Should I proceed with this approach, or would you prefer to keep it purely rule-based?

### 2. Improve the Rule-Based Query Builder (Free, No API Cost)

#### [MODIFY] [add_images.py](file:///c:/new_blog_generator/add_images.py)

These improvements work regardless of whether AI queries are enabled:

- **Expand `CATEGORY_SCENES`** from 7 entries to ~20+, covering all categories in your dataset (car insurance, ownership, financing, comparison, etc.)
- **Fix the broad fallback** (line 451): Instead of `" ".join(title.split()[:3])`, extract subject words after noise filtering
- **Make absolute fallback category-aware**: Instead of `"car automobile road"`, derive it from the category or use a broader scene query
- **Add "car" or "SUV" postfix**: When the query is just a brand/model name (e.g. `"Hyundai Creta"`), append `"car"` or `"SUV"` to help Pexels understand it's a vehicle

### 3. Multi-Query Strategy with Scoring

#### [MODIFY] [add_images.py](file:///c:/new_blog_generator/add_images.py)

Instead of trying one query and falling back to raw title words:

- Try 2-3 query variations (e.g. slug-based, title-based, category scene)
- For each query, fetch results from Pexels
- Score results by relevance: aspect ratio (current), photo relevance (query words in alt text), and photo quality (photographer verified badge)
- Pick the best scoring result across all queries

> [!WARNING]
> This triples the Pexels API calls per blog (3 queries × 1 request each). With 4s rate limiting, this adds ~8s per blog. For 50 blogs, that's ~7 extra minutes. Worth it for better accuracy?

### 4. Add Unsplash as Fallback Source

#### [MODIFY] [add_images.py](file:///c:/new_blog_generator/add_images.py)

Add Unsplash API as a secondary image source when Pexels returns nothing relevant:

- Add `unsplash_api_key` to [config.json](file:///c:/new_blog_generator/config.json)
- After Pexels fails all fallbacks, try the same query on Unsplash
- Same deduplication and aspect-ratio scoring logic

### 5. Generate `alt_text` for SEO

#### [MODIFY] [add_images.py](file:///c:/new_blog_generator/add_images.py)

- For each fetched image, generate a descriptive alt-text from the blog title/category
- Save `image_alt_text` alongside `featuredImage` in the output

---

## Recommended Implementation Order

| Priority | Change | Cost | Impact |
|----------|--------|------|--------|
| **P0** | #2 — Fix rule-based query builder | Free | Medium |
| **P1** | #1 — AI-powered queries via Gemini | ~$0.001/blog | **High** |
| **P2** | #3 — Multi-query scoring | 3× Pexels calls | Medium |
| **P3** | #5 — Alt-text generation | Free | Low (SEO) |
| **P4** | #4 — Unsplash fallback | Needs API key | Low |

## Verification Plan

### Dry Run Test
```bash
python add_images.py --dry-run
```
Compare search queries before and after changes — the queries should be more specific and context-aware.

### Visual Spot Check
Run the pipeline for 5-10 blogs and manually verify the featured images match the blog content.
