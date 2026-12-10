"""Session-time bracket for Jasper proofs from console.log (shared by G1/G2 extraction).
Jasper's IPF057 'proven in X s' and the property `time` are engine-local (since that engine's latest start on the
property). The '(@ t s)' stamps on engine 'Exited with Success' lines are ProofGrid session times. For each IPF057
line we return the last nonzero stamp before it (lower bound) and the first nonzero stamp after it (upper bound)."""
import re
STAMP = re.compile(r"Exited with Success \(@ ([\d.]+) s\)")
IPF = re.compile(r'^INFO \(IPF057\): \d+\.\d+\.(\S+): The property "([^"]+)" was proven in ([\d.]+) s\.')


def brackets(text):
    lines = text.splitlines()
    stamps = [(i, float(m.group(1))) for i, l in enumerate(lines) for m in [STAMP.search(l)] if m and float(m.group(1)) > 0]
    out = []
    for i, l in enumerate(lines):
        m = IPF.match(l)
        if not m:
            continue
        before = [t for j, t in stamps if j < i]
        after = [t for j, t in stamps if j > i]
        out.append({"engine": m.group(1), "property": m.group(2), "engine_local_seconds": float(m.group(3)),
                    "console_line": i + 1, "session_lower_s": max(before) if before else 0.0,
                    "session_upper_s": min(after) if after else None})
    return out
