# Development

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest --cov
```

The tests use `pytest-homeassistant-custom-component` against a mocked server. GitHub Actions runs them with
`hassfest` and the HACS validation on every push.

nagweb-api has its own tests, with nothing but pytest (`server/` has no other dependency):

```bash
pip install pytest
pytest server/tests
```

They run on Linux in GitHub Actions too, where they also write to a real FIFO, as Nagios's command pipe is.

[← Back to the README](../README.md)
