# Regression test apps

Atlas Workspace, Morrow Market, and Paper Room are three small multi-page apps for regression tests. They are not products. They do not test chat attachments or a real Figma file.

The seed is `20261111`. There are no payments, emails, accounts, or public posts. The mock server keeps no state and answers from the JSON it receives.

## Run the apps

Run these commands from the repository root:

```sh
python3 -B examples/regression-program/catalog.py
python3 -B -m unittest tests.test_regression_program_inputs tests.test_regression_program_apps
node --test tests/test_regression_program_apps.cjs
python3 -B examples/regression-program/server/serve.py --port 8765
```

Open `http://127.0.0.1:8765/atlas/sign-in`.

- `?signed=1&workspace=northwind` skips the sign-in and the workspace choice.
- `?omit=html` hides the HTML mockup section.

These tests check the screen model. They do not replace a visual check in both sizes, a readback from Figma, or an independent review.

## Photo and font cases

| Case | What it tests |
| --- | --- |
| `atlas/linked` | Missing assets |
| [positive-assets](html/positive-assets/README.md) | A real JPEG and a WOFF2 font that load |
| [css-assets](html/css-assets/README.md) | The same photo and font, linked only from CSS |
