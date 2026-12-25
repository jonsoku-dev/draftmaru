# Maintenance verification

## Run a profile

```sh
python3 -B tools/maintenance.py check
python3 -B tools/maintenance.py verify --profile graph --out .draftmaru/evidence/local-graph
python3 -B tools/maintenance.py verify --profile cli --out .draftmaru/evidence/local-cli
python3 -B tools/maintenance.py verify --profile api --out .draftmaru/evidence/local-api
```

For before and after captures of the UI, use the same Chromium and fonts. Both checkouts must have the check for that screen.

```sh
python3 -B tools/maintenance.py verify --profile ui --base "$BASE_CHECKOUT" --out .draftmaru/evidence/panel
```

- The output folder must not exist before the run.
- Each profile works in its own temporary folder and leaves one file, `evidence.json`. It holds the results, the command to run again, a fingerprint of the source, and the size and SHA-256 of each output. Raw captures are deleted after the result.
- Each step gets its own temporary XDG configuration folder. So do the Node contract checks of `graph_governance.py verify` and the tests of `run_tests.py`. Run other tests and reproductions with `python3 -B tools/test_env.py COMMAND [ARG ...]`.
- `python3 -B tools/maintenance.py audit` lists the headings of the contribution rules and skills, comments in tracked Python files, and candidates for raw JSON decoding, with path and line.

In a PR, first state the screens you checked, the before and after result, and why anything failed or could not run.

## Single-source scan

`maintenance.py check` also runs [ssot_scan.py](../tools/ssot_scan.py). It finds values that are written a second time outside their owner. [ssot-scan.json](../tools/ssot-scan.json) holds the rules, owners, checked `mirrors` and exceptions. [ssot-baseline.json](../tools/ssot-baseline.json) holds the accepted debt, which is empty now (`entries: {}`).

| Rule | Owner | What it finds |
| --- | --- | --- |
| `loopback-literal`, `port-literal`, `network-timeout-literal` | `controlEndpoint` in `policy.json`, through [local_endpoint.py](../tools/local_endpoint.py) | `localhost` and `127.0.0.1`, default ports, timeouts of local HTTP and sockets |
| `control-route-literal` | `figma_control.py`, `local_endpoint.py`, `workspace_transport.js` | `/control/*` paths in other files |
| `private-atomic-writer` | [private_io.py](../tools/private_io.py) | Functions that implement `0600` or `os.replace` again |
| `vocabulary-literal` | Declared Python constants (`figma_control.SETUP_STEPS`) | Step values repeated outside the declaration |
| `timer-literal`, `inline-limit` | [runtime-limits.json](../library/runtime-limits.json) through [runtime_limits.py](../tools/runtime_limits.py), `WORKSPACE_PROFILE_POLICY`, `controlTransport`, `read-limits.json` or a named constant | JavaScript delays, and comparisons or `read()` limits of 1000 or more (hexadecimal code points are ignored) |
| `schema-id-spread` | [schema-ids.json](../library/schema-ids.json) through [schema_ids.py](../tools/schema_ids.py) | `draftmaru-*-vN` in two or more files |
| `mirror-drift`, `mirror-stale` | `mirrors` in `ssot-scan.json` and `schema-ids.json` | A JavaScript or panel copy that cannot import the original and differs from it, or is gone. The baseline never excuses this. |

Python is checked through its syntax tree, without docstrings. JavaScript and JSX are checked line by line, without comments. The baseline counts findings by rule, path and key. `check` fails when debt grows, and also when you fix debt without lowering the baseline.

```sh
python3 -B tools/ssot_scan.py summary              # findings per rule and new debt
python3 -B tools/ssot_scan.py scan --rule loopback-literal --path 'tools/*'
python3 -B tools/ssot_scan.py baseline --write     # lower the baseline after a fix; it refuses to grow
```

Use `baseline --write --allow-growth` only for the first baseline or a reviewed exception. It refuses `mirror-drift`, `mirror-stale` and `parse-error`. For a false alarm, add the rule, path, key and reason to `allow` in `ssot-scan.json` instead.

## Clean up verification output

| Output | At the end |
| --- | --- |
| Logs, raw captures, test ZIPs, installs and backups made by the run | Delete them from the temporary folder once the result is recorded |
| Worktrees made by the run | Check that they belong to the run and check their Git state, then use `git worktree remove PATH`. If a file must stay, find its owner first. |
| The base, the command to reproduce, observations and skip reasons | Keep them in the check definition in Git or in the PR description |
| Real Figma workspaces, existing user files, and a final ZIP that the user asked for | Not part of the cleanup. Their owners manage them. |

`maintenance.py verify` keeps temporary files and captures in a folder of its own and removes it after success, failure, timeout and cancellation. Never delete existing files by name or extension. If a forced stop or power failure interrupts the cleanup, find the paths that the run owned and remove only those.

## Reproduce a mutation failure

The `release` profile runs 6,000 graph cases and 4,000 journal cases. `tools/check.py` runs fewer. Run the profile after you change the graph or the journal. The journal check confirms that refused input leaves the file unchanged, that a repeated submission has no second effect, that cursors keep their order, and that pages stay separate. The evidence of a failure holds the command with its seed. Run it again to see the failing JSON and case number.

```sh
python3 -B tests/test_graph_properties.py --seed 92821 --trials 6000
python3 -B tests/test_journal_properties.py --seed 562 --count 4000
python3 -B tests/test_journal_properties.py --seed 562 --count 4000 --case 0
```

