#!/usr/bin/env python3
"""Compile a bounded local design system into CSS and inspectable previews."""
import sys
if __name__ == '__main__' and not __package__:
    import host_versions
    host_versions.use_environment()
    sys.modules.setdefault('design_system', sys.modules['__main__'])  # the split modules import this name

import argparse
from decimal import Decimal, ROUND_HALF_UP
import itertools
import json
import math
import re
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
import color_values
import graph_document
import native_schema
import private_io
import schema_ids
from figma_bridge import (
    CANONICAL_COMPONENT_FAMILIES, FAMILY_CONTRACT,
    dimension_px,
    reject_secret_like_text,
    validate,
    validate_component_properties,
    variable_value,
)

NAME = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")
ALIAS = re.compile(r"^\{([a-zA-Z0-9_.-]+)\}$")
COLOR = color_values.HEX_COLOR_RE
DIMENSION = re.compile(r"^(?:0|[0-9]+(?:\.[0-9]+)?)(?:px|rem)$")
FONT = re.compile(r"^[a-zA-Z][a-zA-Z0-9 -]*$")
PROPERTIES = {"background", "color", "border-color", "padding", "padding-inline", "padding-block", "gap", "row-gap", "column-gap", "counter-gap", "min-width", "max-width", "min-height", "max-height", "border-radius", "font-family", "font-size"}
PROPERTY_TYPES = {"background": "color", "color": "color", "border-color": "color", "padding": "dimension", "padding-inline": "dimension", "padding-block": "dimension", "gap": "dimension", "row-gap": "dimension", "column-gap": "dimension", "counter-gap": "dimension", "min-width": "dimension", "max-width": "dimension", "min-height": "dimension", "max-height": "dimension", "border-radius": "dimension", "font-family": "fontFamily", "font-size": "dimension"}
DOM_SOURCE_STRING_KEYS = {
    "selector", "control_selector", "tag", "input_type", "button_type",
    "name", "placeholder", "label_for", "help_id", "error_id",
    "aria_describedby", "fieldset_legend", "table_caption", "th_scope",
}
DOM_SOURCE_BOOL_KEYS = {"required", "disabled", "checked", "readonly"}
_DOM_SOURCE_ALL_KEYS = frozenset(DOM_SOURCE_STRING_KEYS) | frozenset(DOM_SOURCE_BOOL_KEYS)
_HTTP_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_PROP_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_HEX_FALLBACK_RE = color_values.HEX_COLOR_OPAQUE_RE
_OWNER_KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9._:-]{0,119}")
_ALLOWED_TOKEN_TYPES = frozenset({"color", "dimension", "number", "fontFamily"})
_TOKEN_LEAF_KEYS = frozenset({"$type", "$value", "$description", "$valuesByMode"})
_COLOR_DICT_KEYS = frozenset({"colorSpace", "components", "alpha", "hex"})
_DIM_DICT_KEYS = frozenset({"value", "unit"})
_ALLOWED_COMPONENT_KEYS = frozenset({"usage", "properties", "family", "layout", "swap_targets", "slots", "variant_axes", "grid_columns", "min_width", "max_width", "min_height", "max_height", "cartesian_variants", "wrap", "exposed_instances", "effects"})
_ALLOWED_COMPONENT_KEYS_WITH_VARIANTS = _ALLOWED_COMPONENT_KEYS | {"variants"}
_SCREEN_REQUIRED_KEYS = frozenset({"id", "title", "trace", "elements"})
_SCREEN_ALLOWED_KEYS = _SCREEN_REQUIRED_KEYS | {"annotation", "layout_grids", "effects", "explicit_mode"}
_ELEMENT_BASE_METADATA = frozenset({"id", "target_screen", "annotation", "action_id", "dom_source"})
_NON_COMPONENT_ELEMENT_REQUIRED = frozenset({"kind", "text"})
_NON_COMPONENT_ELEMENT_ALLOWED = _NON_COMPONENT_ELEMENT_REQUIRED | _ELEMENT_BASE_METADATA
_COMPONENT_ELEMENT_REQUIRED = frozenset({"kind", "text", "component", "variant"})
_COMPONENT_ELEMENT_ALLOWED = _COMPONENT_ELEMENT_REQUIRED | _ELEMENT_BASE_METADATA | {"property_values"}
_ALLOWED_FAMILY_KEYS = frozenset({"id", "version", "component", "layout", "axes", "properties", "usage"})
_ALLOWED_PROP_KEYS = frozenset({"id", "name", "type", "target", "targetKey", "default_value", "allowedFamilyIds", "preferred_values"})


_clone_json = graph_document.clone_json

from design_system_render import (
    _effects_css_declarations,
    _graph_to_family_design,
    _preview_html,
    _render_component_svg,
    _resolve_token_value,
    component_preview,
    components_css,
    render,
    render_svg,
)


def _validate_dom_source(dom_source, context):
    if not isinstance(dom_source, dict) or not dom_source:
        raise ValueError(f"dom_source must be a nonempty object in {context}")
    if not dom_source.keys() <= _DOM_SOURCE_ALL_KEYS:
        unknown = dom_source.keys() - _DOM_SOURCE_ALL_KEYS
        raise ValueError(f"unsupported dom_source fields in {context}: {', '.join(sorted(unknown))}")
    for key, val in dom_source.items():
        if key in DOM_SOURCE_STRING_KEYS:
            if not isinstance(val, str) or not val.strip() or len(val) > 512:
                raise ValueError(f"invalid dom_source.{key} in {context}")
            if _HTTP_URL_RE.search(val) is not None:
                raise ValueError(f"external URL forbidden in {context}.dom_source.{key}")
            reject_secret_like_text(val, f"{context}.dom_source.{key}")
        elif not isinstance(val, bool):
            raise ValueError(f"dom_source.{key} must be boolean in {context}")


