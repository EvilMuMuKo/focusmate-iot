# Agent Notes

- Verify with: `python3 -m compileall -q focusmate` and `PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v`.
- Hardware smoke test: `./scripts/probe.sh` when the STC32 USB device is attached.
- Never commit `config.local.json` or any ThingsPanel/MQTT credential material.
- Use `scripts/run.sh` to start the bridge; dashboard is bound to localhost by default.
