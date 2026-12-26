#!/usr/bin/env python3
"""Build a SillyTavern worldbook JSON from an editable Markdown source.

Format:
  # Worldbook: Name
  ## Entry: Entry title
  ```toml
  keys = ["keyword", "alias"]
  secondary_keys = []
  enabled = true
  selective = true
  constant = false
  position = 0
  order = 100
  ```
  Entry content in Markdown/plain text follows the metadata block.

Only Python's standard library is required (Python 3.11+ for tomllib).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ENTRY_RE = re.compile(r"(?m)^## Entry:\s*(.*?)\s*$")
META_RE = re.compile(r"\A\s*```toml\s*\r?\n(.*?)\r?\n```\s*(?:\r?\n)?", re.S)

DEFAULTS = {
    "enabled": True,
    "selective": True,
    "constant": False,
    "position": 0,
    "order": 100,
    "secondary_keys": [],
    "probability": 100,
    "use_probability": True,
    "depth": 4,
    "add_memo": True,
    "ignore_budget": False,
    "exclude_recursion": False,
    "prevent_recursion": False,
    "match_persona_description": False,
    "match_character_description": False,
    "match_character_personality": False,
    "match_character_depth_prompt": False,
    "match_scenario": False,
    "match_creator_notes": False,
    "delay_until_recursion": False,
    "sticky": 0,
    "cooldown": 0,
    "delay": 0,
    "triggers": [],
    "character_filter": [],
}

def split_document(source: str):
    title_match = re.search(r"(?m)^# Worldbook:\s*(.*?)\s*$", source)
    world_name = title_match.group(1).strip() if title_match else "Generated Worldbook"
    matches = list(ENTRY_RE.finditer(source))
    if not matches:
        raise ValueError("No entries found. Expected headings like '## Entry: Sophia McDunn'.")

    entries = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(source)
        section = source[match.end():end].strip()
        meta_match = META_RE.match(section)
        if not meta_match:
            raise ValueError(
                f"Entry {match.group(1)!r} has no opening ```toml metadata block."
            )
        metadata = tomllib.loads(meta_match.group(1))
        content = section[meta_match.end():].strip()
        entries.append((match.group(1).strip(), metadata, content))
    return world_name, entries

def make_entry(uid: int, title: str, metadata: dict, content: str):
    values = DEFAULTS | metadata
    keys = values.get("keys", [])
    secondary = values.get("secondary_keys", [])
    if isinstance(keys, str):
        keys = [keys]
    if isinstance(secondary, str):
        secondary = [secondary]

    # SillyTavern lorebook entry shape. Preserve additional supported/custom
    # metadata from the TOML block rather than silently dropping it.
    entry = {
        "uid": uid,
        "key": keys,
        "keysecondary": secondary,
        "comment": title,
        "content": content,
        "constant": bool(values["constant"]),
        "selective": bool(values["selective"]),
        "insertion_order": int(values["order"]),
        "enabled": bool(values["enabled"]),
        "position": int(values["position"]),
        "useProbability": bool(values["use_probability"]),
        "probability": int(values["probability"]),
        "depth": int(values["depth"]),
        "addMemo": bool(values["add_memo"]),
        "disable": not bool(values["enabled"]),
        "ignoreBudget": bool(values["ignore_budget"]),
        "excludeRecursion": bool(values["exclude_recursion"]),
        "preventRecursion": bool(values["prevent_recursion"]),
        "matchPersonaDescription": bool(values["match_persona_description"]),
        "matchCharacterDescription": bool(values["match_character_description"]),
        "matchCharacterPersonality": bool(values["match_character_personality"]),
        "matchCharacterDepthPrompt": bool(values["match_character_depth_prompt"]),
        "matchScenario": bool(values["match_scenario"]),
        "matchCreatorNotes": bool(values["match_creator_notes"]),
        "delayUntilRecursion": bool(values["delay_until_recursion"]),
        "sticky": int(values["sticky"]),
        "cooldown": int(values["cooldown"]),
        "delay": int(values["delay"]),
        "triggers": values["triggers"],
        "characterFilter": values["character_filter"],
        "vectorized": False,
        "selectiveLogic": 0,
        "order": int(values["order"]),
        "outletName": "",
        "group": "",
        "groupOverride": False,
        "groupWeight": 100,
        "scanDepth": None,
        "caseSensitive": None,
        "matchWholeWords": None,
        "useGroupScoring": None,
        "automationId": "",
        "role": None,
        "displayIndex": uid,
    }
    # Allow explicit raw SillyTavern field overrides with an `st_` prefix.
    raw_map = {
        "st_key": "key",
        "st_keysecondary": "keysecondary",
        "st_comment": "comment",
        "st_content": "content",
        "st_position": "position",
    }
    for source_key, target_key in raw_map.items():
        if source_key in metadata:
            entry[target_key] = metadata[source_key]
    return entry

def build(source_path: Path, output_path: Path):
    source = source_path.read_text(encoding="utf-8-sig")
    world_name, parsed = split_document(source)
    entries = {}
    for uid, (title, metadata, content) in enumerate(parsed):
        if not content:
            raise ValueError(f"Entry {title!r} has empty content.")
        entries[str(uid)] = make_entry(uid, title, metadata, content)

    worldbook = {
        "name": world_name,
        "entries": entries,
    }
    output_path.write_text(
        json.dumps(worldbook, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(entries)} entries to {output_path}")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Markdown worldbook source")
    parser.add_argument("-o", "--output", type=Path, help="Output JSON path")
    args = parser.parse_args()
    output = args.output or args.source.with_suffix(".json")
    try:
        build(args.source, output)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1)

if __name__ == "__main__":
    main()
