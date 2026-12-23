#!/usr/bin/env python3
"""sync_feishu.py — Sync a local Markdown PRD to a Feishu docx/wiki page.

Converts Markdown into Feishu native blocks:
- Top metadata list (`- key: val` before the first `## `) -> callout (block_type 19)
- Blockquotes (`> ...`) -> warning callout (block_type 19)
- Markdown tables (`| ... |`) -> native Feishu tables (block_type 31)
- Headings (`##`, `###`), bullets, todos (`- [ ]`), dividers (`---`), inline **bold** & `code`

Reuses feishu-doc/scripts/feishu.py for auth and API calls.
"""

import argparse
import re
import sys
from pathlib import Path

FEISHU_SCRIPTS = Path(__file__).resolve().parents[2] / "feishu-doc" / "scripts"
sys.path.insert(0, str(FEISHU_SCRIPTS))
import feishu  # noqa: E402


def parse_inline_elements(text: str):
    elements = []
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            elements.append({"text_run": {"content": text[pos:m.start()]}})
        token = m.group(0)
        if token.startswith("**"):
            elements.append({
                "text_run": {
                    "content": token[2:-2],
                    "text_element_style": {"bold": True},
                }
            })
        else:
            elements.append({
                "text_run": {
                    "content": token[1:-1],
                    "text_element_style": {"inline_code": True},
                }
            })
        pos = m.end()
    if pos < len(text):
        elements.append({"text_run": {"content": text[pos:]}})
    return elements or [{"text_run": {"content": ""}}]


def extract_h1_title(md_text: str):
    for line in md_text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return None


def md_to_items(md_text: str):
    """Parse Markdown into ('block', dict) | ('callout', style, children) | ('table', rows)."""
    items = []
    lines = md_text.splitlines()
    i = 0
    in_meta = False
    meta_children = []

    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            if in_meta and meta_children:
                items.append(("callout", {"background_color": 1, "border_color": 1, "emoji_id": "minidisc"}, meta_children))
                meta_children = []
                in_meta = False
            i += 1
            continue
        if stripped.startswith("# "):
            in_meta = True
            i += 1
            continue
        if in_meta and stripped.startswith("- "):
            meta_children.append({"block_type": 2, "text": {"elements": parse_inline_elements(stripped[2:].strip())}})
            i += 1
            continue
        if in_meta:
            if meta_children:
                items.append(("callout", {"background_color": 1, "border_color": 1, "emoji_id": "minidisc"}, meta_children))
                meta_children = []
            in_meta = False

        if stripped.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row_s = lines[i].strip()
                if not re.match(r"^\|[\s\-:|]+\|$", row_s):
                    rows.append([c.strip() for c in row_s.strip("|").split("|")])
                i += 1
            if rows:
                items.append(("table", rows))
            continue

        if stripped == "---":
            items.append(("block", {"block_type": 22, "divider": {}}))
        elif stripped.startswith("## "):
            items.append(("block", {"block_type": 4, "heading2": {"elements": parse_inline_elements(stripped[3:].strip())}}))
        elif stripped.startswith("### "):
            items.append(("block", {"block_type": 5, "heading3": {"elements": parse_inline_elements(stripped[4:].strip())}}))
        elif stripped.startswith("> "):
            items.append((
                "callout",
                {"background_color": 3, "border_color": 3, "emoji_id": "warning"},
                [{"block_type": 2, "text": {"elements": parse_inline_elements(stripped[2:].strip())}}],
            ))
        elif stripped.startswith("- [ ] ") or stripped.startswith("- [x] "):
            done = stripped.startswith("- [x] ")
            items.append(("block", {"block_type": 17, "todo": {"elements": parse_inline_elements(stripped[6:].strip()), "style": {"done": done}}}))
        elif stripped.startswith("- ") or stripped.startswith("* "):
            items.append(("block", {"block_type": 12, "bullet": {"elements": parse_inline_elements(stripped[2:].strip())}}))
        elif re.match(r"^\d+\.\s+", stripped):
            items.append(("block", {"block_type": 12, "bullet": {"elements": parse_inline_elements(stripped)}}))
        else:
            items.append(("block", {"block_type": 2, "text": {"elements": parse_inline_elements(stripped)}}))
        i += 1

    if meta_children:
        items.append(("callout", {"background_color": 1, "border_color": 1, "emoji_id": "minidisc"}, meta_children))
    return items


