#!/usr/bin/env python3
import os
import sys
import json
import time
import argparse
import requests
import re
from dotenv import load_dotenv
from google import genai
from google.genai import types

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

# Import category fallback from existing add_images
CATEGORY_SCENES = {
    'traffic & regulations': 'Indian traffic road cars',
    'car safety': 'car safety crash test',
    'car maintenance': 'car mechanic workshop service',
    'car buying guide': 'car showroom dealership',
    'electric vehicles': 'electric car charging station',
    'automotive': 'car road driving',
    'car reviews': 'car road test drive',
}

BODY_TYPE_SCENES = {
    "ev": "electric car charging station",
    "electric": "electric car charging station",
    "suv": "SUV road mountain",
    "hatchback": "hatchback city driving",
    "sedan": "sedan car highway",
    "bike": "motorcycle highway riding",
    "insurance": "car insurance document",
    "challan": "Indian traffic police road",
    "loan": "car loan bank document",
    "finance": "car loan bank document"
}

def resolve_path(cfg, key):
    path = cfg.get(key, "")
    if not os.path.isabs(path):
        return os.path.join(SCRIPT_DIR, path)
    return path

def build_ai_query(blog, client, model_id, prompt_template):
    if not client:
        return None
        
    prompt = prompt_template.replace("{title}", blog.get("title", ""))
    prompt = prompt.replace("{slug}", blog.get("slug", ""))
    prompt = prompt.replace("{category}", blog.get("category", ""))
    prompt = prompt.replace("{meta_title}", blog.get("metaTitle", ""))
    
    try:
        response = client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=types.GenerateContentConfig(
                temperature=0.3,
                max_output_tokens=20,
            )
        )
        return response.text
    except Exception as e:
        print(f"        [!] Gemini API error: {e}")
        return None

def parse_ai_query(raw):
    if not raw:
        return None
    clean = raw.strip().strip("'\"")
    if re.search(r'[.,:]', clean):
        return None
    words = clean.split()
    if not (2 <= len(words) <= 6):
        return None
    return clean

def get_body_type_fallback(blog):
    text = f"{blog.get('slug', '')} {blog.get('title', '')}".lower()
    tokens = re.split(r'\W+', text)
    for token in tokens:
        if token in BODY_TYPE_SCENES:
            return BODY_TYPE_SCENES[token]
    return None

def search_pexels(query, rotator, used_urls, config, page=1):
    if not query or not rotator:
        return None, False
        
    size_param = config.get("image_size", "large")
    url = "https://api.pexels.com/v1/search"
    api_key = rotator.get_current_key()
    headers = {"Authorization": api_key}
    params = {
        "query": query,
        "per_page": 30,
        "page": page
    }
    
    try:
        response = requests.get(url, headers=headers, params=params)

        rotator.record_call()
        response.raise_for_status()
        data = response.json()

        candidates = []
        target_ratio = 16 / 9
        photos = data.get("photos", [])

        for photo in photos:
            if photo.get("width", 0) < 1200:
                continue

            img_url = photo["src"].get(size_param, photo["src"]["original"])
            if img_url in used_urls:
                continue

            ratio = photo["width"] / photo["height"]
            diff = abs(ratio - target_ratio)
            res = photo["width"] * photo["height"]

            candidates.append({
                "url": img_url,
                "diff": diff,
                "resolution": res
            })

        had_results = len(photos) > 0

        if not candidates:
            return None, had_results

        candidates.sort(key=lambda x: x["diff"])
        best_diff = candidates[0]["diff"]

        ties = [x for x in candidates if x["diff"] <= best_diff + 0.05]
        ties.sort(key=lambda x: x["resolution"], reverse=True)

        return ties[0]["url"], had_results
    except requests.exceptions.RequestException as e:
        # Network error — request never reached Pexels, don't count or sleep
        print(f"        [!] Pexels network error (not counted): {e}")
        return None, False
    except Exception as e:
        print(f"        [!] Pexels error: {e}")
        return None, False