def _compile_component_families(raw_families, components, screens):
    if not isinstance(raw_families, list) or not 1 <= len(raw_families) <= 32:
        raise ValueError("componentFamilies must be a nonempty list of at most 32 declarations")
    seen_ids = set()
    seen_components = {}
    normalized_families = []

    for entry in raw_families:
        if not isinstance(entry, dict) or not entry.keys() <= _ALLOWED_FAMILY_KEYS:
            raise ValueError("invalid componentFamilies entry")
        fid = entry.get("id")
        if not isinstance(fid, str) or fid not in CANONICAL_COMPONENT_FAMILIES:
            raise ValueError(f"unsupported component family: {fid!r}")
        if fid in seen_ids:
            raise ValueError(f"duplicate component family: {fid}")
        if type(entry.get("version")) is not int or entry["version"] != 1:
            raise ValueError(f"component family version must be 1: {fid}")
        spec = CANONICAL_COMPONENT_FAMILIES[fid]
        comp_name = entry.get("component", fid)
        if not isinstance(comp_name, str) or not NAME.fullmatch(comp_name):
            raise ValueError(f"invalid component name for family {fid}: {comp_name!r}")
        if comp_name in seen_components:
            raise ValueError(f"multiple component families cannot target the same component: {comp_name}")
        seen_ids.add(fid)
        seen_components[comp_name] = fid
        layout_mode = entry.get("layout", spec["layout"])
        if layout_mode not in ("VERTICAL", "HORIZONTAL", "GRID"):
            raise ValueError(f"invalid layout for family {fid}: {layout_mode!r}")
        if spec["required_layout"] and layout_mode != spec["required_layout"]:
            raise ValueError(f"component family {fid} requires {spec['required_layout']} layout")
        axes = entry.get("axes")
        if not isinstance(axes, dict) or not axes:
            raise ValueError(f"component family axes required: {fid}")
        cleaned_axes = {}
        seen_axis_values = set()
        for axis_name, values in axes.items():
            if (not isinstance(axis_name, str) or not NAME.fullmatch(axis_name)
                    or not isinstance(values, list) or not values or len(values) != len(set(values))):
                raise ValueError(f"invalid family axis: {fid}.{axis_name}")
            for val in values:
                if not isinstance(val, str) or not NAME.fullmatch(val) or val in seen_axis_values:
                    raise ValueError(f"invalid or duplicate family axis value: {fid}.{axis_name}.{val}")
                if axis_name == "state" and val not in spec["canonical_states"]:
                    raise ValueError(f"undeclared state value for family {fid}: {val}")
                seen_axis_values.add(val)
            cleaned_axes[axis_name] = list(values)
        raw_props = entry.get("properties", [])
        if not isinstance(raw_props, list) or len(raw_props) > 32:
            raise ValueError(f"component family properties must be a list of at most 32 items: {fid}")
        seen_prop_ids = set()
        norm_props = []
        axis_names = set(cleaned_axes) | {"Variant"}
        for prop in raw_props:
            if not isinstance(prop, dict) or not prop.keys() <= _ALLOWED_PROP_KEYS:
                raise ValueError(f"invalid property declaration in family {fid}")
            pid = prop.get("id")
            ptype = prop.get("type")
            if not isinstance(pid, str) or _PROP_ID_RE.fullmatch(pid) is None or pid == "문구":
                raise ValueError(f"invalid property id in family {fid}: {pid!r}")
            if pid in seen_prop_ids:
                raise ValueError(f"duplicate property id in family {fid}: {pid}")
            seen_prop_ids.add(pid)
            if ptype not in ("TEXT", "BOOLEAN", "INSTANCE_SWAP"):
                raise ValueError(f"unsupported property type in family {fid}.{pid}: {ptype!r}")
            t_key = prop.get("targetKey", prop.get("target"))
            if ("targetKey" in prop and "target" in prop and prop["targetKey"] != prop["target"]) or not isinstance(t_key, str) or _PROP_ID_RE.fullmatch(t_key) is None:
                raise ValueError(f"invalid targetKey in family {fid}.{pid}")
            pname = prop.get("name", pid)
            if not isinstance(pname, str) or not pname.strip() or "#" in pname or pname == "문구":
                raise ValueError(f"invalid property display name in family {fid}.{pid}")
            if pid in axis_names or pname in axis_names:
                raise ValueError(f"property name collides with variant axis in family {fid}.{pid}")
            norm_prop = {"id": pid, "name": pname, "type": ptype, "targetKey": t_key}
            if ptype == "TEXT":
                if "default_value" in prop:
                    if not isinstance(prop["default_value"], str):
                        raise ValueError(f"TEXT default_value must be string in {fid}.{pid}")
                    reject_secret_like_text(prop["default_value"], f"{fid}.{pid}.default_value")
                    norm_prop["default_value"] = prop["default_value"]
            elif ptype == "BOOLEAN":
                if "default_value" in prop:
                    if not isinstance(prop["default_value"], bool):
                        raise ValueError(f"BOOLEAN default_value must be boolean in {fid}.{pid}")
                    norm_prop["default_value"] = prop["default_value"]
            else:
                if t_key == "label":
                    raise ValueError(f"INSTANCE_SWAP targetKey cannot be label in {fid}.{pid}")
                allowed_fams = prop.get("allowedFamilyIds")
                if allowed_fams is None and fid == "table-row":
                    allowed_fams = ["table-cell"]
                if allowed_fams is not None:
                    if (not isinstance(allowed_fams, list) or not allowed_fams or len(allowed_fams) > 16
                            or any(not isinstance(af, str) or af not in CANONICAL_COMPONENT_FAMILIES for af in allowed_fams)):
                        raise ValueError(f"allowedFamilyIds must reference canonical families in {fid}.{pid}")
                    if fid == "table-row" and set(allowed_fams) != {"table-cell"}:
                        raise ValueError("table-row swap slots can only target table-cell")
                    norm_prop["allowedFamilyIds"] = list(dict.fromkeys(allowed_fams))
                if "default_value" in prop:
                    norm_prop["default_value"] = _clone_json(prop["default_value"])
                if "preferred_values" in prop:
                    norm_prop["preferred_values"] = _clone_json(prop["preferred_values"])
            norm_props.append(norm_prop)
        norm_entry = {
            "id": fid,
            "version": 1,
            "component": comp_name,
            "layout": layout_mode,
            "axes": cleaned_axes,
            "properties": norm_props,
        }
        if "usage" in entry:
            if not isinstance(entry["usage"], str) or not entry["usage"].strip():
                raise ValueError(f"usage must be nonempty text in family {fid}")
            norm_entry["usage"] = entry["usage"]
        normalized_families.append(norm_entry)

    family_to_comp = {item["id"]: item["component"] for item in normalized_families}
    elements_by_component = {}
    for screen in screens:
        for el in screen.get("elements", ()):
            if el.get("kind") == "component":
                elements_by_component.setdefault(el.get("component"), []).append(el)
    preview = []
    for item in normalized_families:
        fid = item["id"]
        comp_name = item["component"]
        if comp_name not in components:
            preview.append({
                "id": fid,
                "component": comp_name,
                "status": "unmapped",
                "layout": item["layout"],
                "main_count": 0,
                "instance_count": 0,
                "swap_targets": [],
                "preserved_overrides": [],
            })
            continue
        comp = components[comp_name]
        declared_values = [val for vals in item["axes"].values() for val in vals]
        if set(comp["variants"]) != set(declared_values):
            raise ValueError(f"undeclared or missing variant combinations on {comp_name}: expected {declared_values}, got {list(comp['variants'])}")
        attach_declared_axes(components, {comp_name: item["axes"]})
        comp["family"] = fid
        comp["layout"] = item["layout"]
        if "usage" in item and "usage" not in comp:
            comp["usage"] = item["usage"]
        comp_props = dict(comp.get("properties", {}))
        swap_targets_union = list(comp.get("swap_targets", []))
        for prop in item["properties"]:
            pid = prop["id"]
            ptype = prop["type"]
            target = prop["targetKey"]
            compiled_prop = {"type": ptype, "target": target}
            if prop["name"] != pid:
                compiled_prop["name"] = prop["name"]
            if ptype == "TEXT":
                compiled_prop["default_value"] = prop.get("default_value", comp_name if target == "label" else "")
            elif ptype == "BOOLEAN":
                compiled_prop["default_value"] = prop.get("default_value", True)
            else:
                allowed_fams = prop.get("allowedFamilyIds", [])
                allowed_comps = []
                for af in allowed_fams:
                    mapped_comp = family_to_comp.get(af, af)
                    if mapped_comp not in components:
                        raise ValueError(f"swap target family {af} for {fid}.{pid} is unmapped")
                    if mapped_comp not in allowed_comps:
                        allowed_comps.append(mapped_comp)
                    if mapped_comp not in swap_targets_union:
                        swap_targets_union.append(mapped_comp)
                if allowed_comps:
                    compiled_prop["allowed_components"] = allowed_comps
                if "default_value" in prop:
                    compiled_prop["default_value"] = _clone_json(prop["default_value"])
                elif allowed_comps:
                    first_c = allowed_comps[0]
                    first_v = next(iter(components[first_c]["variants"]))
                    compiled_prop["default_value"] = {"component": first_c, "variant": first_v}
                else:
                    raise ValueError(f"INSTANCE_SWAP property {fid}.{pid} requires default_value or mapped allowedFamilyIds")
                if "preferred_values" in prop:
                    compiled_prop["preferred_values"] = _clone_json(prop["preferred_values"])
                elif allowed_comps:
                    compiled_prop["preferred_values"] = [
                        {"component": ac, "variant": av}
                        for ac in allowed_comps
                        for av in components[ac]["variants"]
                    ]
            if pid in comp_props and comp_props[pid] != compiled_prop:
                raise ValueError(f"conflicting component property definition for {comp_name}.{pid}")
            comp_props[pid] = compiled_prop
        if comp_props:
            comp["properties"] = comp_props
        if swap_targets_union:
            comp["swap_targets"] = swap_targets_union
        direct_instances = elements_by_component.get(comp_name, ())
        preserved = sorted({
            f"{el.get('id', comp_name)}.{pk}"
            for el in direct_instances
            for pk in (el.get("property_values") or {})
        })
        preview.append({
            "id": fid,
            "component": comp_name,
            "status": "mapped",
            "layout": item["layout"],
            "main_count": len(comp["variants"]),
            "instance_count": len(direct_instances),
            "swap_targets": list(swap_targets_union),
            "preserved_overrides": preserved,
        })

    if any(row["status"] == "unmapped" for row in preview):
        overall_status = "unmapped"
    elif sum(row["instance_count"] for row in preview) > 0:
        overall_status = "ready"
        for row in preview:
            row["status"] = "ready"
    else:
        overall_status = "mapped"
    return normalized_families, overall_status, preview


