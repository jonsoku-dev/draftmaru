# Official Plugin API inventory

This is an offline declaration catalog, not an executor or a runtime support claim. No network request is made by the CLI.

- `source.json` pins the official MIT-licensed source by upstream commit, package version and SHA-256. All source files and their license are kept.
- `upstream-package.json` is the original package metadata.
- `index.json` is generated from that source with the AST and type checker of TypeScript 7.1.2.

## Search

Run from the repository root. Only Python is needed.

```sh
python3 -B tools/figma_api_inventory.py summary
python3 -B tools/figma_api_inventory.py search 'createVariable' --limit 10
python3 -B tools/figma_api_inventory.py search --owner RectangleNode --limit 0
python3 -B tools/figma_api_inventory.py nodes
python3 -B tools/figma_api_inventory.py route figma.currentUser --editor figma --permission currentuser
```

- `search` covers declarations, method overloads, properties, original JSDoc and source links. `--owner` resolves inherited mixins, including utility inheritance such as `Omit`.
- `nodes` lists concrete node interfaces and aliases, including `BaseNode`, `SceneNode` and `NodeType`. Namespace paths refer to official API objects. They are never bridge operation names or callable RPCs.
- `route` returns known blockers: documented editor restrictions, missing manifest permissions, and private or partner APIs. These are hints, not a complete policy. Without a blocker, still read the original documentation for editor, mode, capabilities, document access and version. Private declarations are listed for completeness and blocked for public routing.

No command opens Figma, runs code or certifies an implementation.

## Regenerate

This needs the development-only compiler dependency. The output is deterministic.

```sh
npm install --prefix library/figma-api --ignore-scripts --package-lock=false
python3 -B tools/figma_api_inventory.py generate
python3 -B tools/figma_api_inventory.py verify
FIGMA_API_TYPESCRIPT="$PWD/library/figma-api/node_modules/typescript/lib/tsc.js" python3 -B -m unittest discover -s tests -p test_figma_api_inventory.py -v
```

`--typescript /path/to/typescript/lib/tsc.js` uses an existing compiler. Any version other than 7.1.2 is rejected. Without `FIGMA_API_TYPESCRIPT`, the tests skip regeneration; all other catalog and CLI tests stay offline.

To update the pin, fetch the official declaration, license and package metadata at one full upstream commit, update every source hash and version in `source.json`, regenerate, read the diff and run the checks above. A declaration in the catalog is never product acceptance.

## Static coverage of the implementation

```sh
python3 -B tools/figma_api_inventory.py coverage > api-static-coverage.json
python3 -B tools/figma_api_inventory.py coverage --check-baseline
```

These commands use the same exact compiler. The baseline records source hashes and one status for every declaration member. `tools/check.py` runs `coverage --check-baseline`, which fails if a source hash or a member status changed. After an intended change to the bridge or recipes, read the full report, refresh it with `coverage --write-baseline`, and review `coverage-baseline.json` in the same diff.

The scanner parses the top-level bridge JavaScript, the compiled Design recipe entries and the generated recipe dispatcher. It ignores comments and examples inside strings. It recognizes dot access, optional chaining and bracket access with a static string.

| Status | Meaning |
| --- | --- |
| `qualified-static-reference` | A `figma.*` path in the code matches the declared namespace path. This includes guards, reads and calls. Receiver binding, reachability and overload selection are unresolved. |
| `unresolved-receiver-name-reference` | Only the member name appears, on another receiver. `object.resize()`, for example, does not establish `LayoutMixin.resize`. References rooted at `figma.currentPage` are also unresolved. |
| `no-static-reference` | Neither form appears in the scanned scope. Dynamic access, aliases or another path could still supply the behavior. |

Every row retains `implementation: unverified` and `runtime_acceptance: unverified`.
An ambiguous name can match several interfaces, and overloads count separately. So do not read the counts as a percentage of implemented APIs, working features or accepted requirements.