def search_pixabay(query, api_key, used_urls, config, page=1):
    if not query or not api_key:
        return None, False
        
    url = "https://pixabay.com/api/"
    params = {
        "key": api_key,
        "q": query,
        "image_type": "photo",
        "orientation": "horizontal",
        "per_page": 80,
        "page": page
    }
    
    try:
        response = requests.get(url, params=params)

        # Request reached Pixabay — respect rate limit
        time.sleep(1)

        response.raise_for_status()
        data = response.json()

        candidates = []
        target_ratio = 16 / 9
        hits = data.get("hits", [])

        for hit in hits:
            if hit.get("imageWidth", 0) < 1200:
                continue

            img_url = hit.get("largeImageURL", "")
            if not img_url or img_url in used_urls:
                continue

            ratio = hit["imageWidth"] / hit["imageHeight"]
            diff = abs(ratio - target_ratio)
            res = hit["imageWidth"] * hit["imageHeight"]

            candidates.append({
                "url": img_url,
                "diff": diff,
                "resolution": res
            })

        had_results = len(hits) > 0

        if not candidates:
            return None, had_results

        candidates.sort(key=lambda x: x["diff"])
        best_diff = candidates[0]["diff"]

        ties = [x for x in candidates if x["diff"] <= best_diff + 0.05]
        ties.sort(key=lambda x: x["resolution"], reverse=True)

        return ties[0]["url"], had_results
    except requests.exceptions.RequestException as e:
        # Network error — request never reached Pixabay, don't sleep
        print(f"        [!] Pixabay network error (not counted): {e}")
        return None, False
    except Exception as e:
        print(f"        [!] Pixabay error: {e}")
        return None, False

def search_with_fallbacks(blog, ai_query, pexels_rotator, pixabay_key, used_urls, cfg):
    # 1. Pexels page 1
    if ai_query:
        print(f"      Try 1 (Pexels AI p1): '{ai_query}'")
        url, had_results = search_pexels(ai_query, pexels_rotator, used_urls, cfg, page=1)
        if url: return url
        
        # 2. Pexels page 2
        if had_results:
            print(f"      Try 2 (Pexels AI p2): '{ai_query}'")
            url, _ = search_pexels(ai_query, pexels_rotator, used_urls, cfg, page=2)
            if url: return url
            
        # 3. Pexels short AI
        short_ai = " ".join(ai_query.split()[:2])
        if len(short_ai) >= 3:
            print(f"      Try 3 (Pexels short AI): '{short_ai}'")
            url, _ = search_pexels(short_ai, pexels_rotator, used_urls, cfg, page=1)
            if url: return url
            
    # 4. Pexels Body Type
    body_query = get_body_type_fallback(blog)
    if body_query:
        print(f"      Try 4 (Pexels BodyType): '{body_query}'")
        url, _ = search_pexels(body_query, pexels_rotator, used_urls, cfg, page=1)
        if url: return url
        
    # 5. Pexels Category
    cat = blog.get("category", "")
    cat_query = CATEGORY_SCENES.get(cat)
    if cat_query:
        print(f"      Try 5 (Pexels Category): '{cat_query}'")
        url, _ = search_pexels(cat_query, pexels_rotator, used_urls, cfg, page=1)
        if url: return url
        
    # 6. Pixabay AI page 1
    if ai_query and pixabay_key:
        print(f"      Try 6 (Pixabay AI p1): '{ai_query}'")
        url, had_results = search_pixabay(ai_query, pixabay_key, used_urls, cfg, page=1)
        if url: return url
        
        # 7. Pixabay AI page 2
        if had_results:
            print(f"      Try 7 (Pixabay AI p2): '{ai_query}'")
            url, _ = search_pixabay(ai_query, pixabay_key, used_urls, cfg, page=2)
            if url: return url
            
    return ""

def atomic_write(filepath, data):
    tmp_path = filepath + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp_path, filepath)

