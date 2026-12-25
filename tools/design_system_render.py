"""CSS, HTML, and SVG rendering helpers and family preview synthesis for design systems."""
import html
import math
from pathlib import Path
import re
import sys
import textwrap

from report_appearance import graphic, report_css


def _facade():
    mod = sys.modules.get('design_system')
    if mod is not None:
        return mod
    main = sys.modules.get('__main__')
    if main is not None and getattr(main, '__file__', None):
        if Path(main.__file__).resolve().name == 'design_system.py':
            return main
    import design_system as mod
    return mod


PREVIEW_NODE_LIMIT = 512
PREVIEW_DEPTH_LIMIT = 32


def _effects_css_declarations(effects):
    shadows = []
    filters = []
    backdrop_filters = []
    for item in effects or ():
        if item.get("visible", True) is False:
            continue
        etype = item.get("type")
        if etype in ("DROP_SHADOW", "INNER_SHADOW"):
            off = item.get("offset") or {}
            x = float(off.get("x", 0))
            y = float(off.get("y", 2))
            radius = float(item.get("radius", 0))
            spread = float(item.get("spread", 0))
            c = item.get("color") or {}
            r = max(0, min(255, round(float(c.get("r", 0)) * 255)))
            g = max(0, min(255, round(float(c.get("g", 0)) * 255)))
            b = max(0, min(255, round(float(c.get("b", 0)) * 255)))
            a = max(0.0, min(1.0, float(c.get("a", 0.2))))
            inset = "inset " if etype == "INNER_SHADOW" else ""
            shadows.append(f"{inset}{x:g}px {y:g}px {radius:g}px {spread:g}px rgba({r}, {g}, {b}, {a:g})")
        elif etype == "LAYER_BLUR":
            filters.append(f"blur({float(item.get('radius', 0)):g}px)")
        elif etype == "BACKGROUND_BLUR":
            backdrop_filters.append(f"blur({float(item.get('radius', 0)):g}px)")
    decls = []
    if shadows:
        decls.append(f"box-shadow: {', '.join(shadows)}")
    if filters:
        decls.append(f"filter: {' '.join(filters)}")
    if backdrop_filters:
        decls.append(f"backdrop-filter: {' '.join(backdrop_filters)}")
    return decls


def _resolve_token_value(design, token_path, explicit_mode=None):
    tokens = design["tokens"]
    if not explicit_mode:
        return tokens[token_path]["value"]
    curr = token_path
    for _ in range(32):
        tok = tokens[curr]
        vbm = tok.get("values_by_mode")
        if isinstance(vbm, dict) and explicit_mode in vbm:
            val = vbm[explicit_mode]
            if isinstance(val, dict) and "alias" in val:
                curr = val["alias"]
                continue
            return val
        if tok.get("alias"):
            curr = tok["alias"]
            continue
        return tok["value"]
    return tokens[token_path]["value"]


def changed_tokens(old, new):
    """Paths of the tokens that differ between two compiled designs, by themselves or through an alias in any mode."""
    before, after = old["tokens"], new["tokens"]
    modes = {mode for token in (*before.values(), *after.values()) for mode in token.get("values_by_mode") or {}}
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path) or
            any(_resolve_token_value(old, path, mode) != _resolve_token_value(new, path, mode) for mode in modes)}


def components_css(design):
    component_css = []
    for name, component in design["components"].items():
        extra_decls = []
        if component.get("layout") == "GRID" or "grid_columns" in component:
            extra_decls.append("display: grid")
            if "grid_columns" in component:
                extra_decls.append(f"grid-template-columns: repeat({int(component['grid_columns'])}, minmax(0, 1fr))")
        if component.get("wrap") is True:
            if not extra_decls:
                extra_decls.append("display: flex")
            extra_decls.append("flex-wrap: wrap")
        if "min_width" in component:
            extra_decls.append(f"min-width: {float(component['min_width']):g}px")
        if "max_width" in component:
            extra_decls.append(f"max-width: {float(component['max_width']):g}px")
        if "min_height" in component:
            extra_decls.append(f"min-height: {float(component['min_height']):g}px")
        if "max_height" in component:
            extra_decls.append(f"max-height: {float(component['max_height']):g}px")
        if component.get("effects"):
            extra_decls.extend(_facade()._effects_css_declarations(component["effects"]))
        for variant, styles in component["variants"].items():
            if "counter-gap" in styles:  # CSS has no counter-gap: the space between wrapped rows is row-gap.
                styles = {"row-gap": styles["counter-gap"], **{prop: token for prop, token in styles.items() if prop != "counter-gap"}}
            ordered = sorted(styles)
            padding_fields = {"padding", "padding-inline", "padding-block"}
            if "padding" in styles and any(prop in styles for prop in padding_fields - {"padding"}):
                padding_order = iter(prop for prop in styles if prop in padding_fields)
                ordered = [next(padding_order) if prop in padding_fields else prop for prop in ordered]
            decl_list = [f"{prop}: var({design['tokens'][styles[prop]]['css_name']})" for prop in ordered]
            if extra_decls:
                decl_list.extend(extra_decls)
            declarations = "; ".join(decl_list)
            component_css.append(f".{name}--{variant} {{ {declarations}; }}")
    return "\n".join(component_css) + "\n"


