import argparse
import json

from .metrics import query_metrics
from .schemas import MetricQuery


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="不经过模型，直接核对指标查询。")
    parser.add_argument("--product", default="A")
    parser.add_argument("--start", default="2026-10-19")
    parser.add_argument("--end", default="2026-10-26", help="结束日期不包含当天")
    parser.add_argument("--group", default="operation_id")
    parser.add_argument("--operation")
    parser.add_argument("--equipment")
    args = parser.parse_args()
    try:
        query = MetricQuery(product_id=args.product, start_date=args.start,
                            end_date_exclusive=args.end, group_by=args.group,
                            operation_id=args.operation, equipment_id=args.equipment)
        print(json.dumps(query_metrics(query), ensure_ascii=False, indent=2))
    except Exception as error:
        raise SystemExit(f"查询未执行：{type(error).__name__}: {error}")
