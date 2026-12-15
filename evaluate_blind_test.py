import json
import re
from pathlib import Path

def _alert_code(alert: dict) -> str:
    return str(alert.get("anomaly_id") or alert.get("reason_code") or alert.get("code") or "")

def evaluate_register(alerts: list[dict], register_rows: list[dict]) -> dict:
    errors, matched = {}, set()
    for i, line in enumerate(register_rows):
        eid = str(line.get("error_id") or f"line-{i+1}")
        expected_str = str(line.get("expected_anomaly") or line.get("anomaly_id") or "")
        e = errors.setdefault(eid, {
            "error_id": eid,
            "series_id": line["series_id"],
            "periods": [],
            "expected": expected_str,
            "alerts": [],
        })
        e["periods"].append(line["period"])
        codes = re.findall(r"AN0\d|VAL", expected_str)
        for a in alerts:
            aid = str(a.get("alert_id") or "")
            cov = a.get("periods") or ([a["period"]] if a.get("period") else [])
            acode = _alert_code(a)
            if a.get("series_id") == line["series_id"] and line["period"] in cov and (not codes or acode in codes):
                if aid:
                    matched.add(aid)
                    if aid not in e["alerts"]:
                        e["alerts"].append(aid)
    found = sum(1 for e in errors.values() if e["alerts"])
    return {
        "total_errors": len(errors),
        "found": found,
        "missed": len(errors) - found,
        "false_positives": max(0, len(alerts) - len(matched)),
        "precision": round(len(matched) / len(alerts), 6) if alerts else 0.0,
        "recall": round(found / len(errors), 6) if errors else 0.0,
    }

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Blind evaluation of frozen alerts against error registry.")
    parser.add_argument("--alerts", required=True, help="Path to frozen alerts JSON file")
    parser.add_argument("--registry", required=True, help="Path to isolated error_registry.json file")
    args = parser.parse_args()
    raw_alerts = json.loads(Path(args.alerts).read_text(encoding="utf-8"))
    alerts_list = raw_alerts.get("alerts", raw_alerts) if isinstance(raw_alerts, dict) else raw_alerts
    reg_list = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    print(json.dumps(evaluate_register(alerts_list, reg_list), indent=2))