def _normalize_token_value(kind, value, path):
    if isinstance(value, dict) and kind == "color":
        if not value.keys() <= _COLOR_DICT_KEYS or value.get("colorSpace") != "srgb" or not isinstance(value.get("components"), list) or len(value["components"]) != 3:
            raise ValueError(f"unsupported color value: {path}")
        if "hex" in value and (not isinstance(value["hex"], str) or _HEX_FALLBACK_RE.fullmatch(value["hex"]) is None):
            raise ValueError(f"invalid color fallback: {path}")
        channels = value["components"] + [value.get("alpha", 1)]
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 <= x <= 1 for x in channels):
            raise ValueError(f"invalid color components: {path}")
        # The bridge stores 8-bit hex; round each channel to the nearest byte.
        encoded = [int((Decimal(str(x)) * 255).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) for x in channels]
        value = "#" + "".join(f"{x:02x}" for x in (encoded if encoded[3] != 255 else encoded[:3]))
    elif isinstance(value, dict) and kind == "dimension":
        number = value.get("value")
        if value.keys() != _DIM_DICT_KEYS or value.get("unit") not in ("px", "rem") or not isinstance(number, (int, float)) or isinstance(number, bool) or not math.isfinite(number) or number < 0:
            raise ValueError(f"invalid dimension value: {path}")
        value = format(Decimal(str(number)), "f") + value["unit"]
    valid = ((kind == "color" and isinstance(value, str) and COLOR.fullmatch(value)) or
             (kind == "dimension" and isinstance(value, str) and DIMENSION.fullmatch(value)) or
             (kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)) or
             (kind == "fontFamily" and isinstance(value, str) and FONT.fullmatch(value)))
    if not valid:
        raise ValueError(f"invalid {kind} value: {path}")
    return value


