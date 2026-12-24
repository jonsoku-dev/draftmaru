# Campaign evidence library

`tools/campaign_library.py` reads public Korean and Japanese sources in `library/campaigns.json` by category, and makes reusable check plans and an offline HTML catalog. Run it from the plugin root. It uses only the Python standard library and makes no external requests. The names of campaigns, games and companies belong to their owners, are cited only as sources, and imply no affiliation.

```sh
python3 -B tools/campaign_library.py list
python3 -B tools/campaign_library.py list --market KR --category prelaunch
python3 -B tools/campaign_library.py plan --category participation --market JP
python3 -B tools/campaign_library.py report --out /tmp/campaign-catalog-new.html
python3 -B tools/campaign_library.py --data /path/to/library.json list
```

Choose a category ID from `categories` in the output of `list`. `--data` also works after the subcommand.

- `list [--market KR|JP] [--category ID]` prints JSON with `version`, `captured_on`, `categories`, `sources` and `patterns`. It selects sources by market and category first, and returns only patterns that cite a remaining source. The `source_ids` of each pattern are limited to the selected sources too.
- `plan --category ID [--market KR|JP]` returns JSON for each pattern: `pattern_id`, observation, suggested application, limits, `evidence` (source ID, HTTPS URL, observed evidence, date) and concrete `checks`. The plan and each check have `status: "untested"` and `verification: "manual"`. Without matching sources, it returns an unverified plan with an empty pattern array.
- `report --out NEW.html` makes a standalone HTML file with filters for category, market and text, links to the sources, the derived patterns, and the plan JSON of the chosen category and market with a download. Search affects only the cards; the plan covers the whole category and market. All sources and patterns are readable without JavaScript. It refuses an existing file, a symlink and any output other than `.html`. The parent directory must exist.

Exit code `0` means success, `1` a data or file error, `2` wrong CLI use. `report` prints the created path and the real number of sources and patterns as JSON.

## Data contract

The top-level object has `version: 1`, the ISO date string `captured_on`, and the arrays `categories`, `sources` and `patterns`.

- **Category:** a unique `id` and a `name` string.
- **Source:** a unique `id`; `title`; an HTTPS `url` without credentials; `market` (`KR` or `JP`); the strings `type`, `evidence` and `observed`; and `categories`, an array of category IDs. The optional `visual` is an array of objects with a `surface` string and a nonempty `observations` string array. The source card shows it in an expandable record of visual observations.
- **Pattern:** a unique `id`; `title`; `category` (a category ID); `source_ids`; the strings `observation`, `application` and `limits`; and `checks`, a nonempty string array.

An ID uses letters, digits, underscores and hyphens, and starts with a letter or digit. Required text and reference arrays cannot be empty. A wrong or duplicate ID, reference or URL is refused before rendering. HTML and embedded JSON are escaped so that data never executes.

## What the evidence proves

A source observation proves that the source was read. It does not prove that a product succeeds, works or is accessible. A pattern is a hypothesis. Run the check plan on the target screen and feature, and record the real result, environment and evidence (screen or log) separately. The CLI and catalog do not update sources, run checks or give a passing status. Opening a source link needs a network connection.

A pattern can cite a source tagged with another category. The full list shows this in `cross_category_analogy_source_ids`, and the catalog marks it as an analogy from another category. A category plan contains only sources tagged with that category, with `relationship: "same_category_observation"` and `source_categories`. A pattern without a source observed in the same category is left out of the plan, so that nobody believes it was observed there.

`observation` in a plan is the synthesis of the whole original pattern, not a sentence rewritten for the market or category filter. `synthesis_scope` in the plan and in each pattern says so. The scope object of a pattern has the original category, all markets, all `source_ids` and `filtered: false`. `supporting_sources` keeps the ID, URL, market, category and evidence of every source of the synthesis, and `relationship` tells a same-category observation from `cross_category_analogy`. `evidence` contains only what matches the chosen category and market. For example, if the observation in a KR plan mentions a Japanese case, find that source in `supporting_sources` and do not read it as evidence for KR.

```sh
python3 -B -m unittest discover -s tests -p 'test_campaign_library.py'
```
