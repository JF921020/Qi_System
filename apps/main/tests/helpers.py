"""Shared by main and ICmanage tests: run the browser calculation in Node."""

import json
import subprocess
from pathlib import Path

TESTS_DIR = Path(__file__).parent
BASE_STATE = json.loads((TESTS_DIR / "fixtures/legacy_results.json").read_text(encoding="utf-8"))[0]["input"]


def calculate_js(state, catalog):
    result = subprocess.run(
        ["node", str(TESTS_DIR / "js/calculation.cjs"), "--calculate"],
        input=json.dumps({"state": state, "catalog": catalog}),
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    return json.loads(result.stdout)