def component_preview(design, name, variant, label, overrides=None, budget=None, depth=0):
    """Resolve a bounded visible component tree from native property defaults and instance overrides."""
    if budget is None:
        budget = [0]
    budget[0] += 1
    if budget[0] > PREVIEW_NODE_LIMIT or depth >= PREVIEW_DEPTH_LIMIT:
        raise ValueError("component preview expansion exceeds its bound")
    definition = design["components"][name]
    properties = definition.get("properties", {})
    overrides = overrides or {}
    resolved_label = label
    label_visible = True
    slot_visibility = {}
    text_slots = []
    swaps = []
    for prop_id, prop in properties.items():
        has_override = prop_id in overrides
        value = overrides[prop_id] if has_override else prop["default_value"]
        if prop["type"] == "TEXT":
            if prop["target"] == "label":
                if has_override:
                    resolved_label = value
            else:
                text_slots.append((prop["target"], value))
        elif prop["type"] == "BOOLEAN":
            if prop["target"] == "label":
                label_visible = value
            else:
                slot_visibility[prop["target"]] = value
        else:
            swaps.append((prop["target"], value))
    visible_texts = [
        {"slot": slot, "text": text_val}
        for slot, text_val in text_slots
        if slot_visibility.get(slot, True)
    ]
    children = []
    for slot, reference in swaps:
        if not slot_visibility.get(slot, True):
            continue
        child_name, child_variant = reference["component"], reference["variant"]
        children.append({"slot": slot, "node": _facade().component_preview(
            design, child_name, child_variant, child_name, budget=budget, depth=depth + 1)})
    result = {
        "component": name,
        "variant": variant,
        "styles": definition["variants"][variant],
        "label": resolved_label if label_visible else None,
        "children": children,
    }
    if visible_texts:
        result["text_slots"] = visible_texts
    return result


def _preview_html(node, root=False):
    esc = html.escape
    identity = esc(node["component"] + "--" + node["variant"], quote=True)
    label = f'<span class="component-label">{esc(node["label"])}</span>' if node["label"] is not None else ""
    texts = "".join(
        f'<span class="component-text-slot" data-text-slot="{esc(item["slot"], quote=True)}">{esc(item["text"])}</span>'
        for item in node.get("text_slots", [])
    )
    children = "".join(f'<div class="component-slot" data-slot="{esc(child["slot"], quote=True)}">{_facade()._preview_html(child["node"])}</div>' for child in node["children"])
    return f'<div class="component-property-node {identity}"' + (' data-component-root="true"' if root else '') + f'>{label}{texts}{children}</div>'


def css_value(value):
    """A font name such as Source Sans 3 has a word that is not a CSS identifier, so it needs quotes."""
    return f'"{value}"' if isinstance(value, str) and re.search(r" (-?\d|-( |$))", value) else str(value)


def _changes_in_mode(tokens, path, mode):
    """A browser resolves var() where the property is written, so an alias must be written again in a mode that changes its target."""
    while path:
        if mode in (tokens[path].get("values_by_mode") or {}):
            return True
        path = tokens[path]["alias"]
    return False


