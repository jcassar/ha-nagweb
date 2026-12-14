# Development

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest --cov
```

The tests use `pytest-homeassistant-custom-component` against a mocked Web UI. GitHub Actions runs them with
`hassfest` and the HACS validation on every push.

[← Back to the README](../README.md)