def _validate_effects(effects, context):
    native_schema.validate_effects(effects, context, allow_hex_color=False, require_shadow_fields=False)


def compile_design(data):
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("design version must be 1")
    token_modes = None
    if "token_modes" in data and data["token_modes"] is not None:
        modes = data["token_modes"]
        if (not isinstance(modes, list) or not (1 <= len(modes) <= 16)
                or any(not isinstance(m, str) or not m.strip() or m != m.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in m) for m in modes)
                or len(set(modes)) != len(modes)):
            raise ValueError("invalid token_modes")
        token_modes = list(modes)
    raw = {}

    def collect(group, prefix=(), inherited=None):
        if not isinstance(group, dict) or not group:
            raise ValueError("token groups must be nonempty objects")
        group_type = group.get("$type", inherited)
        if group_type is not None and group_type not in _ALLOWED_TOKEN_TYPES:
            raise ValueError(f"invalid group type: {'.'.join(prefix)}")
        if "$description" in group and not isinstance(group["$description"], str):
            raise ValueError("description must be text")
        for key, item in sorted(group.items()):
            if key == "$type" or key == "$description":
                continue
            if not isinstance(key, str) or NAME.fullmatch(key) is None:
                raise ValueError(f"invalid token name: {key}")
            path = prefix + (key,)
            if isinstance(item, dict) and "$value" in item:
                kind = item.get("$type", group_type)
                if not item.keys() <= _TOKEN_LEAF_KEYS or kind not in _ALLOWED_TOKEN_TYPES or ("$description" in item and not isinstance(item["$description"], str)):
                    raise ValueError(f"invalid token: {'.'.join(path)}")
                entry = {"$type": kind, "$value": item["$value"]}
                if "$valuesByMode" in item:
                    vbm = item["$valuesByMode"]
                    if not isinstance(vbm, dict) or not vbm or any(not isinstance(mk, str) or not mk.strip() for mk in vbm):
                        raise ValueError(f"invalid token $valuesByMode: {'.'.join(path)}")
                    entry["$valuesByMode"] = vbm
                raw[".".join(path)] = entry
            else:
                collect(item, path, group_type)
    collect(data.get("tokens"))
    if not raw:
        raise ValueError("at least one token is required")
    resolved = {}
    visiting = set()
    css_names = set()
    for path in raw:
        name = "--" + path.replace(".", "-")
        if name in css_names:
            raise ValueError(f"CSS name collision: {name}")
        css_names.add(name)

    def resolve(path):
        if path in resolved:
            return resolved[path]
        if path in visiting:
            raise ValueError(f"cyclic alias: {path}")
        if path not in raw:
            raise ValueError(f"unknown token: {path}")
        visiting.add(path)
        token = raw[path]
        value = token["$value"]
        match = ALIAS.fullmatch(value) if isinstance(value, str) else None
        alias = match.group(1) if match else None
        if alias:
            target = resolve(alias)
            if target["type"] != token["$type"]:
                raise ValueError(f"alias type mismatch: {path} -> {alias}")
            value = target["value"]
        kind = token["$type"]
        value = _normalize_token_value(kind, value, path)
        values_by_mode = None
        if "$valuesByMode" in token:
            values_by_mode = {}
            for mode_name, mode_raw in token["$valuesByMode"].items():
                if token_modes is not None and mode_name not in token_modes:
                    raise ValueError(f"unknown token mode in {path}: {mode_name}")
                match_mode = ALIAS.fullmatch(mode_raw) if isinstance(mode_raw, str) else None
                if match_mode:
                    target_path = match_mode.group(1)
                    target = resolve(target_path)
                    if target["type"] != kind:
                        raise ValueError(f"alias type mismatch: {path}[{mode_name}] -> {target_path}")
                    values_by_mode[mode_name] = {"alias": target_path}
                else:
                    values_by_mode[mode_name] = _normalize_token_value(kind, mode_raw, f"{path}[{mode_name}]")
        visiting.remove(path)
        entry = {"type": kind, "value": value, "css_name": "--" + path.replace(".", "-"), "alias": alias}
        if values_by_mode is not None:
            entry["values_by_mode"] = values_by_mode
        resolved[path] = entry
        return resolved[path]
    for path in sorted(raw):
        resolve(path)
    resolved = dict(sorted(resolved.items()))
    raw_components = data.get("components")
    raw_screens = data.get("screens")
    if not isinstance(raw_components, dict) or not raw_components or not isinstance(raw_screens, list) or not raw_screens:
        raise ValueError("components and screens are required")
    components = _clone_json(raw_components)
    screens = _clone_json(raw_screens)
    classes = set()
    for name, component in components.items():
        if NAME.fullmatch(name) is None or not isinstance(component, dict) or not component.keys() <= _ALLOWED_COMPONENT_KEYS_WITH_VARIANTS:
            raise ValueError(f"invalid component: {name}")
        if "layout" in component and component["layout"] not in ("VERTICAL", "HORIZONTAL", "GRID"):
            raise ValueError(f"invalid component layout: {name}")
        if "grid_columns" in component and (type(component["grid_columns"]) is not int or component["grid_columns"] < 1):
            raise ValueError(f"invalid component grid_columns: {name}")
        if "wrap" in component and not isinstance(component["wrap"], bool):
            raise ValueError(f"invalid component wrap: {name}")
        for bound_key in ("min_width", "max_width", "min_height", "max_height"):
            if bound_key in component and (isinstance(component[bound_key], bool) or not isinstance(component[bound_key], (int, float)) or not math.isfinite(component[bound_key]) or component[bound_key] < 0):
                raise ValueError(f"invalid component {bound_key}: {name}")
        if "min_width" in component and "max_width" in component and component["min_width"] > component["max_width"]:
            raise ValueError(f"invalid component min_width/max_width: {name}")
        if "min_height" in component and "max_height" in component and component["min_height"] > component["max_height"]:
            raise ValueError(f"invalid component min_height/max_height: {name}")
        if "effects" in component:
            _validate_effects(component["effects"], name)
        if "cartesian_variants" in component:
            spec = component.pop("cartesian_variants")
            if not isinstance(spec, dict) or not isinstance(spec.get("axes"), dict) or not spec["axes"]:
                raise ValueError(f"invalid cartesian_variants: {name}")
            axes_spec = spec["axes"]
            axis_names = list(axes_spec)
            axis_lists = []
            total_combos = 1
            cleaned_axes = {}
            for axis_name in axis_names:
                vals = axes_spec[axis_name]
                if not isinstance(axis_name, str) or NAME.fullmatch(axis_name) is None or not isinstance(vals, list) or not vals or len(vals) != len(set(vals)):
                    raise ValueError(f"invalid cartesian axis: {name}.{axis_name}")
                for val in vals:
                    if not isinstance(val, str) or NAME.fullmatch(val) is None:
                        raise ValueError(f"invalid cartesian value: {name}.{axis_name}.{val}")
                total_combos *= len(vals)
                if total_combos > 64:
                    raise ValueError(f"cartesian_variants exceed 64 combinations: {name}")
                cleaned_axes[axis_name] = list(vals)
                axis_lists.append(vals)
            base_styles = spec.get("base") or {}
            axis_styles = spec.get("axis_styles") or {}
            overrides = spec.get("overrides") or {}
            if not isinstance(base_styles, dict) or not isinstance(axis_styles, dict) or not isinstance(overrides, dict):
                raise ValueError(f"invalid cartesian_variants styles: {name}")
            variants_dict = component.setdefault("variants", {})
            if not isinstance(variants_dict, dict):
                raise ValueError(f"invalid component: {name}")
            combo_map = {}
            for combo in itertools.product(*axis_lists):
                vname = "_".join(combo)
                if vname in combo_map:
                    raise ValueError(f"cartesian_variants give {vname} for {' + '.join(combo_map[vname].values())} and for {' + '.join(combo)}: {name}")
                merged = dict(base_styles)
                for axis_name, val in zip(axis_names, combo):
                    per_val = (axis_styles.get(axis_name) or {}).get(val)
                    if isinstance(per_val, dict):
                        merged.update(per_val)
                if isinstance(overrides.get(vname), dict):
                    merged.update(overrides[vname])
                variants_dict.setdefault(vname, merged)
                combo_map[vname] = dict(zip(axis_names, combo))
            component["cartesian_axes"] = {"axes": cleaned_axes, "map": combo_map}
        if "variants" not in component or not isinstance(component["variants"], dict) or not component["variants"]:
            raise ValueError(f"invalid component: {name}")
        if "usage" in component and (not isinstance(component["usage"], str) or not component["usage"].strip()):
            raise ValueError(f"usage description must be source text: {name}")
        for variant, styles in component["variants"].items():
            if NAME.fullmatch(variant) is None or not isinstance(styles, dict) or not styles:
                raise ValueError(f"invalid variant: {name}.{variant}")
            class_name = f"{name}--{variant}"
            if class_name in classes:
                raise ValueError(f"component class collision: {class_name}")
            classes.add(class_name)
            for prop, token in styles.items():
                if prop not in PROPERTIES or not isinstance(token, str) or token not in resolved:
                    raise ValueError(f"unknown property or token: {name}.{variant}.{prop}")
                if resolved[token]["type"] != PROPERTY_TYPES[prop]:
                    raise ValueError(f"property type mismatch: {name}.{variant}.{prop}")
        if "variant_axes" in component:
            attach_declared_axes(components, {name: component["variant_axes"]})
    seen = set()
    screen_ids = {screen.get("id") for screen in screens if isinstance(screen, dict) and isinstance(screen.get("id"), str)}
    element_ids = set()
    normalize_layout_grids = None
    for screen in screens:
        if not isinstance(screen, dict) or not (_SCREEN_REQUIRED_KEYS <= screen.keys() <= _SCREEN_ALLOWED_KEYS) or ("annotation" in screen and not isinstance(screen["annotation"], str)) or not isinstance(screen["id"], str) or NAME.fullmatch(screen["id"]) is None or screen["id"] in seen or not isinstance(screen["title"], str) or not isinstance(screen["trace"], list) or not screen["trace"] or not all(isinstance(x, str) and x for x in screen["trace"]) or not isinstance(screen["elements"], list) or not screen["elements"]:
            raise ValueError("invalid screen")
        seen.add(screen["id"])
        if "layout_grids" in screen:
            if normalize_layout_grids is None:
                from design_directions import normalize_layout_grids
            screen["layout_grids"] = normalize_layout_grids(screen["layout_grids"])
        if "effects" in screen:
            _validate_effects(screen["effects"], screen["id"])
        if "explicit_mode" in screen:
            explicit_mode = screen["explicit_mode"]
            if not isinstance(explicit_mode, str) or not explicit_mode.strip() or explicit_mode != explicit_mode.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in explicit_mode):
                raise ValueError(f"invalid explicit_mode: {screen['id']}")
            if token_modes is not None and explicit_mode not in token_modes:
                raise ValueError(f"unknown explicit_mode in {screen['id']}: {explicit_mode}")
        for element in screen["elements"]:
            if not isinstance(element, dict) or element.get("kind") not in ("heading", "text", "component") or not isinstance(element.get("text"), str):
                raise ValueError(f"invalid element in {screen['id']}")
            if any(key in element and (not isinstance(element[key], str) or not element[key]) for key in ("id", "target_screen", "annotation", "action_id")):
                raise ValueError(f"invalid element metadata in {screen['id']}")
            if "id" in element:
                if element["id"] in element_ids:
                    raise ValueError(f"duplicate element id: {element['id']}")
                element_ids.add(element["id"])
            if "target_screen" in element and element["target_screen"] not in screen_ids:
                raise ValueError(f"unknown target screen: {element['target_screen']}")
            if "dom_source" in element:
                _validate_dom_source(element["dom_source"], f"{screen['id']}.{element.get('id', 'element')}")
            if element["kind"] == "component":
                name, variant = element.get("component"), element.get("variant")
                if not (_COMPONENT_ELEMENT_REQUIRED <= element.keys() <= _COMPONENT_ELEMENT_ALLOWED) or name not in components or variant not in components[name]["variants"]:
                    raise ValueError(f"unknown component variant in {screen['id']}")
            elif not (_NON_COMPONENT_ELEMENT_REQUIRED <= element.keys() <= _NON_COMPONENT_ELEMENT_ALLOWED):
                raise ValueError(f"invalid element in {screen['id']}")
    if "variant_axes" in data:
        attach_declared_axes(components, data["variant_axes"])
    families_out = None
    if "componentFamilies" in data:
        families_out = _compile_component_families(data["componentFamilies"], components, screens)
    validate_component_properties(components, screens)
    result = {"version": 1, "tokens": resolved, "components": components, "screens": screens}
    if token_modes is not None:
        result["token_modes"] = token_modes
    if families_out is not None:
        norm_families, status, family_preview = families_out
        result["componentFamilies"] = norm_families
        result["status"] = status
        result["family_preview"] = family_preview
    return result


