# Contributing

Use CPython 3.12 or newer and [uv](https://docs.astral.sh/uv/). Run the unit tests from the repository root.

```sh
uv run --with endstone==0.11.16 -m unittest discover -s tests
```

Build a wheel for server testing.

```sh
uv build --wheel
```

The wheel is written to `dist/`. Copy it to your test server's `plugins/` directory and start Endstone. Follow the [manual validation guide](docs/manual-validation.md) when a change affects the in-game appearance or plugin lifecycle.

When reporting a bug, include the ArmorHide, Endstone, and Bedrock Dedicated Server versions, the steps to reproduce it, and the relevant console output.

## Commit messages

Write commit subjects in English using Conventional Commits. Use an imperative verb and choose the prefix that describes the change.

```text
feat: select a packet layout for the server
fix: preserve compatible packet payloads
test: cover packet layout selection
docs: describe server compatibility
build: update the wheel build configuration
chore: release vX.Y.Z
```