def render(design, styled):
    esc = html.escape
    css = [":root {"] + [f"  {v['css_name']}: " + (f"var({design['tokens'][v['alias']]['css_name']})" if v['alias'] else css_value(v['value'])) + ";" for v in design["tokens"].values()] + ["}"]
    mode_names = list(design.get("token_modes") or [])
    discovered_modes = {
        m
        for v in design["tokens"].values()
        for m in (v.get("values_by_mode") or {})
        if m not in mode_names
    }
    for mode_name in [*mode_names, *sorted(discovered_modes)]:
        mode_lines = []
        for path, v in design["tokens"].items():
            if not _changes_in_mode(design["tokens"], path, mode_name):
                continue
            mval = (v.get("values_by_mode") or {}).get(mode_name, {"alias": v["alias"]})
            rhs = f"var({design['tokens'][mval['alias']]['css_name']})" if isinstance(mval, dict) and "alias" in mval else css_value(mval)
            mode_lines.append(f"  {v['css_name']}: {rhs};")
        if mode_lines:
            safe_mode = str(mode_name).replace("\\", "\\\\").replace('"', '\\"')
            css.extend([f'[data-mode="{safe_mode}"] {{', *mode_lines, "}"])
    pages = []
    for screen in design["screens"]:
        elements = []
        preview_budget = [0]
        for item in screen["elements"]:
            content = esc(item["text"])
            if item["kind"] == "heading":
                elements.append(f"<h2>{content}</h2>")
            elif item["kind"] == "text":
                elements.append(f"<p>{content}</p>")
            else:
                cls = esc(item["component"] + "--" + item["variant"], quote=True)
                definition = design["components"][item["component"]]
                if definition.get("properties"):
                    tree = _facade().component_preview(design, item["component"], item["variant"], item["text"],
                                             item.get("property_values"), preview_budget)
                    body = _facade()._preview_html(tree, root=True)
                    if item.get('target_screen'):
                        target = esc(item['target_screen'], quote=True)
                        elements.append(f'<a href="#{target}" class="component-property-link">{body}</a>')
                    else:
                        elements.append(body)
                    continue
                if item.get('target_screen'):
                    target = esc(item['target_screen'], quote=True)
                    elements.append(f'<a href="#{target}" class="component {cls}">{content}</a>')
                else:
                    elements.append(f'<div class="component {cls}">{content}</div>')
        mode_attr = f' data-mode="{esc(screen["explicit_mode"], quote=True)}"' if screen.get("explicit_mode") else ""
        pages.append(f'<section id="{esc(screen["id"], quote=True)}" aria-label="{esc(screen["title"], quote=True)}"{mode_attr}><small>{esc(screen["id"])}</small>{"".join(elements)}</section>')
    base = report_css("previewBase")
    preview_css = report_css("previewProperties")
    has_property_previews = any(design["components"][item["component"]].get("properties")
                                for screen in design["screens"] for item in screen["elements"] if item["kind"] == "component")
    extra_styles = ([preview_css] if has_property_previews else [])
    style = "\n".join(css + [base] + extra_styles + ([_facade().components_css(design)] if styled else [graphic('componentPreview')['plainButtonCss']]))
    return "<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><link rel=\"icon\" href=\"data:,\"><title>디자인 미리보기</title><style>" + style + "</style></head><body><h1>" + ("스타일 시안" if styled else "와이어프레임") + "</h1><main>" + "".join(pages) + "</main></body></html>\n", "\n".join(css) + "\n"


