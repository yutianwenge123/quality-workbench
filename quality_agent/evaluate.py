"""--model 仅评测请求提取，不能代替端到端 Agent 效果评测。"""
import argparse
import json
from datetime import datetime

from .config import MODEL, ROOT
from .metrics import query_metrics
from .schemas import MetricQuery


def evaluate_data():
    checks = []
    for product, group, operation, equipment, expected in [
        ("A", "operation_id", None, None, {"S1": .95, "S2": .825}),
        ("A", "equipment_id", "S2", None, {"E1": .95, "E2": .70}),
        ("B", "operation_id", None, None, {"S1": .95, "S2": .95}),
    ]:
        result = query_metrics(MetricQuery(product_id=product, group_by=group,
                               operation_id=operation, equipment_id=equipment,
                               start_date="2026-10-19", end_date_exclusive="2026-10-26"))
        actual = {row["group_value"]: row["current_yield"] for row in result["rows"]}
        for key, value in expected.items():
            checks.append({"case": f"{product}/{operation}/{group}/{key}", "expected": value,
                           "actual": actual.get(key), "passed": abs(actual.get(key, -1) - value) < 1e-9})
    return {"kind": "data_checks_not_llm_quality", "passed": sum(item["passed"] for item in checks),
            "total": len(checks), "checks": checks}


def evaluate_intents():
    from .model import parse_intent
    cases = json.loads((ROOT / "evaluation" / "intent_cases.json").read_text(encoding="utf-8"))
    results = []
    for case in cases:
        try:
            actual = parse_intent(case["question"]).model_dump(mode="json")
            passed = all(actual.get(key) == value for key, value in case["expected"].items())
            results.append({**case, "actual": actual, "passed": passed})
        except Exception as error:
            results.append({**case, "passed": False, "error_type": type(error).__name__, "error": str(error)[:300]})
        print(case["id"], "完成", flush=True)
    return {"kind": "intent_extraction_only", "model": MODEL,
            "passed": sum(item["passed"] for item in results), "total": len(results), "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", action="store_true")
    args = parser.parse_args()
    result = evaluate_intents() if args.model else evaluate_data()
    output = ROOT / "outputs"
    output.mkdir(exist_ok=True)
    path = output / ("evaluation_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"kind": result["kind"], "passed": result["passed"], "total": result["total"],
                      "path": str(path)}, ensure_ascii=False, indent=2))
