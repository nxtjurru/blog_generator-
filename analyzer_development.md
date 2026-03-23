# Dataset Analyzer — Development Plan

## What This Program Does

Analyzes a new blog dataset before preprocessing and suggests/applies updates to
`keyword_config.json` and `src/constants.py`. Reduces manual keyword config work
from 30-60 minutes per dataset to ~5 minutes of reviewing suggestions.

Runs standalone — completely separate from the main pipeline. Does not modify
`preprocess.py`, `generate.py`, `add_images.py`, or any existing pipeline files.

---

## File

**New file:** `analyze_dataset.py`
**Uses existing:** `keyword_manager.py` functions (`add_words`, `save_config`, `load_config`)
**Updates:** `keyword_config.json`, `src/constants.py`

No other files touched.

---

## Modes

```
python analyze_dataset.py --analyze                        → scan dataset, print report, auto-apply high-confidence noise
python analyze_dataset.py --add-brands hero bajaj tvs      → add words to brands list
python analyze_dataset.py --add-noise india delhi great    → add words to noise + IMAGE_NOISE_WORDS
python analyze_dataset.py --add-subjects scooter scooty   → add words to subjects list
python analyze_dataset.py --review                         → re-print last report without re-scanning
python analyze_dataset.py --status                         → show current keyword_config.json word counts
```

---

## Detection Logic

### Tier 1 — Auto-Apply (No Human Review Needed)

Applied immediately when `--analyze` runs. These are provably correct for any dataset.

**Years**
- Pattern: 4-digit tokens matching `20[0-9]{2}` or `19[0-9]{2}`
- Action: auto-add to noise in active profile + IMAGE_NOISE_WORDS

**Price and metric words**
- Fixed list checked against all tokens: `lakh`, `crore`, `rs`, `bhp`, `kmpl`,
  `cc`, `nm`, `ps`, `kw`, `kwh`, `km`, `mn`, `bn`, `percent`
- Action: auto-add to noise in active profile + IMAGE_NOISE_WORDS

**Action verb patterns**
- Words ending in `-ing`, `-es`, `-ed`, `-tion` appearing in >10% of titles
- Exception: protected words list is checked first (e.g. `driving` is protected)
- Examples caught: `launches`, `unveils`, `reveals`, `considers`, `implements`
- Action: auto-add to noise in active profile + IMAGE_NOISE_WORDS

**Predefined geographic noise**
- Hardcoded list of Indian cities and countries that are never useful for Pexels:
  `india`, `delhi`, `mumbai`, `bangalore`, `bengaluru`, `pune`, `chennai`,
  `hyderabad`, `kolkata`, `china`, `global`, `worldwide`, `europe`, `usa`
- Checked against all tokens in dataset
- Action: auto-add to noise only if word appears at least once in dataset

---

### Tier 2 — Flagged for Manual Review

Printed in the report. Never auto-applied.

**Possible brands**
- Tokens that are capitalized in source titles (proper nouns)
- Appear in 2–15% of titles
- Not already in any category in the active profile
- Not in the protected words list
- Sorted by frequency descending

**High-frequency unknowns**
- Tokens appearing in >20% of titles
- Not in any category in active profile
- Not in protected words list
- Not already caught by Tier 1
- These are likely noise but require human confirmation
  (e.g. `new`, `great`, `latest`, `official`)

---

### Protected Words List

Words that are NEVER suggested as noise regardless of frequency.
Lives in `analyze_dataset.py` as a module-level constant.

```python
PROTECTED_WORDS = {
    # Core vehicle types — high frequency is expected in automotive content
    'car', 'cars', 'suv', 'suvs', 'bike', 'bikes', 'motorcycle', 'motorcycles',
    'vehicle', 'vehicles', 'truck', 'trucks', 'van', 'bus', 'scooter',
    'sedan', 'hatchback', 'crossover', 'coupe', 'convertible',
    # EV terms
    'electric', 'ev', 'hybrid', 'battery', 'charging',
    # Driving context
    'drive', 'driving', 'road', 'highway', 'speed', 'engine',
    # Add more when switching to a new niche
}
```

When you onboard a new niche (e.g. real estate), add that niche's core terms here
before running `--analyze`.

---

## Report Format

