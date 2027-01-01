"""Write the JSON Schemas of every tool, the plan and the workflow file to packages/schemas/json."""

import json
from pathlib import Path

from backend.execution.plan import Plan
from backend.execution.workflows import WorkflowFile
from backend.tools.registry import REGISTRY

OUT = Path(__file__).parents[1] / "packages" / "schemas" / "json"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {"tools": [t.describe() for t in REGISTRY.values()], "plan": Plan.model_json_schema(), "workflow-file": WorkflowFile.model_json_schema()}
    for name, body in files.items():
        (OUT / f"{name}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", "utf-8")


if __name__ == "__main__":
    main()
