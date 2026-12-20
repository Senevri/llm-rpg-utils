"""Rebuild a UiaTree from a JSON dump and run a renderer offline.

Usage: python tests/gemini_offline_render.py [json_path] [--renderer gemini|chatgpt|claude|default]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from windows_automation import UiaNode, UiaTree  # noqa: E402
import site_renderers as sr  # noqa: E402
from claude_renderer import ClaudeRenderer  # noqa: E402


def node_from_dict(nd, parent):
    rect = nd.get("rectangle")
    node = UiaNode(
        element=None,
        control_type=nd.get("control_type", ""),
        name=nd.get("name", ""),
        automation_id=nd.get("automation_id", ""),
        class_name=nd.get("class_name", ""),
        rectangle=tuple(rect) if rect else None,
        enabled=nd.get("enabled", True),
        visible=nd.get("visible", True),
        value=nd.get("value", ""),
    )
    node.parent = parent
    node.depth = parent.depth + 1 if parent is not None else 0
    node.children = [node_from_dict(c, node) for c in nd.get("children", [])]
    return node


RENDERERS = {
    "gemini": sr.GeminiRenderer,
    "chatgpt": sr.ChatGptRenderer,
    "claude": ClaudeRenderer,
    "deepseek": sr.DeepSeekRenderer,
    "default": sr.DefaultRenderer,
}


def main():
    args = [a for a in sys.argv[1:]]
    name = "gemini"
    if "--renderer" in args:
        i = args.index("--renderer")
        name = args[i + 1]
        del args[i:i + 2]
    path = Path(args[0]) if args else ROOT / "gemini_text_data.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    tree = UiaTree(node_from_dict(d, None))
    out = RENDERERS[name].to_text([tree])
    (ROOT / "gemini_out_test.md").write_text(out, encoding="utf-8")
    print(f"wrote {len(out)} chars to gemini_out_test.md")


if __name__ == "__main__":
    main()