# Agent Notes

- Verify with: `python3 -m compileall -q focusmate` and `PYTHONPATH=. ./.venv/bin/python -m unittest discover -s tests -v`.
- Scenario regression data: `python3 -m focusmate.simulation` regenerates `web/data/scenario_demos.json`.
- Stress benchmark: `PYTHONPATH=. python3 -m focusmate.benchmark --output web/data/stress_benchmark.json`.
- RoomPulse policy grid search: `PYTHONPATH=. python3 -m focusmate.policy_calibration --output web/data/policy_calibration.json` (about a minute).
- Hardware smoke test: `./scripts/probe.sh` when the STC32 USB device is attached.
- Browser checks require the bridge plus Chrome on CDP port 9222:
  - `node scripts/check_lab_browser.mjs --url http://127.0.0.1:8787/lab --out /tmp/focusmate-shots --width 1440 --height 1000`
  - `node scripts/check_dashboard_browser.mjs --url http://127.0.0.1:8787/ --out /tmp/focusmate-shots --width 1440 --height 1000`
- Use `scripts/run.sh` to start the bridge; dashboard is bound to localhost by default. `/` is the live hardware dashboard and `/lab` is the Scenario Intelligence Lab.
- Never commit `config.local.json`, `calibration.*.local.json`, annotations, or any ThingsPanel/MQTT credential material.
- Real annotated sessions belong in gitignored `annotations/`; collect with `scripts/collect_labeled_samples.sh` and evaluate with `python3 -m focusmate.replay`.
