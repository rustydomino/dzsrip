# Agent instructions

When running tests, set the Playwright browser path and use the repository's
virtual-environment executables:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python
```

Use `.venv/bin/pytest` and `.venv/bin/python` for test and Python commands.

Unless the task includes a step involving screen capture, Playwright/Chromium
tests may be skipped. Continue to run relevant tests that do not require a
browser, and report any browser tests skipped rather than claiming a full-suite
pass. When the task involves screen capture, include the relevant
Playwright/Chromium tests.
