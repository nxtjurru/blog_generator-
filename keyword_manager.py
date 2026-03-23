"""
Keyword Manager CLI

A simple command-line tool to manage keyword configuration.
Allows adding, removing, and viewing keywords in different profiles.
"""

import argparse
import json
import sys
from keyword_extractor import load_config, save_config, CONFIG_FILE


def list_profiles(config: dict) -> None:
    """List all available profiles."""
    active = config.get("active_profile", "")
    print("\nAvailable Profiles:")
    print("-" * 40)
    for name, profile in config["profiles"].items():
        marker = " (active)" if name == active else ""
        desc = profile.get("description", "No description")
        print(f"  {name}{marker}")
        print(f"    {desc}")
    print()


def show_profile(config: dict, profile_name: str) -> None:
    """Show details of a specific profile."""
    if profile_name not in config["profiles"]:
        print(f"Profile '{profile_name}' not found.")
        return

    profile = config["profiles"][profile_name]
    print(f"\nProfile: {profile_name}")
    print(f"Description: {profile.get('description', 'N/A')}")
    print("-" * 50)

    for category in ["subjects", "brands", "modifiers", "contexts", "noise"]:
        cat_data = profile.get(category, {})
        words = cat_data.get("words", [])
        priority = cat_data.get("priority", "N/A")

        print(f"\n{category.upper()} (priority: {priority}):")
        if words:
            for i in range(0, len(words), 5):
                row = words[i:i+5]
                print(f"  {', '.join(row)}")
        else:
            print("  (empty)")


def set_active(config: dict, profile_name: str) -> dict:
    """Set the active profile."""
    if profile_name not in config["profiles"]:
        print(f"Profile '{profile_name}' not found.")
        return config

    config["active_profile"] = profile_name
    print(f"Active profile set to: {profile_name}")
    return config


def add_words(config: dict, profile_name: str, category: str, words: list[str]) -> dict:
    """Add words to a category in a profile."""
    if profile_name not in config["profiles"]:
        print(f"Profile '{profile_name}' not found.")
        return config

    profile = config["profiles"][profile_name]
    if category not in profile:
        print(f"Category '{category}' not found in profile '{profile_name}'.")
        print(f"Valid categories: subjects, brands, modifiers, contexts, noise")
        return config

    existing = set(profile[category].get("words", []))
    added = []
    for word in words:
        word = word.lower().strip()
        if word and word not in existing:
            existing.add(word)
            added.append(word)

    profile[category]["words"] = sorted(list(existing))
    config["profiles"][profile_name] = profile

    if added:
        print(f"Added to {profile_name}/{category}: {', '.join(added)}")
    else:
        print("No new words added (already exist or empty).")

    return config


def remove_words(config: dict, profile_name: str, category: str, words: list[str]) -> dict:
    """Remove words from a category in a profile."""
    if profile_name not in config["profiles"]:
        print(f"Profile '{profile_name}' not found.")
        return config

    profile = config["profiles"][profile_name]
    if category not in profile:
        print(f"Category '{category}' not found.")
        return config

    existing = set(profile[category].get("words", []))
    removed = []
    for word in words:
        word = word.lower().strip()
        if word in existing:
            existing.remove(word)
            removed.append(word)

    profile[category]["words"] = sorted(list(existing))
    config["profiles"][profile_name] = profile

    if removed:
        print(f"Removed from {profile_name}/{category}: {', '.join(removed)}")
    else:
        print("No words removed (not found).")

    return config


def create_profile(config: dict, profile_name: str, description: str = "") -> dict:
    """Create a new empty profile."""
    if profile_name in config["profiles"]:
        print(f"Profile '{profile_name}' already exists.")
        return config

    config["profiles"][profile_name] = {
        "description": description or f"Custom profile: {profile_name}",
        "subjects": {"priority": 1, "words": []},
        "brands": {"priority": 2, "words": []},
        "modifiers": {"priority": 3, "words": []},
        "contexts": {"priority": 4, "words": []},
        "noise": {"words": []}
    }
    print(f"Created new profile: {profile_name}")
    return config


def copy_profile(config: dict, source: str, dest: str) -> dict:
    """Copy an existing profile to a new name."""
    if source not in config["profiles"]:
        print(f"Source profile '{source}' not found.")
        return config

    if dest in config["profiles"]:
        print(f"Destination profile '{dest}' already exists.")
        return config

    import copy
    config["profiles"][dest] = copy.deepcopy(config["profiles"][source])
    config["profiles"][dest]["description"] = f"Copy of {source}"
    print(f"Copied '{source}' to '{dest}'")
    return config


def main():
    parser = argparse.ArgumentParser(
        description="Manage keyword configuration for image search",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python keyword_manager.py list
  python keyword_manager.py show automotive
  python keyword_manager.py use insurance
  python keyword_manager.py add automotive subjects sedan wagon
  python keyword_manager.py remove automotive noise understanding
  python keyword_manager.py create real-estate "Keywords for real estate blogs"
  python keyword_manager.py copy automotive automotive-v2
        """
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # list
    subparsers.add_parser("list", help="List all profiles")

    # show
    show_parser = subparsers.add_parser("show", help="Show profile details")
    show_parser.add_argument("profile", help="Profile name")

    # use
    use_parser = subparsers.add_parser("use", help="Set active profile")
    use_parser.add_argument("profile", help="Profile name to activate")

    # add
    add_parser = subparsers.add_parser("add", help="Add words to a category")
    add_parser.add_argument("profile", help="Profile name")
    add_parser.add_argument("category", help="Category (subjects/brands/modifiers/contexts/noise)")
    add_parser.add_argument("words", nargs="+", help="Words to add")

    # remove
    rm_parser = subparsers.add_parser("remove", help="Remove words from a category")
    rm_parser.add_argument("profile", help="Profile name")
    rm_parser.add_argument("category", help="Category")
    rm_parser.add_argument("words", nargs="+", help="Words to remove")

    # create
    create_parser = subparsers.add_parser("create", help="Create a new profile")
    create_parser.add_argument("profile", help="New profile name")
    create_parser.add_argument("description", nargs="?", default="", help="Profile description")

    # copy
    copy_parser = subparsers.add_parser("copy", help="Copy a profile")
    copy_parser.add_argument("source", help="Source profile name")
    copy_parser.add_argument("dest", help="Destination profile name")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    try:
        config = load_config()
    except FileNotFoundError:
        print(f"Config file not found: {CONFIG_FILE}")
        sys.exit(1)

    modified = False

    if args.command == "list":
        list_profiles(config)

    elif args.command == "show":
        show_profile(config, args.profile)

    elif args.command == "use":
        config = set_active(config, args.profile)
        modified = True

    elif args.command == "add":
        config = add_words(config, args.profile, args.category, args.words)
        modified = True

    elif args.command == "remove":
        config = remove_words(config, args.profile, args.category, args.words)
        modified = True

    elif args.command == "create":
        config = create_profile(config, args.profile, args.description)
        modified = True

    elif args.command == "copy":
        config = copy_profile(config, args.source, args.dest)
        modified = True

    if modified:
        save_config(config)
        print(f"Config saved to: {CONFIG_FILE}")


if __name__ == "__main__":
    main()
