#!/usr/bin/env python3
"""Validate draw.io XML structure and basic absolute-coordinate layout."""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def number(value: str | None, default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


def geometry(cell: ET.Element) -> tuple[float, float, float, float] | None:
    geom = cell.find("mxGeometry")
    if geom is None:
        return None
    return (
        number(geom.get("x")),
        number(geom.get("y")),
        number(geom.get("width")),
        number(geom.get("height")),
    )


def absolute_geometry(
    cell: ET.Element,
    cell_map: dict[str, ET.Element],
    cache: dict[str, tuple[float, float, float, float] | None],
) -> tuple[float, float, float, float] | None:
    cell_id = cell.get("id") or ""
    if cell_id in cache:
        return cache[cell_id]

    own = geometry(cell)
    if own is None:
        cache[cell_id] = None
        return None

    x, y, width, height = own
    parent_id = cell.get("parent")
    parent = cell_map.get(parent_id or "")
    if parent is not None and parent.get("vertex") == "1":
        parent_box = absolute_geometry(parent, cell_map, cache)
        if parent_box is not None:
            x += parent_box[0]
            y += parent_box[1]

    result = (x, y, width, height)
    cache[cell_id] = result
    return result


def is_lane(cell: ET.Element) -> bool:
    return (cell.get("style") or "").startswith("swimlane")


def is_text(cell: ET.Element) -> bool:
    return (cell.get("style") or "").startswith("text")


def overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    tolerance: float,
) -> tuple[float, float]:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return (
        min(ax + aw, bx + bw) - max(ax, bx),
        min(ay + ah, by + bh) - max(ay, by),
    )


def validate_page(diagram: ET.Element, tolerance: float) -> dict:
    name = diagram.get("name") or diagram.get("id") or "unnamed"
    model = diagram.find("mxGraphModel")
    errors: list[str] = []
    warnings: list[str] = []

    if model is None:
        return {"page": name, "errors": ["missing mxGraphModel"], "warnings": []}

    root = model.find("root")
    if root is None:
        return {"page": name, "errors": ["missing root"], "warnings": []}

    cells = root.findall("mxCell")
    ids = [cell.get("id") for cell in cells if cell.get("id")]
    id_set = set(ids)
    cell_map = {cell.get("id"): cell for cell in cells if cell.get("id")}
    geometry_cache: dict[str, tuple[float, float, float, float] | None] = {}

    duplicates = sorted({cell_id for cell_id in ids if ids.count(cell_id) > 1})
    if duplicates:
        errors.append(f"duplicate ids: {', '.join(duplicates)}")

    edges = [cell for cell in cells if cell.get("edge") == "1"]
    vertices = [cell for cell in cells if cell.get("vertex") == "1"]
    layout_vertices = [
        cell for cell in vertices if not is_lane(cell) and not is_text(cell)
    ]

    if not layout_vertices:
        warnings.append("page has no business nodes")

    for edge in edges:
        edge_id = edge.get("id") or "<edge>"
        for endpoint in ("source", "target"):
            ref = edge.get(endpoint)
            if ref and ref not in id_set:
                errors.append(f"{edge_id} missing {endpoint} reference: {ref}")

    page_width = number(model.get("pageWidth"), float("inf"))
    page_height = number(model.get("pageHeight"), float("inf"))
    boxes: dict[str, tuple[float, float, float, float]] = {}

    for cell in layout_vertices:
        cell_id = cell.get("id") or "<vertex>"
        box = absolute_geometry(cell, cell_map, geometry_cache)
        if box is None:
            errors.append(f"{cell_id} missing geometry")
            continue
        boxes[cell_id] = box
        x, y, width, height = box
        if x < 0 or y < 0 or x + width > page_width or y + height > page_height:
            errors.append(
                f"{cell_id} outside page: ({x}, {y}, {width}, {height}) "
                f"vs ({page_width}, {page_height})"
            )

    box_items = list(boxes.items())
    for index, (left_id, left_box) in enumerate(box_items):
        for right_id, right_box in box_items[index + 1 :]:
            width, height = overlap(left_box, right_box, tolerance)
            if width > tolerance and height > tolerance:
                errors.append(
                    f"overlap: {left_id} <-> {right_id} ({width:.1f} x {height:.1f})"
                )

    return {
        "page": name,
        "vertices": len(layout_vertices),
        "edges": len(edges),
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--tolerance", type=float, default=2.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        tree = ET.parse(args.file)
    except (ET.ParseError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    root = tree.getroot()
    if root.tag != "mxfile":
        print("ERROR: root element must be mxfile", file=sys.stderr)
        return 2

    pages = [validate_page(page, args.tolerance) for page in root.findall("diagram")]
    if not pages:
        print("ERROR: no diagram pages found", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(pages, ensure_ascii=False, indent=2))
    else:
        for page in pages:
            print(
                f"[{page['page']}] vertices={page.get('vertices', 0)} "
                f"edges={page.get('edges', 0)} "
                f"errors={len(page['errors'])} warnings={len(page['warnings'])}"
            )
            for error in page["errors"]:
                print(f"  ERROR: {error}")
            for warning in page["warnings"]:
                print(f"  WARN: {warning}")

    return 1 if any(page["errors"] for page in pages) else 0


if __name__ == "__main__":
    raise SystemExit(main())
