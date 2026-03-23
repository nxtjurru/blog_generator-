# Setup Walkthrough

Step-by-step guide to set up and run the blog generator on a new machine.

---

## Prerequisites

- **Python 3.10 or newer** — [python.org/downloads](https://www.python.org/downloads/)
- **Git** — to clone the project (or download the ZIP)
- **API keys** (see Step 3):
  - Google Gemini API key (required)
  - Pexels API key(s) — up to 4 (required for image fetching)

---

## Step 1: Get the Code

Clone or copy the project folder to your machine.

If using Git:
```bash
git clone <repository-url>
cd new_blog_generator
```

If copying manually, just navigate into the folder:
```bash
cd path/to/new_blog_generator
```

---

## Step 2: Install Dependencies

```bash
pip install -r requirements.txt
```

This installs:
- `google-genai` — Gemini API SDK
- `beautifulsoup4` + `lxml` — HTML parsing
- `markdown` — content format conversion
- `requests` — HTTP client for Pexels API
- `python-dotenv` — loads API keys from `.env`

If you have multiple Python versions, use:
```bash
python -m pip install -r requirements.txt
```

---

## Step 3: Set Up API Keys

Create a file named `.env` in the project root (next to `config.json`):

```
GEMINI_API_KEY=your_gemini_key_here
PEXELS_API_KEY_1=your_pexels_key_here
PEXELS_API_KEY_2=your_second_pexels_key_here
PEXELS_API_KEY_3=your_third_pexels_key_here
PEXELS_API_KEY_4=your_fourth_pexels_key_here
```

**Notes:**
- You need at least one Pexels key. Providing up to 4 keys increases how many images you can fetch per hour (each key allows ~200 requests/hour).
- If you only have 1 Pexels key, leave `PEXELS_API_KEY_2`, `_3`, and `_4` empty or remove those lines.
- The `.env` file is listed in `.gitignore` — it will not be committed.

**Where to get keys:**
- Gemini API: [aistudio.google.com](https://aistudio.google.com) → Get API key
- Pexels API: [pexels.com/api](https://www.pexels.com/api/) → Your Email → API Key

---

## Step 4: Configure Paths

Open `config.json` and update the file paths to match your machine.

The paths that need to match real locations on your system:

```json
{
  "input_file": "C:\\path\\to\\your\\input_blogs",
  "output_file": "C:\\path\\to\\output\\output.json",
  "no_image_file": "C:\\path\\to\\output\\no_image.json",
  "classified_file": "C:\\path\\to\\output\\classified.json",
  "discarded_short_file": "C:\\path\\to\\output\\too_short.json",
  "discarded_duplicates_file": "C:\\path\\to\\output\\duplicate.json"
}
```

**Rules:**
- `input_file` can be a **folder** (all `.json` files inside will be processed) or a **single file**
- All other paths are output destinations — the folders must exist before running
- On Windows, use double backslashes: `C:\\folder\\file.json`
- On Linux/Mac, use forward slashes: `/home/user/folder/file.json`

**Example for a fresh setup on Windows:**

1. Create your output folders:
   ```
   C:\blog_output\output_json\
   C:\blog_output\no_image_json\
   C:\blog_output\classified_json\
   ```

2. Update `config.json`:
   ```json
   "input_file": "C:\\blog_input",
   "output_file": "C:\\blog_output\\output_json\\output.json",
   "no_image_file": "C:\\blog_output\\no_image_json\\no_image.json",
   "classified_file": "C:\\blog_output\\classified_json\\classified.json",
   "discarded_short_file": "C:\\blog_output\\too_short.json",
   "discarded_duplicates_file": "C:\\blog_output\\duplicate.json"
   ```

The paths under `data/` (`queue_file`, `progress_file`, etc.) already point to the `data/` folder inside the project and do not need changing.

---

## Step 5: Prepare Input Data

The `input_file` folder should contain JSON files. Each file should be a JSON array of blog objects.

**Minimum required fields per blog:**
```json
[
  {
    "title": "How to Buy a Used Car in India",
    "excerpt": "A complete guide to buying a used car without getting cheated.",
    "content": "<p>Buying a used car can be tricky...</p>",
    "slug": "how-to-buy-used-car-india",
    "category": "used-cars"
  }
]
```

**Optional but recommended fields:**
- `featuredImage` — if already has an image URL, image fetching will skip it
- `metaTitle` — existing SEO title (will be rewritten anyway)
- `metaDescription` — existing meta description

**Blogs that will be skipped:**
- Word count below `min_word_count` (default: 150 words) — logged to `too_short.json`
- Blogs with title + excerpt too similar to another blog (duplicate) — logged to `duplicate.json`
- Blogs with no title or no excerpt

You can put all your blogs in one large JSON file, or split them across multiple files in the folder. Both work.

---

## Step 6: Adjust Key Settings (Optional)

Before your first run, review these settings in `config.json`:

### Limit how many blogs to generate
```json
"gemini": {
  "paid_tier": {
    "max_requests": 100
  }
}
```
Set this to a small number (e.g., `10`) for a test run. Increase it for full runs. This prevents unexpected API charges.

### Choose individual or batch mode
```json
"use_batch": false
```
- `false` = individual mode: faster, full price
- `true` = batch mode: ~2× slower, 50% cheaper

For a first test, use `false` (individual mode) so you see results immediately.

### Choose sequential or parallel image fetching
```json
"image_mode": "sequential"
```
- `"sequential"` = one image at a time (safer, default)
- `"parallel"` = 4 simultaneous fetches (faster for large runs)

### Skip images entirely
```json
"skip_images": false
```
Set to `true` if you do not have a Pexels key or want to skip images for now.

---

## Step 7: Verify the Setup

Run a dry-run to confirm everything is connected without spending API credits:

```bash
python run.py --dry-run
```

Expected output:
```
============================================================
  STEP: Preprocessing
  Command: python preprocess.py
============================================================

  ✓ Preprocessing completed successfully

============================================================
  STEP: Generation
  Command: python generate.py --dry-run
============================================================
  ...
  [DRY RUN] Would generate: How to Buy a Used Car in India
  ...
  ✓ Generation completed successfully
```

If preprocessing finds no blogs, check that:
- Your `input_file` path exists and contains `.json` files
- The JSON files are valid (use a JSON validator if unsure)

---

## Step 8: Run a Small Test

Before running the full dataset, test with a small limit:

1. Set `max_requests` to `10` in `config.json`
2. Run the pipeline:
   ```bash
   python run.py
   ```
3. Check the output at your `classified_file` path

If 10 blogs are generated and the output file looks correct, you're ready to scale up.

To reset and run again cleanly:
```bash
python run.py --reset
```
The `--reset` flag clears `progress.json` and `output.json` so the pipeline starts from scratch.

---

## Step 9: Full Run

Set `max_requests` back to your desired limit (e.g., `6000`), then:

```bash
python run.py
```

The pipeline will:
1. Preprocess all blogs in `input_file`
2. Generate content + fetch images (in parallel)
3. Merge images into the output
4. Filter into with-image / without-image files
5. Fix SEO issues
6. Classify and rename fields

Watch the terminal for progress. Blue `[BLOG]` lines are generation output; green `[IMG]` lines are image fetching.

---

## Resuming After Interruption

If the pipeline is interrupted (Ctrl+C, crash, power cut), just run it again:

```bash
python run.py
```

It automatically resumes from the last saved checkpoint in `data/progress.json`. No work is duplicated.

---

## Common Issues

### "No module named 'google.genai'"
Run `pip install -r requirements.txt` — a dependency is missing.

### "API key not found" or authentication error
Check that your `.env` file exists in the project root and the key names match exactly:
```
GEMINI_API_KEY=...
PEXELS_API_KEY_1=...
```

### "input_file does not exist" or "No blogs found"
- Confirm the path in `config.json` is correct
- Confirm the folder contains `.json` files
- On Windows, double-check double backslashes: `C:\\folder\\subfolder`

### Output folder not found
Create the output directories before running. The pipeline does not create parent directories automatically (only the immediate parent of `classified_file` is auto-created).

### All blogs are being skipped as duplicates
Lower the `dedup_similarity_threshold` in `config.json` (default is `0.6`). A value of `0.9` is much stricter and will keep more blogs.

### Generated content is too short
Increase `max_word_count_cap` in the `gemini` block (default: `1200`). Also check `target_word_count` in queue entries — very short source blogs produce short targets.

### Pexels API returning no results
- Check your Pexels API key in `.env`
- The free tier resets hourly — if you've hit 200 requests on all keys, wait an hour
- Try setting `use_keyword_extractor: true` and `use_ai_image_queries: true` for better search queries

### Pipeline stops early with "Budget exhausted"
Increase `max_requests` in `config.json` and re-run. Progress is saved, so it will continue from where it stopped.

---

## File Reference

| File | What to do with it |
|---|---|
| `config.json` | Edit to configure all settings |
| `.env` | Add your API keys here (create it manually) |
| `prompts.json` | Edit AI prompt templates (advanced) |
| `keyword_config.json` | Edit keyword profiles for image search (advanced) |
| `category/blogs_categories.json` | Category definitions — do not change unless adding new categories |
| `data/progress.json` | Delete to force a fresh start (or use `--reset`) |
| `data/queue.json` | Generated automatically — do not edit manually |
| `data/skipped.log` | Check this to see which blogs failed and why |

---

## Advanced: Adding New Categories

To add a new category:

1. Add the category to `category/blogs_categories.json`:
   ```json
   {
     "_id": { "$oid": "your-mongodb-id-here" },
     "name": "New Category Name",
     "slug": "new-category-slug"
   }
   ```

2. Add the slug to the `REQUIRED_SLUGS` set in `category/category.py`

3. Add classification rules in `category/category.py` so blogs are routed to the new slug

The pipeline will validate at startup that all slugs used in the classifier exist in `blogs_categories.json` — if you add a slug to the classifier but forget to add it to the JSON file, it will print an error and exit before processing any blogs.

---

## Advanced: Switching AI Providers

The provider system is designed to be swappable. To add a new provider (e.g., OpenAI):

1. Create `src/providers/openai.py` implementing the `BaseProvider` interface from `src/providers/base.py`
2. Register it in `src/providers/__init__.py`
3. Change `"provider": "gemini"` to `"provider": "openai"` in `config.json`
4. Add the new provider's config block (API key, model, etc.) to `config.json`

---

## Quick Command Reference

```bash
# Full run
python run.py

# Full run, skip images
python run.py --skip-images

# Preview without API calls
python run.py --dry-run

# Force reprocess all source files
python run.py --rebuild

# Clear progress and restart
python run.py --reset

# Run individual steps
python preprocess.py
python generate.py
python add_images.py
python filter.py
python seo_optimization.py
python category/category.py

# Re-fetch missing images
python retry_images.py

# Clear all progress manually
python reset.py
```