Valid input must pass in any order. Duplicate nodes, missing targets and format errors must be refused.

<a id="windows"></a>

## Check on Windows

`tools/check.py` cannot check Windows. Do this by hand on a Windows PC when you change the setup or the local server:

1. Follow [Windows](installation.md#windows) in the installation guide with the version that you want to check. In the Ubuntu window, run `python3 -B tools/quick_setup.py --skip-install --no-wait` from the repository. Exit code 2 means that only Figma is missing.
2. Keep the Ubuntu window open and run this in PowerShell 7. `401` or `403` shows that the server answers Windows.

   ```powershell
   (Invoke-WebRequest -Method Post -SkipHttpErrorCheck -Uri "http://localhost:43180/control/readiness" -Body '{}' -ContentType 'application/json').StatusCode
   ```

3. In Figma Desktop on Windows, import the manifest from the `\\wsl.localhost\` path and open the panel. It must connect.

## Correct a mistake

1. Record a failure that others can observe.
2. Fix it at the boundary in the product, then run the same input again.
3. When you replace an old instruction, enforce it in code where possible and name the check.
4. If a check cannot run for lack of data or permission, record the reason and the environment it needs.

## Verify the Figma panel graph

The [Graph SSoT and Code Quality Constitution 1.0.0](graph-governance-constitution.md), adopted in the [product constitution](../CONSTITUTION.md), applies to the panel first. The [panel graph](../library/panel-design/governance.json) declares the managed targets, their relations, how a change spreads and who verifies it. The [maintenance contract](../tools/maintenance-contract.json) owns the source boundaries and the paths of the offline files. The [boundary table](generated/panel-boundaries.md), the bundle generator and the panel loader use those paths.

```sh
npm --prefix panel-ui ci --ignore-scripts --no-audit --no-fund
python3 -B tools/graph_governance.py observe
python3 -B tools/graph_governance.py impact --base origin/main
python3 -B tools/graph_governance.py verify --base origin/main
python3 -B tools/graph_governance.py verify --base origin/main --json
```

Where the constitution says CI, `tools/check.py` does that work. It checks the commit that you push, in a clean copy, and changes nothing in it. Since 2026-12-25 no CI service runs. The obligations stay the same, but a push with `--no-verify` skips them, and GitHub blocks no merge.

| Check | Tool and scope |
| --- | --- |
| Panel dependencies and boundaries | esbuild 0.28.2 and the bundled Acorn 8.19.2. Blocks network access outside the control relay (`controlRelay.mjs`), and ways around the host. Reports bindings, imports and reachability from the entry point separately. |
| Contracts and types | Node tests of the panel boundary and design contracts. TypeScript 7.1.2 checks the SDK declarations and compilation. There is no type check or typed lint of the whole panel. |
| Generated files | A production build in a clean folder is compared with the submitted files. `tools/check.py` runs the same command on the commit that you push. |
| Format, CSS and JSON | Biome 2.6.11. Sorting imports is a separate local command. |
| JavaScript and React | Oxlint 1.99.0: correctness, unused local names, order of Hook calls, JSX keys and properties |
| Unused code | Knip 6.57.0, from the real entry point and the screen registry. Its default mode also covers development files and dependencies. |

After you change a value that the graph owns, regenerate what uses it, then run `verify` with a named base:

- panel bundle: `npm --prefix panel-ui run build`
- boundary table: `python3 -B tools/graph_governance.py write-doc`

Update this section when you change a policy or its explanation.

How to read the result:

- The check needs a result for the graph, structure, usage, generated files, contracts, tools, documentation, impact and current input. Missing evidence or a skipped test fails it.
- The impact report includes staged and uncommitted files, the earlier and current relations, and the real static uses. For the earlier state, it extracts the managed source of the base commit to a temporary folder. A package raised in `panel-ui/package.json` counts as a known change. If the installed version matches neither the old nor the new declaration, the result is unknown.
- A required direct call needs both the import and the call. If the analysis cannot tell the target of a call, the result is unknown.
- Reachability covers whole modules. It does not prove that a function, database or outside system is used. An unused candidate is never deleted automatically.
- A PR that changes the graph check, a generator, a hook, an ignore rule or an exception describes the failure that it reproduced. No check on GitHub repeats it.

### Pet room

`PetRoom.jsx` and the offline pet studio share `library/panel-design/petPack.js`, the only decoder for pet files. It needs no new package or network permission. The panel reaches device storage only when the current session and request ID match. The default images are compared with the hashes in `library/panel-design/pets/catalog.json`. Do not copy personal files into the repository or test fixtures.

Check the five default pets and the custom slot, the six backgrounds, applying and removing a skin, a rename after a restart, and the refusal of a damaged file. Check the connection and diagnosis on the laptop, and the selection and current page in the file cabinet. Reduced motion and speech bubble settings must not hide a connection error.

### Run one tool

```sh
npm --prefix panel-ui run format:check
npm --prefix panel-ui run lint:biome
npm --prefix panel-ui run lint:oxlint
npm --prefix panel-ui run lint:knip -- --json
```

Knip needs the whole project and its entry points, so do not pass it only the changed files. If only a test uses a production export, the graph names that symbol and its user. Typed Oxlint rules and the experimental React Compiler rules are off. Tool versions are exact, and `package-lock.json` fixes their dependencies.
