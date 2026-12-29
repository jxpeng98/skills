Edit skills under `plugins/<plugin>/skills/`; the top-level `skills/` mirror is generated. Before finishing, run:

```sh
python scripts/sync_hermes_tap.py
python scripts/validate_plugins.py
python -m unittest discover -s tests
```
