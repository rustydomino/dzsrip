# Agent instructions

When running tests, set the Playwright browser path and use the repository's
virtual-environment executables:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python
```

Use `.venv/bin/pytest` and `.venv/bin/python` for test and Python commands.