```
====================================================
  DATASET ANALYZER
  File: carandbike_2023_2026_part_01.json
  Blogs scanned: 365
  Unique title tokens: 1,842
====================================================

AUTO-APPLIED TO NOISE
  Years:    2022, 2023, 2024
  Metrics:  lakh, crore, bhp, kmpl, rs
  Verbs:    launches, unveiled, announces, reveals, confirms, implements
  Geo:      india, delhi, bengaluru
  Total added: 17 words

----------------------------------------------------
REVIEW REQUIRED — Possible Brands
(capitalized in titles, appear in 2-15% of titles, not in config)

  hero        → 47 titles  (12.9%)
  bajaj       → 31 titles  ( 8.5%)
  ola         → 28 titles  ( 7.7%)
  ather       → 19 titles  ( 5.2%)
  triumph     → 12 titles  ( 3.3%)
  ces         → 38 titles  (10.4%)   ← check if event or brand
  dakar       → 22 titles  ( 6.0%)   ← check if event or brand
  wrc         → 14 titles  ( 3.8%)   ← check if event or brand

  → To add as brands: python analyze_dataset.py --add-brands hero bajaj ola ather triumph
  → To add as noise:  python analyze_dataset.py --add-noise ces dakar wrc

----------------------------------------------------
REVIEW REQUIRED — High Frequency Unknowns
(appear in >20% of titles, unknown category, not auto-applied)

  new         → 198 titles (54.2%)   ← generic, likely noise
  great       → 89 titles  (24.4%)   ← likely noise
  latest      → 81 titles  (22.2%)   ← likely noise
  official    → 76 titles  (20.8%)   ← likely noise

  → To add as noise: python analyze_dataset.py --add-noise new great latest official

----------------------------------------------------
ALREADY IN CONFIG — No Action Needed
  maruti, tata, mahindra, hyundai, kia, renault, bmw, mercedes
  suv, sedan, hatchback, electric, ev, hybrid

====================================================
  SUMMARY: 17 auto-applied | 8 brands to review | 4 unknowns to review
  Config saved: keyword_config.json
  Constants updated: src/constants.py
====================================================
```

---

## Output After `--add-brands` or `--add-noise`

```
python analyze_dataset.py --add-brands hero bajaj ola ather triumph

  Added to automotive/brands: hero, bajaj, ola, ather, triumph
  Config saved: keyword_config.json
  Done.
```

```
python analyze_dataset.py --add-noise ces dakar wrc new great latest official

  Added to automotive/noise:    ces, dakar, wrc, new, great, latest, official
  Added to IMAGE_NOISE_WORDS:   ces, dakar, wrc, new, great, latest, official
  Config saved: keyword_config.json
  Constants updated: src/constants.py
  Done.
```

---

## How `src/constants.py` Gets Updated

`IMAGE_NOISE_WORDS` in `constants.py` is a Python set literal. The program reads
the file as text, finds the `IMAGE_NOISE_WORDS = STOP_WORDS | {` block, and inserts
new words alphabetically into the set. Atomic write (`.tmp` → `os.replace()`) same
as the rest of the project.

This is the only part with mild risk — editing a Python file as text. Mitigation:
- Only modifies the `IMAGE_NOISE_WORDS` block, nothing else
- Validates the file can be imported after writing
- If validation fails, restores the original file from the `.tmp` backup

---

## Functions

| Function | What it does |
|---|---|
| `scan_dataset(input_path)` | Reads all JSON files, collects title tokens with frequency counts |
| `detect_tier1(tokens, existing_noise)` | Finds years, metrics, verb patterns, geo words |
| `detect_brands(tokens, existing_config)` | Finds capitalized words in brand frequency range |
| `detect_unknowns(tokens, existing_config)` | Finds high-frequency uncategorized words |
| `apply_noise(words, profile)` | Calls `keyword_manager.add_words()`, updates constants.py |
| `update_constants(words)` | Edits IMAGE_NOISE_WORDS in constants.py, validates, atomic write |
| `print_report(results)` | Formats and prints the full report |
| `main()` | Parses args, routes to correct mode |

---

## What This Does NOT Do

- Does not run automatically as part of the pipeline
- Does not switch active profiles (use `keyword_manager.py use <profile>` for that)
- Does not detect subjects — subject words are stable, you add them manually
- Does not modify any pipeline file (`preprocess.py`, `generate.py`, `add_images.py`)
- Does not delete or remove existing config words — only adds

---

## Workflow Per New Dataset

```
1. Drop new dataset into input folder
2. python analyze_dataset.py --analyze
3. Read report (2 minutes)
4. python analyze_dataset.py --add-brands <confirmed brands>
5. python analyze_dataset.py --add-noise  <confirmed noise>
6. python preprocess.py
7. python run.py
```

Total overhead: ~5 minutes per new dataset.

---

## Edge Cases to Handle

- Input path is a folder (multiple JSON files) → scan all, aggregate token counts
- Active profile not found in keyword_config.json → exit with clear error
- Word already in config → skip silently, no duplicate added
- constants.py block not found (file changed) → skip constants update, warn user
- Empty dataset → print warning, exit cleanly
- Non-JSON files in input folder → skip silently
