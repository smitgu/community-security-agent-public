# Testing Orrery

## Focused local trial checks

Run these commands from the checkout root with Python 3.13 or later and `.[demo,test]` installed in your
development environment. Leave `ORRERY_DATA_DIR` unset or point it to a fresh test directory so pytest
selects `none`. The checks use local fixtures and fixed replies.

- Launcher and stop behavior, the one-use browser link, and trial capability status.

  ```sh
  python -m pytest tests/test_trial.py tests/test_start_trial.py tests/test_trial_browser_binding.py tests/test_trial_status.py
  ```

- Per-run MCP tool scope, background work that waits in ACP mode, and which evidence the app can report.

  ```sh
  python -m pytest tests/test_mcp_tools.py tests/test_trial_background.py
  python -m pytest tests/test_evidence.py::test_acp_retrieves_app_tool_evidence_but_does_not_claim_web_capture
  ```

- Share preview and local publication.

  ```sh
  python -m pytest tests/test_trial_disclosure.py tests/test_trial_publication.py
  ```

- The banner, **What is missing** dialog, and model picker. Use a supported Node.js version and install the web dependencies in `app/web` first.

  ```sh
  npm --prefix app/web test -- test/installation-status.test.tsx
  ```

These are fixture checks. They do not verify a live model response, provider sign-in, harness permissions,
or data routing. See the [local trial guide](LOCAL_TRIAL.md) for the paths and their limits.
