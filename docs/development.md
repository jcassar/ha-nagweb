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

## The card

`custom_components/nagweb/frontend/nagweb-card.js` is plain JavaScript with no build step and no library. Edit it
and reload the browser (with the cache off) after restarting Home Assistant. It reads `nagweb/subscribe`
(`websocket.py`), which sends every host and service after each poll. `frontend.py` serves the file and adds it to
every dashboard, with the integration's version in its URL, so browsers fetch the new one after an update.

[← Back to the README](../README.md)
