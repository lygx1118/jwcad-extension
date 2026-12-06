from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Callable

from jww_to_dwg.dimension_arrows import apply_dimension_marks
from jww_to_dwg.cad_dimensions import rebuild_cad_dimensions
from jww_to_dwg.dimension_settings import DimensionSettings
from jww_to_dwg.text_settings import TextSettings, apply_text_content_replacements


DEFAULT_RULES: dict[str, Any] = {
    "layer_map": {},
    "color_map": {},
    "layer_color": {},
    "text_replace": [],
    "text_remove": [],
    "entity_filter": {
        "remove_types": [],
        "remove_layers": [],
    },
    "add_entities": [],
}


def load_rules(path: str | Path | None) -> dict[str, Any]:
    rules = copy.deepcopy(DEFAULT_RULES)
    if not path:
        return rules
    source = Path(path)
    if not source.is_file():
        return rules
    with source.open("r", encoding="utf-8") as handle:
        loaded = json.load(handle)
    if isinstance(loaded, dict):
        rules.update(loaded)
    return rules


def save_rules(path: str | Path, rules: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        json.dump(rules, handle, ensure_ascii=False, indent=2)


def _match_text(value: str, pattern: str, mode: str) -> bool:
    if mode == "equals":
        return value == pattern
    if mode == "regex":
        return re.search(pattern, value) is not None
    return pattern in value


def _apply_text_rules(content: str, rules: dict[str, Any]) -> str | None:
    for item in rules.get("text_remove", []):
        pattern = str(item.get("pattern", ""))
        mode = str(item.get("mode", "contains"))
        if pattern and _match_text(content, pattern, mode):
            return None

    result = content
    for item in rules.get("text_replace", []):
        find = str(item.get("find", ""))
        replace = str(item.get("replace", ""))
        mode = str(item.get("mode", "contains"))
        if not find:
            continue
        if mode == "equals" and result == find:
            result = replace
        elif mode == "regex":
            result = re.sub(find, replace, result)
        elif find in result:
            result = result.replace(find, replace)
    return result


def _map_layer(layer: str, rules: dict[str, Any]) -> str:
    layer_map = rules.get("layer_map", {})
    if isinstance(layer_map, dict) and layer in layer_map:
        return str(layer_map[layer])
    return layer


def _map_color(entity: dict[str, Any], layer: str, rules: dict[str, Any]) -> int:
    layer_color = rules.get("layer_color", {})
    if isinstance(layer_color, dict) and layer in layer_color:
        return int(layer_color[layer])

    color_map = rules.get("color_map", {})
    if isinstance(color_map, dict):
        old_color = str(entity.get("color", ""))
        if old_color in color_map:
            return int(color_map[old_color])
    try:
        return int(entity.get("color", 256))
    except (TypeError, ValueError):
        return 256


def process_document(
    layers: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    rules: dict[str, Any],
    dimension_settings: DimensionSettings | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    text_settings: TextSettings | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    stats = {
        "input_entities": len(entities),
        "removed_entities": 0,
        "modified_text": 0,
        "added_entities": 0,
        "output_entities": 0,
    }

    remove_types = {
        str(value).upper()
        for value in rules.get("entity_filter", {}).get("remove_types", [])
    }
    remove_layers = set(rules.get("entity_filter", {}).get("remove_layers", []))

    output_layers = [copy.deepcopy(layer) for layer in layers]
    layer_names = {str(layer.get("name", "")) for layer in output_layers}

    output_entities: list[dict[str, Any]] = []
    for entity in entities:
        entity_type = str(entity.get("type", "")).upper()
        if entity_type in remove_types:
            stats["removed_entities"] += 1
            continue

        new_entity = copy.deepcopy(entity)
        old_layer = str(new_entity.get("layer", "0") or "0")
        if old_layer in remove_layers:
            stats["removed_entities"] += 1
            continue

        new_layer = _map_layer(old_layer, rules)
        new_entity["layer"] = new_layer
        new_entity["color"] = _map_color(new_entity, new_layer, rules)

        if entity_type == "TEXT":
            content = str(new_entity.get("content", ""))
            updated = _apply_text_rules(content, rules)
            if updated is None:
                stats["removed_entities"] += 1
                continue
            if updated != content:
                stats["modified_text"] += 1
            new_entity["content"] = updated

        output_entities.append(new_entity)
        if new_layer not in layer_names:
            output_layers.append(
                {
                    "name": new_layer,
                    "color": 7,
                    "line_type": "CONTINUOUS",
                    "frozen": False,
                    "locked": False,
                }
            )
            layer_names.add(new_layer)

    for raw_entity in rules.get("add_entities", []):
        if not isinstance(raw_entity, dict):
            continue
        added = copy.deepcopy(raw_entity)
        entity_type = str(added.get("type", "")).upper()
        if not entity_type:
            continue
        layer_name = _map_layer(str(added.get("layer", "0") or "0"), rules)
        added["layer"] = layer_name
        added["color"] = _map_color(added, layer_name, rules)
        output_entities.append(added)
        stats["added_entities"] += 1
        if layer_name not in layer_names:
            output_layers.append(
                {
                    "name": layer_name,
                    "color": 7,
                    "line_type": "CONTINUOUS",
                    "frozen": False,
                    "locked": False,
                }
            )
            layer_names.add(layer_name)

    stats["output_entities"] = len(output_entities)

    if text_settings is not None:
        stats["text_replaced"] = apply_text_content_replacements(output_entities, text_settings)

    try:
        output_entities, rebuild_stats = rebuild_cad_dimensions(
            output_entities,
            dimension_settings,
            progress=progress,
            text_settings=text_settings,
        )
    except Exception:
        rebuild_stats = {
            "cad_dimensions": 0,
            "cad_linear_dimensions": 0,
            "cad_linear_detected": 0,
            "cad_linear_failed": 0,
            "cad_angular_dimensions": 0,
            "cad_radius_dimensions": 0,
            "cad_diameter_dimensions": 0,
            "cad_skipped": 0,
        }
    stats["cad_dimensions"] = rebuild_stats.get("cad_dimensions", 0)
    stats["cad_linear_dimensions"] = rebuild_stats.get("cad_linear_dimensions", 0)
    stats["cad_linear_detected"] = rebuild_stats.get("cad_linear_detected", 0)
    stats["cad_linear_failed"] = rebuild_stats.get("cad_linear_failed", 0)
    stats["cad_angular_dimensions"] = rebuild_stats.get("cad_angular_dimensions", 0)
    stats["cad_radius_dimensions"] = rebuild_stats.get("cad_radius_dimensions", 0)
    stats["cad_diameter_dimensions"] = rebuild_stats.get("cad_diameter_dimensions", 0)
    stats["cad_skipped"] = rebuild_stats.get("cad_skipped", 0)

    if progress:
        progress(1, 1, "正在处理尺寸端点形式...")
    output_entities, mark_stats = apply_dimension_marks(output_entities, dimension_settings)
    stats["dimension_lines"] = mark_stats["dimension_lines"]
    stats["angular_dimension_arcs"] = mark_stats.get("angular_dimension_arcs", 0)
    stats["arrows_added"] = mark_stats["arrows_added"]
    stats["ticks_added"] = mark_stats["ticks_added"]
    stats["dots_added"] = mark_stats.get("dots_added", 0)
    stats["pink_markers_removed"] = mark_stats["pink_markers_removed"]
    stats["output_entities"] = len(output_entities)

    return output_layers, output_entities, stats
