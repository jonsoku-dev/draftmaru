# Pinned Figma REST API inventory

This offline catalog covers all 59 operations of Figma's official [`rest-api-spec`](https://github.com/figma/rest-api-spec/tree/af027cd20aca8326a41115e4d15bbdf875158e81), OpenAPI version 0.47.0. The upstream specification is beta. A declaration does not prove runtime behavior, account access or a Draftmaru implementation.

| File | Content |
| --- | --- |
| `source.json` | Pinned commit, and hashes of the original YAML, the compressed source and the MIT license |
| `openapi.yaml.gz` | The exact upstream YAML, with a zero gzip timestamp |
| `LICENSE` | The unmodified upstream MIT license |
| `index.json` | Generated: methods, paths, operation IDs, parameter schemas for path, query and header, resolved request body schemas, security alternatives, OAuth scopes, declared account restrictions and links |

Rate limit tiers are `null` because this source declares none. Access notes are extracted from the descriptions, which are included in full.

## Search, templates and curl

Run from the repository root:

```sh
python3 -B tools/figma_rest_inventory.py search variables --method GET --limit 0
python3 -B tools/figma_rest_inventory.py search getFileNodes
python3 -B tools/figma_rest_inventory.py template getFileNodes
python3 -B tools/figma_rest_inventory.py template postComment
python3 -B tools/figma_rest_inventory.py curl getFileNodes --path file_key=YOUR_FILE_KEY --query ids=1:2,3:4
python3 -B tools/figma_rest_inventory.py curl postComment --path file_key=YOUR_FILE_KEY --body-file reviewed-comment.json --auth oauth
```

`search` and `template` need only the Python standard library, work offline, and
never read credentials or send HTTP requests.

- **`template`** prints a JSON draft with a named placeholder for every required parameter and an example request body. It includes the required body properties, or the optional ones if none is required. A union schema shows its first alternative. Read the included schema before use: the values are examples, not a validated or authorized request. Authentication alternatives and scopes are metadata; no credential headers are generated.
- **`curl`** prints a `shell_command` to copy and does not run it. Give the required path and query arguments, and a reviewed local JSON file for a required body. Optional query parameters are allowed. Parameter names must exist in the pinned operation, and values are URL encoded. A body file is checked only for valid JSON; you and Figma check the schema and business rules.

The command uses the declared method and reads the environment variable `FIGMA_TOKEN`, for `X-Figma-Token` (default) or OAuth Bearer. Set that variable privately in your shell before you run the reviewed command. Your account still needs the access, scopes and authorization for the action. The command disables curl configuration files, URL globbing and redirects, and allows only HTTPS.
Nothing evaluates or runs the returned command automatically.

## Regenerate

This needs PyYAML 6. After it is installed, no network is needed.

```sh
python3 -m pip install -r library/figma-rest/requirements.txt
python3 -B tools/figma_rest_inventory.py generate
python3 -B tools/figma_rest_inventory.py verify
python3 -B -m unittest discover -s tests -p test_figma_rest_inventory.py
```

`verify` checks the source and license hashes and that the regenerated index is byte-identical. These commands never download or update the source; change the pin deliberately as maintenance.
