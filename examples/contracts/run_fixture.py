"""Run the hand-written, shared-input contract capability fixture."""

import argparse
import hashlib
import json
from pathlib import Path

from civ.contracts import projection_sequence, read_witness, replay_outcome, replay_sequence
from civ.runner import run, tcl_string


FIXTURE = Path(__file__).resolve().parent


def property_status(result, name):
    if result["outcome"] != "completed":
        return "unknown"
    return next(
        (event["status"] for event in result["events"] if event.get("property") == name),
        "unknown",
    )


def run_fixture(timeout, jobs):
    options = {"timeout": timeout, "jobs": jobs}
    local = run(FIXTURE / "local.tcl", "contracts-local", **options)
    if local["outcome"] != "completed":
        raise RuntimeError(f"Local witness generation failed: {local['run_dir']}")
    evidence = Path(local["run_dir"])
    witnesses = {}
    for target in ("P_EQ", "P_NO_BOTH"):
        if property_status(local, f"local_cut.check_targets.{target}") != "cex":
            raise RuntimeError(f"Expected initialized local CEX for {target}: {evidence}")
        vcd = evidence / f"{target}.vcd"
        length = int((evidence / f"{target}.length").read_text())
        witnesses[target] = read_witness(vcd, target, length)

    # Keep the exact generated queries beside the source witnesses.
    replay_script = evidence / "replay.tcl"
    covers = {
        "REPLAY_EQ": replay_sequence("P_EQ", witnesses["P_EQ"]),
        "REPLAY_NO_BOTH": replay_sequence("P_NO_BOTH", witnesses["P_NO_BOTH"]),
        "LEFT_PROJECTION": projection_sequence("left", witnesses["P_EQ"]),
        "RIGHT_PROJECTION": projection_sequence("right", witnesses["P_EQ"]),
        "UNEXECUTED_REPLAY": replay_sequence("P_EQ", witnesses["P_EQ"]),
    }
    commands = [f"source {tcl_string(FIXTURE / 'fixture.tcl')}", "contract_setup connected"]
    for name, sequence in covers.items():
        commands.append(f"cover -name {name} {{{sequence}}}")
    commands.append("civ::record UNEXECUTED_REPLAY initialized_replay not_run")
    for name in ("REPLAY_EQ", "REPLAY_NO_BOTH", "LEFT_PROJECTION", "RIGHT_PROJECTION"):
        kind = "initialized_replay" if name.startswith("REPLAY_") else "diagnostic_projection"
        commands.append(f"civ::prove {name} {kind}")
    replay_script.write_text("\n".join(commands) + "\n", encoding="utf-8")

    provider = run(FIXTURE / "provider.tcl", "contracts-provider", **options)
    pair_status = property_status(provider, "provider_pair.PAIR")
    consumer = (
        run(FIXTURE / "consumer.tcl", "contracts-consumer", **options)
        if pair_status == "proven" else None
    )
    connected = run(FIXTURE / "connected.tcl", "contracts-original", **options)
    replay = run(replay_script, "contracts-replay", **options)
    results = {
        "local": local, "provider": provider, "consumer": consumer,
        "connected": connected, "replay": replay,
    }
    summary = {
        "fixture": "shared_input",
        "hand_written": True,
        "runs": {name: result["run_dir"] if result else None for name, result in results.items()},
        "source_sha256": {
            name: hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest()
            for name in ("shared_input.sv", "fixture.tcl")
        },
        "replay_status": {name: property_status(replay, name) for name in covers},
        "replay_outcomes": {name: replay_outcome(property_status(replay, name)) for name in covers},
        "checks": {
            "provider_left_proven": property_status(provider, "provider_pair.LEFT_MODEL") == "proven",
            "provider_right_proven": property_status(provider, "provider_pair.RIGHT_MODEL") == "proven",
            "provider_pair_proven": pair_status == "proven",
            "false_candidate_refuted": property_status(provider, "provider_pair.FALSE_PAIR") == "cex",
            "conditional_consumer_proven": bool(consumer) and property_status(
                consumer, "local_contracted.retained_design.check_targets.P_EQ"
            ) == "proven",
            "connected_p_eq_proven": property_status(connected, "connected.check_targets.P_EQ") == "proven",
        },
    }
    expected = {
        "REPLAY_EQ": "unsat", "REPLAY_NO_BOTH": "sat",
        "LEFT_PROJECTION": "sat", "RIGHT_PROJECTION": "sat",
        "UNEXECUTED_REPLAY": "unknown",
    }
    summary["passed"] = all(summary["checks"].values()) and summary["replay_outcomes"] == expected
    (evidence / "contract-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    summary = run_fixture(args.timeout, args.jobs)
    print(json.dumps(summary, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
