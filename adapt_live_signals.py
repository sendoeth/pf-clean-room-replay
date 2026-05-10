#!/usr/bin/env python3
"""
adapt_live_signals.py — Bridge live /signals/latest to quickstart-compatible format.

Friction fix: The sovereign signal delivery endpoint returns a nested payload
with uppercase directions and no per-signal action/schema_version/producer_id.
The pf-consumer-quickstart expects a flat JSON array with lowercase direction
enum (bullish/bearish), action field, and schema_version per signal.

This adapter is the smallest fix to make live signals consumable by the
published consumer tooling without modifying either the producer or consumer.

Usage:
    curl -s http://84.32.34.46:8080/signals/latest | python3 adapt_live_signals.py > signals.json
    python3 adapt_live_signals.py --url http://84.32.34.46:8080/signals/latest -o signals.json
"""

import json
import sys
import urllib.request

DIRECTION_MAP = {
    "BULLISH": "bullish",
    "BEARISH": "bearish",
    "NEUTRAL": "bearish",  # NEUTRAL during SYSTEMIC = capital preservation = bearish posture
}

ACTION_MAP = {
    "BULLISH": "EXECUTE",
    "BEARISH": "EXECUTE",
    "NEUTRAL": "WITHHOLD",  # NEUTRAL signals should not be traded
}


def adapt_signal(sig, envelope):
    """Convert a sovereign signal to canonical schema format."""
    raw_dir = sig.get("direction", "NEUTRAL")
    gates = sig.get("policy_gates_applied", {})

    # Determine action from policy gates
    if gates.get("regime_filter") or gates.get("voi_filter"):
        action = "WITHHOLD"
    elif gates.get("weak_symbol"):
        action = "INVERT"
    else:
        action = ACTION_MAP.get(raw_dir, "WITHHOLD")

    return {
        "signal_id": sig["signal_id"],
        "producer_id": envelope.get("producer_id", "unknown"),
        "timestamp": sig["timestamp"],
        "symbol": sig["symbol"],
        "direction": DIRECTION_MAP.get(raw_dir, "bearish"),
        "confidence": sig["confidence"],
        "horizon_hours": sig.get("horizon_hours", 24),
        "action": action,
        "schema_version": "1.0.0",
        "regime_context": {
            "regime_id": sig.get("regime", envelope.get("regime", {}).get("state", "UNKNOWN")),
            "regime_confidence": sig.get("regime_confidence", 0) / 100.0
                if sig.get("regime_confidence", 0) > 1
                else sig.get("regime_confidence", 0),
            "proximity": sig.get("proximity", 0),
            "duration_days": sig.get("regime_duration_days", 0),
            "decision": "NO_TRADE" if action == "WITHHOLD" else "TRADE"
        }
    }


def main():
    url = None
    output = None

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--url" and i + 1 < len(args):
            url = args[i + 1]
            i += 2
        elif args[i] in ("-o", "--output") and i + 1 < len(args):
            output = args[i + 1]
            i += 2
        else:
            i += 1

    if url:
        with urllib.request.urlopen(url, timeout=10) as resp:
            envelope = json.loads(resp.read().decode())
    else:
        envelope = json.load(sys.stdin)

    published = envelope.get("signals", {}).get("published", [])
    suppressed = envelope.get("signals", {}).get("suppressed", [])

    adapted = []
    for sig in published + suppressed:
        adapted.append(adapt_signal(sig, envelope))

    result = json.dumps(adapted, indent=2)

    if output:
        with open(output, "w") as f:
            f.write(result)
        print(f"Adapted {len(adapted)} signals to {output}", file=sys.stderr)
    else:
        print(result)


if __name__ == "__main__":
    main()