def attach_declared_axes(components, axes):
    """Record declared independent axes without creating missing combinations."""
    if not isinstance(axes, dict):
        raise ValueError("variant axes must be declared")
    for name, declared in axes.items():
        component = components.get(name)
        if not isinstance(component, dict) or not isinstance(component.get("variants"), dict):
            raise ValueError(f"variant axes require an existing component: {name}")
        if not isinstance(declared, dict) or not declared:
            raise ValueError(f"variant axes require declared values: {name}")
        seen = {}
        cleaned = {}
        for axis, values in declared.items():
            if not isinstance(axis, str) or not NAME.fullmatch(axis) or not isinstance(values, list) or not values or len(values) != len(set(values)):
                raise ValueError(f"invalid variant axis: {name}.{axis}")
            for value in values:
                if not isinstance(value, str) or value not in component["variants"] or value in seen:
                    raise ValueError(f"variant axis value must be one existing definition: {name}.{axis}.{value}")
                seen[value] = axis
            cleaned[axis] = list(values)
        component["variant_axes"] = cleaned
    return components


def compile_graph_component_families(
    source,
    *,
    owner_key="nf01.component-families",
    workbench_name="NF-01 · Component families workbench",
    position=None,
):
    """Compile a design or canonical graph with componentFamilies into a SemanticFamilyContract."""
    if not isinstance(source, dict):
        raise ValueError("source must be a design or graph object")
    if not isinstance(owner_key, str) or _OWNER_KEY_RE.fullmatch(owner_key) is None:
        raise ValueError("owner_key must be a bounded identifier")
    if not isinstance(workbench_name, str) or not workbench_name.strip() or len(workbench_name) > 120:
        raise ValueError("workbench_name must be bounded text")
    reject_secret_like_text(workbench_name, "workbench_name")
    layout = FAMILY_CONTRACT['native']['workbench']
    pos = {"x": layout['originX'], "y": layout['originY']} if position is None else dict(position)
    if (pos.keys() != {"x", "y"}
            or any(not isinstance(pos[k], (int, float)) or isinstance(pos[k], bool) or not math.isfinite(pos[k]) for k in ("x", "y"))):
        raise ValueError("position must be finite {x, y}")

    without_text = set()
    if "nodes" in source and "edges" in source and "screens" not in source:
        nested_design = source.get("component_families_design") or source.get("design_system", {}).get("family_design")
        if isinstance(nested_design, dict):
            design_input = nested_design
        else:
            raw_families = source.get("componentFamilies") or source.get("design_system", {}).get("componentFamilies")
            if not raw_families:
                raise ValueError("graph requires componentFamilies declaration")
            design_input = _graph_to_family_design(source, raw_families)
            declared = source.get("family_instances") or source.get("design_system", {}).get("family_instances") or []
            elements = design_input["screens"][0]["elements"]
            without_text = {element["id"] for idx, element in enumerate(elements) if idx >= len(declared) or "text" not in declared[idx]}
    else:
        design_input = source

    if "componentFamilies" not in design_input:
        raise ValueError("componentFamilies declaration required")
    first_token = next(iter(design_input.get("tokens", {}).values()), None)
    if isinstance(first_token, dict) and "css_name" in first_token and "value" in first_token:
        validate(design_input)
        if "family_preview" not in design_input or "status" not in design_input:
            components_copy = _clone_json(design_input["components"])
            norm_fams, st, prev = _compile_component_families(
                design_input["componentFamilies"], components_copy, design_input["screens"]
            )
            compiled = {
                **design_input,
                "components": components_copy,
                "componentFamilies": norm_fams,
                "status": st,
                "family_preview": prev,
            }
        else:
            compiled = design_input
    else:
        compiled = compile_design(design_input)

    if compiled.get("status") == "unmapped":
        raise ValueError("All declared componentFamilies must map to concrete components before native provisioning")

    tokens = compiled["tokens"]
    components = compiled["components"]
    families = compiled["componentFamilies"]
    comp_to_family = {item["component"]: item for item in families}
    comp_to_set_id = {item["component"]: f"{owner_key}/set:{item['id']}" for item in families}

    def variant_key_for(comp_name, variant_name):
        fid = comp_to_family[comp_name]["id"]
        return f"{owner_key}/variant:{fid}/{variant_name}"

    color_cache = {}
    dim_cache = {}

    def _token_color(token_path):
        cached = color_cache.get(token_path)
        if cached is None:
            cached = variable_value(tokens[token_path])[1]
            color_cache[token_path] = cached
        return dict(cached)

    def _token_dim(token_path):
        cached = dim_cache.get(token_path)
        if cached is None:
            cached = dimension_px(tokens[token_path]["value"])
            dim_cache[token_path] = cached
        return cached

    def resolve_style(styles_map):
        out = {
            "background": {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0},
            "color": {"r": 0.1255, "g": 0.1412, "b": 0.1647, "a": 1.0},
            "borderColor": {"r": 0.7804, "g": 0.8039, "b": 0.8314, "a": 1.0},
            "paddingTop": 8.0,
            "paddingRight": 12.0,
            "paddingBottom": 8.0,
            "paddingLeft": 12.0,
            "itemSpacing": 8.0,
            "cornerRadius": 0.0,
            "fontFamily": "Inter",
            "fontSize": 14.0,
        }
        for prop, token_path in styles_map.items():
            if prop == "background":
                out["background"] = _token_color(token_path)
            elif prop == "color":
                out["color"] = _token_color(token_path)
            elif prop == "border-color":
                out["borderColor"] = _token_color(token_path)
            elif prop == "padding":
                px = _token_dim(token_path)
                out["paddingTop"] = out["paddingRight"] = out["paddingBottom"] = out["paddingLeft"] = px
            elif prop == "padding-inline":
                px = _token_dim(token_path)
                out["paddingLeft"] = out["paddingRight"] = px
            elif prop == "padding-block":
                px = _token_dim(token_path)
                out["paddingTop"] = out["paddingBottom"] = px
            elif prop == "gap":
                out["itemSpacing"] = _token_dim(token_path)
            elif prop == "row-gap":
                out["gridRowGap"] = _token_dim(token_path)
            elif prop == "column-gap":
                out["gridColumnGap"] = _token_dim(token_path)
            elif prop == "counter-gap":
                out["counterAxisSpacing"] = _token_dim(token_path)
            elif prop == "min-width":
                out["minWidth"] = _token_dim(token_path)
            elif prop == "max-width":
                out["maxWidth"] = _token_dim(token_path)
            elif prop == "min-height":
                out["minHeight"] = _token_dim(token_path)
            elif prop == "max-height":
                out["maxHeight"] = _token_dim(token_path)
            elif prop == "border-radius":
                out["cornerRadius"] = _token_dim(token_path)
            elif prop == "font-family":
                out["fontFamily"] = tokens[token_path]["value"]
            elif prop == "font-size":
                out["fontSize"] = _token_dim(token_path)
        return out

    def allowed_components(cname, pid, prop):
        """A swap without a list allows what the design puts in it."""
        if "allowed_components" in prop:
            return prop["allowed_components"]
        used = [element["property_values"][pid] for screen in compiled["screens"] for element in screen["elements"]
                if element.get("component") == cname and pid in (element.get("property_values") or {})]
        return list(dict.fromkeys(ref["component"] for ref in [prop["default_value"], *prop.get("preferred_values", ()), *used]))

    deps = {item["component"]: {} for item in families}  # dicts, because a set has no fixed order
    for item in families:
        cname = item["component"]
        for pid, prop in components[cname].get("properties", {}).items():
            if prop["type"] == "INSTANCE_SWAP":
                for ac in allowed_components(cname, pid, prop):
                    if ac not in comp_to_family:
                        raise ValueError(f"Swap target {ac} must be a declared component family for workbench provisioning")
                    deps[cname][ac] = True

    ordered_families = []
    visited = set()
    def order_visit(cname):
        if cname in visited:
            return
        visited.add(cname)
        for dep in deps[cname]:
            order_visit(dep)
        ordered_families.append(comp_to_family[cname])
    for item in families:
        order_visit(item["component"])

    default_font_family = FAMILY_CONTRACT["tokens"]["font"]["body"]["$value"]
    for tok in tokens.values():
        if tok.get("type") == "fontFamily":
            default_font_family = tok["value"]
            break

    component_sets = []
    for item in ordered_families:
        fid = item["id"]
        cname = item["component"]
        comp = components[cname]
        spec = CANONICAL_COMPONENT_FAMILIES[fid]
        if item["layout"] == "GRID":
            raise ValueError(f"component family {fid} has layout GRID. A native workbench needs HORIZONTAL or VERTICAL")
        if len(item["axes"]) > 1:
            raise ValueError(f"component family {fid} has the axes {', '.join(item['axes'])}. A native workbench supports one axis for each family")
        for axis_name, allowed in spec["extra_axes"].items():
            for val in item["axes"].get(axis_name, ()):
                if val not in allowed:
                    raise ValueError(f"component family {fid} has an undeclared value for {axis_name}: {val}")
        axis_for_val = {
            val: axis_name
            for axis_name, vals in item["axes"].items()
            for val in vals
        }
        variants_out = []
        primary_label_default = CANONICAL_COMPONENT_FAMILIES[fid]["name"]
        for pid, cprop in comp.get("properties", {}).items():
            if cprop["type"] == "TEXT" and cprop["target"] == "label":
                primary_label_default = cprop["default_value"]
                break
        for vname, vstyles in comp["variants"].items():
            axis_name = axis_for_val[vname]
            variants_out.append({
                "key": variant_key_for(cname, vname),
                "variant": vname,
                "props": {axis_name: vname},
                "style": resolve_style(vstyles),
                "defaultLabel": primary_label_default,
            })
        props_out = []
        for pid, cprop in comp.get("properties", {}).items():
            reject_secret_like_text(cprop.get("name", pid), f"{cname}.{pid}.name")
            p_entry = {
                "id": pid,
                "name": cprop.get("name", pid),
                "type": cprop["type"],
                "targetKey": cprop["target"],
            }
            if cprop["type"] in ("TEXT", "BOOLEAN"):
                p_entry["defaultValue"] = cprop["default_value"]
            else:
                def_ref = cprop["default_value"]
                p_entry["allowedSetIds"] = [comp_to_set_id[ac] for ac in allowed_components(cname, pid, cprop)]
                p_entry["defaultValue"] = {
                    "setId": comp_to_set_id[def_ref["component"]],
                    "variantKey": variant_key_for(def_ref["component"], def_ref["variant"]),
                }
                p_entry["preferredValues"] = [
                    {
                        "setId": comp_to_set_id[pref["component"]],
                        "variantKey": variant_key_for(pref["component"], pref["variant"]),
                    }
                    for pref in cprop.get("preferred_values", [def_ref])
                ]
            props_out.append(p_entry)
        swap_set_ids = [comp_to_set_id[sc] for sc in comp.get("swap_targets", []) if sc in comp_to_set_id]
        swap_set_ids = list(dict.fromkeys(swap_set_ids + [set_id for prop in props_out for set_id in prop.get("allowedSetIds", ())]))
        component_sets.append({
            "id": comp_to_set_id[cname],
            "family": fid,
            "component": cname,
            "name": spec["name"],
            "layout": comp.get("layout", spec["layout"]),
            "axes": _clone_json(item["axes"]),
            "swapTargets": swap_set_ids,
            "variants": variants_out,
            "properties": props_out,
        })

    instances_out = []
    for screen in compiled["screens"]:
        for idx, element in enumerate(screen["elements"]):
            if element["kind"] != "component" or element["component"] not in comp_to_family:
                continue
            cname = element["component"]
            comp_props = components[cname].get("properties", {})
            el_id = element.get("id", f"{screen['id']}-el-{idx}")
            prop_vals = {} if el_id in without_text else {
                pid: element["text"] for pid, cprop in comp_props.items() if cprop["type"] == "TEXT" and cprop["target"] == "label"
            }
            for pid, raw_val in (element.get("property_values") or {}).items():
                cprop = comp_props[pid]
                if cprop["type"] in ("TEXT", "BOOLEAN"):
                    prop_vals[pid] = raw_val
                else:
                    prop_vals[pid] = {
                        "setId": comp_to_set_id[raw_val["component"]],
                        "variantKey": variant_key_for(raw_val["component"], raw_val["variant"]),
                    }
            reject_secret_like_text(element["text"], f"{el_id}.text")
            inst_entry = {
                "key": f"{owner_key}/instance:{el_id}",
                "elementId": el_id,
                "setId": comp_to_set_id[cname],
                "variantKey": variant_key_for(cname, element["variant"]),
                "name": element["text"][:80] or cname,
                "text": element["text"],
                "propertyValues": prop_vals,
            }
            if "dom_source" in element:
                inst_entry["domSource"] = _clone_json(element["dom_source"])
            instances_out.append(inst_entry)

    return {
        "schema": schema_ids.ID['semanticFamilyContract'],
        "version": 1,
        "mode": "additive-family-workbench",
        "ownerKey": owner_key,
        "workbench": {
            "frameKey": f"{owner_key}/workbench",
            "libraryKey": f"{owner_key}/library",
            "instancesFrameKey": f"{owner_key}/instances",
            "name": workbench_name,
            "position": pos,
            "font": {"family": default_font_family, "style": "Regular"},
        },
        "componentSets": component_sets,
        "instances": instances_out,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    args = parser.parse_args()
    try:
        if not args.input.is_file():
            raise ValueError("input must be a regular file")
        data = json.loads(args.input.read_text(encoding="utf-8"))
        design = compile_design(data)
        styled, css = render(design, True)
        wireframe, _ = render(design, False)
        outputs = {"resolved.json": json.dumps(design, ensure_ascii=False, indent=2) + "\n", "tokens.css": css, "components.css": components_css(design), "styled.html": styled, "wireframe.html": wireframe}
        for screen in design["screens"]:
            outputs[f"{screen['id']}-styled.svg"] = render_svg(design, screen, True)
            outputs[f"{screen['id']}-wireframe.svg"] = render_svg(design, screen, False)
        with private_io.new_folder(args.out):  # A pre-existing directory is never overwritten.
            for name, content in outputs.items():
                with (args.out / name).open("x", encoding="utf-8") as output:
                    output.write(content)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"design-system: {exc}\n")


if __name__ == "__main__":
    main()
