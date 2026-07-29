# Contributing

Bug reports and protocol evidence are welcome.

- Remove credentials, private endpoints, device identifiers, and bar codes
  before attaching logs or captures.
- Do not submit vendor binaries, decompiled vendor source, or copyrighted
  protocol PDFs.
- Keep live transport read-only by default. New write operations require
  captured evidence, strict validation, and write-back verification.
- Add tests for every decoding or transport change.

Run the checks before opening a pull request:

```bash
python -m pip install -e ".[test]"
python -m ruff check .
python -m pytest
```

Changes that affect packaging should also pass:

```bash
python -m build
python -m twine check dist/*
```