def create_native_table(doc_id: str, rows: list, profile: str):
    row_size = len(rows)
    col_size = max(len(r) for r in rows)
    init_rows = min(row_size, 9)
    res = feishu.api_call(
        "POST",
        f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}/children",
        body={"children": [{"block_type": 31, "table": {"property": {"row_size": init_rows, "column_size": col_size, "header_row": True}}}]},
        profile=profile,
    )
    table_block = res["data"]["children"][0]
    table_id = table_block["block_id"]
    cells = table_block["table"]["cells"]
    if row_size > 9:
        for _ in range(row_size - 9):
            feishu.api_call(
                "PATCH",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks/{table_id}",
                body={"insert_table_row": {"row_index": -1}},
                profile=profile,
            )
        t_info = feishu.api_call("GET", f"/open-apis/docx/v1/documents/{doc_id}/blocks/{table_id}", profile=profile)
        cells = t_info["data"]["block"]["table"]["cells"]
    for r_idx, row in enumerate(rows):
        for c_idx in range(col_size):
            cell_id = cells[r_idx * col_size + c_idx]
            text = row[c_idx] if c_idx < len(row) else ""
            if r_idx == 0 and text and not text.startswith("**"):
                text = f"**{text}**"
            elements = parse_inline_elements(text)
            cell_info = feishu.api_call("GET", f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cell_id}", profile=profile)
            existing = cell_info.get("data", {}).get("block", {}).get("children", [])
            if existing:
                feishu.api_call(
                    "PATCH",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/{existing[0]}",
                    body={"update_text_elements": {"elements": elements}},
                    profile=profile,
                )
            else:
                feishu.api_call(
                    "POST",
                    f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cell_id}/children",
                    body={"children": [{"block_type": 2, "text": {"elements": elements}}]},
                    profile=profile,
                )


def replace_doc_content(doc_id: str, md_text: str, profile: str):
    doc_block = feishu.api_call("GET", f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}", profile=profile)
    children_count = len(doc_block.get("data", {}).get("block", {}).get("children", []))
    if children_count > 0:
        feishu.api_call(
            "DELETE",
            f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}/children/batch_delete",
            body={"start_index": 0, "end_index": children_count},
            profile=profile,
        )

    items = md_to_items(md_text)
    pending = []

    def flush():
        for idx in range(0, len(pending), 40):
            feishu.api_call(
                "POST",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}/children",
                body={"children": pending[idx:idx + 40]},
                profile=profile,
            )
        pending.clear()

    callouts, tables = 0, 0
    for item in items:
        if item[0] == "block":
            pending.append(item[1])
        elif item[0] == "callout":
            flush()
            _, style, children = item
            res = feishu.api_call(
                "POST",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks/{doc_id}/children",
                body={"children": [{"block_type": 19, "callout": style}]},
                profile=profile,
            )
            cid = res["data"]["children"][0]["block_id"]
            feishu.api_call(
                "POST",
                f"/open-apis/docx/v1/documents/{doc_id}/blocks/{cid}/children",
                body={"children": children},
                profile=profile,
            )
            callouts += 1
        elif item[0] == "table":
            flush()
            create_native_table(doc_id, item[1], profile)
            tables += 1
    flush()
    return len(items), callouts, tables


def main():
    parser = argparse.ArgumentParser(description="Sync a Markdown PRD to Feishu docx/wiki.")
    parser.add_argument("--url", required=True, help="Feishu wiki/docx URL or token")
    parser.add_argument("--md", required=True, help="Path to local Markdown PRD file")
    parser.add_argument("--profile", default="wisepen", help="Feishu profile name (default: wisepen)")
    parser.add_argument("--title", help="Optional wiki node title override; use 'auto' to sync H1")
    parser.add_argument("--dry-run", action="store_true", help="Parse Markdown and print block summary without API calls")
    args = parser.parse_args()

    md_text = Path(args.md).read_text(encoding="utf-8")
    items = md_to_items(md_text)
    if args.dry_run:
        c = sum(1 for x in items if x[0] == "callout")
        t = sum(1 for x in items if x[0] == "table")
        print(f"DRY RUN: {len(items)} top-level items ({c} callouts, {t} native tables), H1={extract_h1_title(md_text)}")
        return

    feishu.ACTIVE_PROFILE = args.profile
    ref = feishu.resolve_ref(args.url)
    kind, obj_token, node_info = ref["kind"], ref["obj_token"], ref["node"]
    if kind != "docx":
        feishu.die(f"仅支持写入 docx 文档，当前目标类型为 {kind}")

    n_items, n_callouts, n_tables = replace_doc_content(obj_token, md_text, args.profile)
    print(f"Synced {obj_token}: {n_items} items, {n_callouts} callouts, {n_tables} native tables")

    new_title = extract_h1_title(md_text) if args.title == "auto" else args.title
    if new_title and node_info:
        space_id = node_info.get("space_id")
        node_token = node_info.get("node_token")
        if space_id and node_token:
            feishu.api_call(
                "POST",
                f"/open-apis/wiki/v2/spaces/{space_id}/nodes/{node_token}/update_title",
                body={"title": new_title},
                profile=args.profile,
            )
            print(f"Updated wiki title -> {new_title}")


if __name__ == "__main__":
    main()