def render_svg(design, screen, styled):
    defaults = graphic("componentPreview")
    esc = html.escape
    max_svg_bottom = 2390 if "componentFamilies" in design else 630
    explicit_mode = screen.get("explicit_mode")
    body_parts = []
    y = 32
    budget = [0]
    for item in screen["elements"]:
        if item["kind"] == "component" and design["components"][item["component"]].get("properties"):
            tree = _facade().component_preview(design, item["component"], item["variant"], item["text"],
                                     item.get("property_values"), budget)
            component_markup, y = _facade()._render_component_svg(design, tree, y, styled, max_svg_bottom=max_svg_bottom, explicit_mode=explicit_mode)
            body_parts.extend(component_markup)
            continue
        styles = {}
        if styled and item["kind"] == "component":
            styles = design["components"][item["component"]]["variants"][item["variant"]]
        def get(prop, fallback):
            return _facade()._resolve_token_value(design, styles[prop], explicit_mode) if prop in styles else fallback
        def dimension(prop, fallback):
            return _facade().dimension_px(get(prop, fallback))
        padding = dimension("padding", "16px") if item["kind"] == "component" else 0
        padding_x = padding_y = padding
        for prop in styles:
            if prop == "padding": padding_x = padding_y = dimension(prop, "16px")
            elif prop == "padding-inline": padding_x = dimension(prop, "16px")
            elif prop == "padding-block": padding_y = dimension(prop, "16px")
        radius = dimension("border-radius", "0px")
        size = dimension("font-size", "22px" if item["kind"] == "heading" else "16px")
        font = get("font-family", "Inter")
        if size <= 0 or size > 96 or max(padding_x, padding_y) > 100 or radius > 180:
            raise ValueError(f"SVG style out of bounds: {screen['id']}")
        width = 312 - padding_x * 2
        if width < size:
            raise ValueError(f"SVG content too narrow: {screen['id']}")
        lines = textwrap.wrap(item["text"], width=max(1, int(width / size)), break_long_words=True) or [""]
        line_height = size * 1.5
        height = max(44, line_height * len(lines) + padding_y * 2)
        if y + height > max_svg_bottom:
            raise ValueError(f"screen exceeds SVG bounds: {screen['id']}")
        color = get("color", defaults["ink"])
        if item["kind"] == "component":
            fill, border = get("background", defaults["paper"]), get("border-color", defaults["border"])
            body_parts.append(f'<rect x="24" y="{y:g}" width="312" height="{height:g}" rx="{radius:g}" fill="{esc(str(fill), quote=True)}" stroke="{esc(str(border), quote=True)}"/>')
        for i, line in enumerate(lines):
            body_parts.append(f'<text x="{24 + padding_x:g}" y="{y + padding_y + size + i * line_height:g}" fill="{esc(str(color), quote=True)}" font-family="{esc(css_value(font), quote=True)}" font-size="{size:g}">{esc(line)}</text>')
        y += height + 8
    svg_height = max(640, math.ceil(y + 10)) if "componentFamilies" in design else 640
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="360" height="{svg_height:g}" viewBox="0 0 360 {svg_height:g}" role="img">',
        f'<rect width="360" height="{svg_height:g}" fill="{defaults["paper"]}"/>',
    ] + body_parts
    return "".join(parts) + "</svg>\n"


def _render_component_svg(design, root, y, styled, *, max_svg_bottom=630, explicit_mode=None):
    defaults = graphic("componentPreview")
    esc = html.escape
    parts = []

    def style_value(node, prop, fallback):
        token = node["styles"].get(prop) if styled else None
        return _facade()._resolve_token_value(design, token, explicit_mode) if token else fallback

    def dimensions(node):
        styles = node["styles"] if styled else {}
        padding = _facade().dimension_px(style_value(node, "padding", "16px"))
        px = py = padding
        for prop in styles:
            if prop == "padding": px = py = _facade().dimension_px(style_value(node, prop, "16px"))
            elif prop == "padding-inline": px = _facade().dimension_px(style_value(node, prop, "16px"))
            elif prop == "padding-block": py = _facade().dimension_px(style_value(node, prop, "16px"))
        size = _facade().dimension_px(style_value(node, "font-size", "16px"))
        radius = _facade().dimension_px(style_value(node, "border-radius", "0px"))
        if size <= 0 or size > 96 or max(px, py) > 100 or radius > 180:
            raise ValueError("SVG style out of bounds: component preview")
        return px, py, size, radius

    def measure(node, width):
        px, py, size, _radius = dimensions(node)
        content_width = width - 2 * px
        if content_width < size:
            raise ValueError("SVG component content too narrow")
        lines = textwrap.wrap(node["label"] or "", width=max(1, int(content_width / size)), break_long_words=True) if node["label"] is not None else []
        for slot_item in node.get("text_slots", []):
            lines.extend(textwrap.wrap(slot_item["text"] or "", width=max(1, int(content_width / size)), break_long_words=True) or [""])
        own_height = size * 1.5 * len(lines)
        child_heights = []
        for child in node["children"]:
            child_heights.append(measure(child["node"], width - 16))
        gap = 8 if child_heights and lines else 0
        return max(44, py * 2 + own_height + gap + sum(child_heights) + max(0, len(child_heights) - 1) * 8)

    def draw(node, x, top, width):
        px, py, size, radius = dimensions(node)
        height = measure(node, width)
        fill = style_value(node, "background", defaults["paper"])
        border = style_value(node, "border-color", defaults["border"])
        color = style_value(node, "color", defaults["ink"])
        font = style_value(node, "font-family", defaults["font"])
        parts.append(f'<rect x="{x:g}" y="{top:g}" width="{width:g}" height="{height:g}" rx="{radius:g}" fill="{esc(str(fill), quote=True)}" stroke="{esc(str(border), quote=True)}"/>')
        cursor = top + py
        has_own_copy = node["label"] is not None or bool(node.get("text_slots"))
        if node["label"] is not None:
            lines = textwrap.wrap(node["label"], width=max(1, int((width - 2 * px) / size)), break_long_words=True) or [""]
            for line in lines:
                parts.append(f'<text x="{x + px:g}" y="{cursor + size:g}" fill="{esc(str(color), quote=True)}" font-family="{esc(css_value(font), quote=True)}" font-size="{size:g}">{esc(line)}</text>')
                cursor += size * 1.5
        for slot_item in node.get("text_slots", []):
            lines = textwrap.wrap(slot_item["text"] or "", width=max(1, int((width - 2 * px) / size)), break_long_words=True) or [""]
            for line in lines:
                parts.append(f'<text x="{x + px:g}" y="{cursor + size:g}" fill="{esc(str(color), quote=True)}" font-family="{esc(css_value(font), quote=True)}" font-size="{size:g}">{esc(line)}</text>')
                cursor += size * 1.5
        if node["children"] and has_own_copy:
            cursor += 8
        child_width = width - 16
        child_x = x + 8
        for index, child in enumerate(node["children"]):
            if index:
                cursor += 8
            child_height = draw(child["node"], child_x, cursor, child_width)
            cursor += child_height
        return height

    width, x = 312, 24
    height = measure(root, width)
    if y + height > max_svg_bottom:
        raise ValueError("screen exceeds SVG bounds")
    draw(root, x, y, width)
    return parts, y + height + 8