def main():
    parser = argparse.ArgumentParser(description="Retry image searches with AI scene translation")
    parser.add_argument("--dry-run", action="store_true", help="Print AI queries without hitting APIs")
    parser.add_argument("--no-ai", action="store_true", help="Skip Gemini, rule-based fallback only")
    args = parser.parse_args()
    
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))
    
    # 1. Load config & prompts
    config_path = os.path.join(SCRIPT_DIR, "config.json")
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
        
    prompts_path = os.path.join(SCRIPT_DIR, "prompts.json")
    with open(prompts_path, "r", encoding="utf-8") as f:
        prompts = json.load(f)
    
    retry_prompt_template = prompts.get("retry_image_search_prompt")
    if not retry_prompt_template:
        print("ERROR: retry_image_search_prompt missing from prompts.json")
        sys.exit(1)
        
    # Set up Pexels key
    key1 = os.environ.get("PEXELS_API_KEY_1") or cfg.get("pexels_api_key_1", "")
    key2 = os.environ.get("PEXELS_API_KEY_2") or cfg.get("pexels_api_key_2", "")
    key3 = os.environ.get("PEXELS_API_KEY_3") or cfg.get("pexels_api_key_3", "")
    key4 = os.environ.get("PEXELS_API_KEY_4") or cfg.get("pexels_api_key_4", "")
    keys = [k.strip() for k in [key1, key2, key3, key4] if k and k.strip()]
    if not keys and not args.dry_run:
        print("ERROR: No Pexels API keys found in .env or config.json")
        sys.exit(1)
        
    pexels_rotator = None
    if keys:
        from src.pexels_key_rotator import PexelsKeyRotator
        pexels_rotator = PexelsKeyRotator(
            keys=keys,
            state_file=os.path.join(SCRIPT_DIR, "data", "pexels_rotation.json"),
            slot_limit=cfg.get("pexels_key_slot_limit", 200)
        )
        if not args.dry_run:
            pexels_rotator.validate_keys()
    # Set up Pixabay key
    pixabay_key = os.environ.get("PIXABAY_API_KEY") or cfg.get("pixabay_api_key")
    if pixabay_key:
        pixabay_key = pixabay_key.strip()
    print(f"  Pixabay key loaded: {'YES' if pixabay_key else 'NO'}")
    
    if pixabay_key and not args.dry_run:
        try:
            test_resp = requests.get(
                "https://pixabay.com/api/",
                params={"key": pixabay_key, "q": "car", "per_page": 3}
            )
            if test_resp.status_code != 200:
                print(f"WARNING: Pixabay API Key is INVALID (HTTP {test_resp.status_code}). Skipping Pixabay entirely.")
                pixabay_key = None
            else:
                test_resp.raise_for_status()
        except requests.exceptions.RequestException as e:
            print(f"WARNING: Startup validation failed ({e}), skipping Pixabay entirely.")
            pixabay_key = None
            
    # Set up Gemini
    use_ai = cfg.get("use_ai_image_queries", True) and not args.no_ai
    client = None
    model_id = None
    
    if use_ai:
        gemini_key = os.environ.get("GEMINI_API_KEY") or cfg.get("gemini", {}).get("api_key")
        if not gemini_key:
            print("WARNING: GEMINI_API_KEY missing. Falling back to rule-based only.")
            use_ai = False
        else:
            client = genai.Client(api_key=gemini_key)
            model_id = cfg.get("gemini", {}).get("model", "gemini-2.5-flash-lite")
            
    # Load data files
    no_image_file = resolve_path(cfg, "no_image_file")
    output_file = resolve_path(cfg, "output_file")
    images_file = resolve_path(cfg, "images_file")
    
    if not os.path.exists(no_image_file):
        print(f"No {os.path.basename(no_image_file)} found. Nothing to retry.")
        sys.exit(0)
        
    with open(no_image_file, "r", encoding="utf-8") as f:
        no_image_blogs = json.load(f)
        
    if not no_image_blogs:
        print("no_image.json is empty. Nothing to retry.")
        sys.exit(0)
        
    # Global set for deduplication
    used_urls = set()
    if os.path.exists(images_file):
        with open(images_file, "r", encoding="utf-8") as f:
            used_urls = set(json.load(f).values())
            
    success_blogs = []
    failed_blogs = []
    
    print(f"\n==================================================")
    print(f"  IMAGE RETRY PIPELINE")
    print(f"  Found {len(no_image_blogs)} blogs missing images")
    print(f"  AI Queries: {'ENABLED' if use_ai else 'DISABLED'}")
    print(f"  Dry Run: {'YES' if args.dry_run else 'NO'}")
    print(f"==================================================\n")
    
    for i, blog in enumerate(no_image_blogs):
        title = blog.get('title', 'Unknown')
        print(f"[{i+1}/{len(no_image_blogs)}] Retrying: {title[:50]}...")
        
        # Build AI query
        ai_query = None
        if use_ai:
            raw_ai = build_ai_query(blog, client, model_id, retry_prompt_template)
            ai_query = parse_ai_query(raw_ai)
            if raw_ai and not ai_query:
                print(f"      [!] AI failed validation: '{raw_ai.strip()}'")
            time.sleep(1) # Gemini rate limit
            
        if args.dry_run:
            print(f"      (DRY RUN) AI parsed query: '{ai_query}'")
            failed_blogs.append(blog)
            continue
            
        # Search
        url = search_with_fallbacks(blog, ai_query, pexels_rotator, pixabay_key, used_urls, cfg)
        
        if url:
            print(f"      ✓ Success! {url}")
            blog["featuredImage"] = url
            used_urls.add(url)
            success_blogs.append(blog)
        else:
            print("      ✗ Failed all fallbacks.")
            failed_blogs.append(blog)
            
        # Checkpoint every 10 successes
        if len(success_blogs) > 0 and len(success_blogs) % 10 == 0:
            checkpoint_images = {}
            if os.path.exists(images_file):
                with open(images_file, "r", encoding="utf-8") as f:
                    try: checkpoint_images = json.load(f)
                    except json.JSONDecodeError: pass
            for b_ in success_blogs:
                orig_idx_ = b_.get("original_index")
                if orig_idx_ is not None:
                    checkpoint_images[str(orig_idx_)] = b_["featuredImage"]
            atomic_write(images_file, checkpoint_images)
            print(f"      (Checkpoint: saved {len(success_blogs)} recoveries to images.json)")
            
    if args.dry_run:
        print("\nDry run complete. No files modified.")
        sys.exit(0)
        
    # Final writes
    print(f"\n==================================================")
    print(f"  RETRY SUMMARY")
    print(f"  Recovered : {len(success_blogs)}")
    print(f"  Still bad : {len(failed_blogs)}")
    if pexels_rotator:
        pexels_rotator.print_summary()
    print(f"==================================================\n")
    
    if len(success_blogs) > 0:
        output_data = []
        if os.path.exists(output_file):
            with open(output_file, "r", encoding="utf-8") as f:
                try: output_data = json.load(f)
                except json.JSONDecodeError: pass
        
        lookup = {str(b.get("original_index")): b for b in output_data}
        for blog in success_blogs:
            orig_idx = blog.get("original_index")
            if orig_idx is not None and str(orig_idx) in lookup:
                lookup[str(orig_idx)]["featuredImage"] = blog["featuredImage"]
            else:
                output_data.append(blog)

        atomic_write(output_file, output_data)
        print(f"Updated {len(success_blogs)} blogs in {os.path.basename(output_file)}")
        
        images_data = {}
        if os.path.exists(images_file):
            with open(images_file, "r", encoding="utf-8") as f:
                images_data = json.load(f)
                
        for b in success_blogs:
            orig_idx = b.get("original_index")
            if orig_idx is not None:
                images_data[str(orig_idx)] = b["featuredImage"]
            else:
                print(f"      [!] Warning: Missing original_index for {b.get('slug', 'unknown')}, skipping images.json update")
                
        atomic_write(images_file, images_data)
        
    atomic_write(no_image_file, failed_blogs)
    print(f"Updated {os.path.basename(no_image_file)} with {len(failed_blogs)} remaining blogs.")

if __name__ == "__main__":
    main()
