# Declare component properties

A design-system source file can declare native `BOOLEAN` visibility and `INSTANCE_SWAP` properties. `tools/design_system.py` keeps them in `resolved.json`. The reviewed `tools/figma_bridge.py` import then creates them on the component set, or on the main component when there is no set. Text properties and variant axes work as before.

## Declare the properties

Put `properties` beside the component's `variants`:

```json
{
  "properties": {
    "ShowLabel": {"type": "BOOLEAN", "target": "label", "default_value": true},
    "Symbol": {
      "type": "INSTANCE_SWAP",
      "target": "symbol",
      "default_value": {"component": "symbol", "variant": "circle"},
      "preferred_values": [
        {"component": "symbol", "variant": "circle"},
        {"component": "symbol", "variant": "square"}
      ]
    },
    "ShowSymbol": {"type": "BOOLEAN", "target": "symbol", "default_value": true}
  }
}
```

- A swap property creates a nested instance named `slot:<target>` in every main variant.
- `BOOLEAN.target` is `label` or one of the component's swap targets.
- Each target field has one binding.
- Defaults apply to every main variant.
- `preferred_values` guides Figma's picker. It does not limit which local component an instance can use.

A screen instance overrides the defaults with `property_values`:

```json
{
  "id": "example", "kind": "component", "component": "button",
  "variant": "default", "text": "Continue",
  "property_values": {
    "ShowLabel": false,
    "Symbol": {"component": "symbol", "variant": "square"}
  }
}
```

## Limits

- A property name cannot contain `#`, match a variant axis, or be `문구`, which is the name of the built-in text property.
- A swap reference must name a component variant in the same source file. Remote keys are not supported.
- Swap references cannot be recursive. This rule includes preferred values and instance overrides.
- An instance cannot override an undeclared property or select an arbitrary descendant.
- A preview expands to at most 512 component nodes per screen. A larger design fails before the tool creates the output directory.

## Previews

The HTML and SVG previews use the instance's `property_values`, or the component defaults. They hide disabled labels and slots, draw the selected swap component with its variant styles, and use the instance text for the label.

## Import and check

The minimal fixture is [`tests/fixtures/declared-component-properties.json`](../tests/fixtures/declared-component-properties.json). It has one button, two symbol variants, and instances with a hidden label and a hidden symbol. Compile it into a new directory:

```sh
python3 -B tools/design_system.py \
  --input tests/fixtures/declared-component-properties.json \
  --out /tmp/figma-component-properties-source
```

1. Compile the bridge plugin from that directory's `resolved.json`, its SHA-256, and the matching product graph and selection. Follow [the design JSON import](guide.md#design-json-import). The fixture gets no exception from the selection, graph, palette, or write checks.
2. Run the import in Figma and read the page back.
3. Check the property definitions and defaults on the main component or set, the `visible` and `mainComponent` references on the sublayers, the preferred keys, and each instance's values.
4. Import the same source again. The importer must reuse the page.

If Figma lacks a required API or does not keep a value, the import fails and rolls back its page, variables, and styles. A second import keeps valid overrides that a designer made on the page. When you compare a readback with the source, those edits appear as `changed` in `component_property_checks`.

Offline checks use a mock Plugin API, so they do not show that the import works in Figma:

```sh
python3 -B -m unittest discover -s tests -p 'test_declared_component_properties*.py'
node --test tests/test_declared_component_properties.cjs tests/test_rd01_import_axes_acceptance.cjs
```

Figma documents the underlying behavior in [Working with component properties](https://developers.figma.com/docs/plugins/working-with-component-properties/).
