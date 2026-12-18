#!/usr/bin/env python3
import argparse
import json
import re
from pathlib import Path
import yaml

FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")

ST_DEFAULTS = {
    "key": [],
    "keysecondary": [],
    "comment": "",
    "content": "",
    "constant": False,
    "vectorized": False,
    "selective": True,
    "selectiveLogic": 0,
    "addMemo": True,
    "order": 100,
    "position": 1,
    "disable": False,
    "excludeRecursion": False,
    "preventRecursion": False,
    "delayUntilRecursion": False,
    "probability": 100,
    "useProbability": True,
    "depth": 4,
    "group": "",
    "groupOverride": False,
    "groupWeight": 100,
    "scanDepth": None,
    "caseSensitive": None,
    "matchWholeWords": None,
    "useGroupScoring": None,
    "automationId": "",
    "role": None,
    "sticky": 0,
    "cooldown": 0,
    "delay": 0,
}

def strip_wikilinks(text: str) -> str:
    return WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), text).strip()

def slugify(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_") or "entry"

def build(md_dir: Path, out_json: Path):
    entries = {}
    md_files = sorted(md_dir.glob("*.md"))
    used_uids = set()

    # Pass 1: parse files and reserve explicit UIDs
    parsed = []
    for path in md_files:
        raw = path.read_text(encoding="utf-8")
        match = FRONTMATTER_RE.match(raw)
        if match:
            meta = yaml.safe_load(match.group(1)) or {}
            body = match.group(2)
        else:
            meta, body = {}, raw

        uid = meta.get("uid")
        if isinstance(uid, int):
            used_uids.add(uid)
        parsed.append((path, meta, body))

    # Pass 2: assemble ST entries, auto-assigning missing UIDs
    next_uid = 0
    for idx, (path, meta, body) in enumerate(parsed):
        uid = meta.get("uid")
        if not isinstance(uid, int):
            while next_uid in used_uids:
                next_uid += 1
            uid = next_uid
            used_uids.add(uid)

        entry = dict(ST_DEFAULTS)
        entry["uid"] = uid
        entry["displayIndex"] = idx
        entry["comment"] = meta.get("comment") or path.stem
        entry["key"] = meta.get("keys", meta.get("key", []))
        entry["keysecondary"] = meta.get("secondary_keys", meta.get("keysecondary", []))
        entry["content"] = strip_wikilinks(body)

        # Pass through any valid ST override keys from frontmatter
        for k, v in meta.items():
            if k in ST_DEFAULTS and k not in ("key", "keysecondary", "comment", "content"):
                entry[k] = v

        entries[str(uid)] = entry

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps({"entries": entries}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Built {len(entries)} entries -> {out_json}")

def extract(in_json: Path, md_dir: Path):
    data = json.loads(in_json.read_text(encoding="utf-8"))
    entries = data.get("entries", {})
    md_dir.mkdir(parents=True, exist_ok=True)

    for key, entry in sorted(entries.items(), key=lambda kv: kv[1].get("displayIndex", int(kv[0]))):
        uid = entry.get("uid", int(key))
        title = entry.get("comment") or f"entry_{uid}"
        filename = f"{uid:03d}_{slugify(title)}.md"

        meta = {
            "uid": uid,
            "comment": title,
            "keys": entry.get("key", []),
            "secondary_keys": entry.get("keysecondary", []),
        }
        # Only dump non-default ST fields to keep frontmatter clean
        for k, default_val in ST_DEFAULTS.items():
            if k in ("key", "keysecondary", "comment", "content"):
                continue
            val = entry.get(k, default_val)
            if val != default_val:
                meta[k] = val

        frontmatter = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
        content = entry.get("content", "").strip()
        (md_dir / filename).write_text(f"---\n{frontmatter}\n---\n\n{content}\n", encoding="utf-8")

    print(f"Extracted {len(entries)} entries -> {md_dir}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync Markdown lorebooks <-> SillyTavern JSON")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Compile Markdown folder into ST Worldbook JSON")
    p_build.add_argument("md_dir", type=Path)
    p_build.add_argument("out_json", type=Path)

    p_extract = sub.add_parser("extract", help="Extract ST Worldbook JSON into Markdown folder")
    p_extract.add_argument("in_json", type=Path)
    p_extract.add_argument("md_dir", type=Path)

    args = parser.parse_args()
    if args.cmd == "build":
        build(args.md_dir, args.out_json)
    elif args.cmd == "extract":
        extract(args.in_json, args.md_dir)
