#!/usr/bin/env python3
"""
filter.py — Filters output.json into two files:
  1. Blogs WITH a featuredImage  → saved back to output_file
  2. Blogs WITHOUT a featuredImage → saved to no_image_file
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
    no_image_file = resolve("no_image_file")

    # Check output file exists
    if not os.path.exists(output_file):
        print(f"ERROR: output file not found at {output_file}")
        sys.exit(1)

    # Load blogs
    with open(output_file, 'r', encoding='utf-8') as f:
        blogs = json.load(f)

    print(f"Total blogs loaded: {len(blogs)}")

    # Separate blogs with and without featuredImage
    with_image = []
    without_image = []

    for blog in blogs:
        featured = blog.get("featuredImage", "").strip()
        if featured:
            with_image.append(blog)
        else:
            without_image.append(blog)

    print(f"Blogs WITH image:    {len(with_image)}")
    print(f"Blogs WITHOUT image: {len(without_image)}")

    # Save blogs WITH images back to output_file
    tmp_path = output_file + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(with_image, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, output_file)
    print(f"\nSaved blogs with images to:    {output_file}")

    # Save blogs WITHOUT images to no_image_file
    no_img_dir = os.path.dirname(no_image_file)
    if no_img_dir:
        os.makedirs(no_img_dir, exist_ok=True)

    tmp_path2 = no_image_file + ".tmp"
    with open(tmp_path2, 'w', encoding='utf-8') as f:
        json.dump(without_image, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path2, no_image_file)
    print(f"Saved blogs without images to: {no_image_file}")


if __name__ == "__main__":
    main()