def _graph_to_family_design(graph, raw_families):
    """Synthesize a validated design dict from a canonical graph carrying componentFamilies."""
    tokens = _facade()._clone_json(_facade().FAMILY_CONTRACT['tokens'])
    for role in graph.get("design_foundations", {}).get("roles", []):
        if role.get("kind") == "typography" and (role.get("native") or {}).get("type") == "STRING":
            val = role.get("value", "")
            if isinstance(val, str) and _facade().FONT.fullmatch(val):
                tokens["font"]["body"]["$value"] = val
                break
    components = {}
    for entry in raw_families:
        if not isinstance(entry, dict) or "id" not in entry or "axes" not in entry:
            raise ValueError("invalid componentFamilies entry in graph")
        cname = entry.get("component", entry["id"])
        variants = {}
        for vals in entry["axes"].values():
            if not isinstance(vals, list):
                raise ValueError("invalid axis values in graph componentFamilies")
            for vname in vals:
                fallback = _facade().FAMILY_CONTRACT['fallbackVariant']
                variants[vname] = {**fallback['base'], **fallback['states'].get(vname, {})}
        components[cname] = {"variants": variants}
    raw_instances = graph.get("family_instances") or graph.get("design_system", {}).get("family_instances") or []
    elements = []
    if raw_instances:
        for idx, inst in enumerate(raw_instances):
            if not isinstance(inst, dict):
                raise ValueError("invalid family_instances entry")
            el = {
                "id": inst.get("id", f"family-instance-{idx}"),
                "kind": "component",
                "component": inst["component"],
                "variant": inst["variant"],
                "text": inst.get("text", inst["component"]),
            }
            if "property_values" in inst:
                el["property_values"] = _facade()._clone_json(inst["property_values"])
            if "dom_source" in inst:
                el["dom_source"] = _facade()._clone_json(inst["dom_source"])
            elements.append(el)
    else:
        for entry in raw_families:
            cname = entry.get("component", entry["id"])
            first_v = next(iter(components[cname]["variants"]))
            elements.append({
                "id": f"default-{cname}",
                "kind": "component",
                "component": cname,
                "variant": first_v,
                "text": _facade().CANONICAL_COMPONENT_FAMILIES.get(entry["id"], {}).get("name", cname),
            })
    return {
        "version": 1,
        "tokens": tokens,
        "componentFamilies": _facade()._clone_json(raw_families),
        "components": components,
        "screens": [{
            "id": "graph-family-workbench",
            "title": "Graph component families",
            "trace": ["NF-01"],
            "elements": elements,
        }],
    }
