#!/usr/bin/env python3
"""
merge_images.py — Merges images.json into output.json

MANUAL UTILITY: This is a standalone script for manually merging images
outside the pipeline. The automated pipeline (run.py) has its own internal
merge_images() function that runs automatically after generation.

Use this script only if you need to merge images independently of a full
pipeline run, e.g., after running add_images.py separately.
"""

import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def main():
    # Load config
    config_path = os.path.join(SCRIPT_DIR, 'config.json')
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(SCRIPT_DIR, path)
        return path

    output_file = resolve("output_file")
    images_file = resolve("images_file")

    # Check files exist
    if not os.path.exists(images_file):
        print(f"ERROR: images.json not found at {images_file}")
        print("Run add_images.py first to fetch images.")
        sys.exit(1)

    if not os.path.exists(output_file):
        print(f"ERROR: output.json not found at {output_file}")
        sys.exit(1)

    # Load data
    with open(images_file, 'r', encoding='utf-8') as f:
        images_map = json.load(f)

    with open(output_file, 'r', encoding='utf-8') as f:
        blogs = json.load(f)

    print(f"Images available: {len(images_map)}")
    print(f"Blogs in output:  {len(blogs)}")

    if not images_map:
        print("No images to merge.")
        return

    # Merge
    applied = 0
    already_has = 0
    for blog in blogs:
        original_index = str(blog.get("original_index", -1))
        if original_index in images_map:
            image_url = images_map[original_index]
            current = blog.get("featuredImage", "").strip()
            if image_url and not current:
                blog["featuredImage"] = image_url
                applied += 1
            elif current:
                already_has += 1

    # Save
    if applied > 0:
        tmp_path = output_file + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(blogs, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, output_file)

    print(f"\nMerged:      {applied} images")
    print(f"Already had: {already_has} images")
    print(f"Saved to:    {output_file}")


if __name__ == "__main__":
    main()
