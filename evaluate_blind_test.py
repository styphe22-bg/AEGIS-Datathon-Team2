import json, re
from pathlib import Path

def evaluate_register(alerts: list[dict], register_rows: list[dict]) -> dict:
    errors, matched = {}, set()
    for i, line in enumerate(register_rows):
        eid = str(line.get("error_id") or f"line-{i+1}")
        e = errors.setdefault(eid, {"error_id": eid, "series_id": line["series_id"], "periods": [], "expected": line.get("expected_anomaly", ""), "alerts": []})
        e["periods"].append(line["period"])
        codes = re.findall(r"AN0\d|VAL", e["expected"])
        for a in alerts:
            cov = a.get("periods") or ([a["period"]] if a.get("period") else [])
            if a.get("series_id") == line["series_id"] and line["period"] in cov and (not codes or a.get("anomaly_id") in codes):
                matched.add(a["alert_id"])
                if a["alert_id"] not in e["alerts"]:
                    e["alerts"].append(a["alert_id"])
    found = sum(1 for e in errors.values() if e["alerts"])
    return {
        "total_errors": len(errors),
        "found": found,
        "missed": len(errors) - found,
        "false_positives": max(0, len(alerts) - len(matched)),
        "precision": round(len(matched) / len(alerts), 6) if alerts else 0.0,
        "recall": round(found / len(errors), 6) if errors else 0.0,
    }
