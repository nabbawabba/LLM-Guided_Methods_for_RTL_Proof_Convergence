#!/usr/bin/env python3
"""Stage the pinned CIll SERV ADD benchmark with explicit Jasper-visible inputs."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
PORTS = """\tinput wire [31:0] ibus_rdt,
\tinput wire ibus_ack,
\tinput wire [31:0] dbus_rdt,
\tinput wire dbus_ack,
"""


def require_hash(data: bytes, expected: str, name: str) -> bytes:
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {name}")
    return data


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r} in pinned source")
    return source.replace(old, new, 1)


def adapt_wrapper(source: str) -> str:
    source = replace_once(source, "\tinput reset,\n", "\tinput reset,\n" + PORTS)
    for line in source.splitlines(keepends=True):
        if "reg" in line and line.strip().endswith(
            ("ibus_rdt;", "ibus_ack;", "dbus_rdt;", "dbus_ack;")
        ):
            source = replace_once(source, line, "")
    return source


def adapt_testbench(source: str) -> str:
    source = replace_once(
        source,
        "\tinput clock, reset\n",
        "\tinput clock,\n" + PORTS.removesuffix(",\n") + "\n",
    )
    source = replace_once(
        source,
        ");\n\t`RVFI_WIRES",
        ");\n"
        "\t// Match the source fminit -seq reset 1,0 while sampling E in cycle 0.\n"
        "\treg reset = 1'b1;\n"
        "\talways @(posedge clock) reset <= 1'b0;\n"
        "\t`RVFI_WIRES",
    )
    wrapper = "\trvfi_wrapper wrapper (\n"
    return replace_once(
        source,
        wrapper,
        wrapper
        + "\t\t.ibus_rdt (ibus_rdt),\n"
        + "\t\t.ibus_ack (ibus_ack),\n"
        + "\t\t.dbus_rdt (dbus_rdt),\n"
        + "\t\t.dbus_ack (dbus_ack),\n",
    )


def prepare(cill_exp: Path, output: Path) -> None:
    manifest = json.loads((HERE / "manifest.json").read_text())
    ref = manifest["cill_exp"]
    sources = {}
    for path, expected in ref["sha256"].items():
        data = subprocess.check_output(
            ["git", "-C", str(cill_exp), "show", f"{ref['commit']}:{path}"]
        )
        sources[path] = require_hash(data, expected, path)

    for name, entry in manifest["riscv_formal"]["vendor"].items():
        sources[name] = require_hash(
            (HERE / "vendor" / name).read_bytes(), entry["sha256"], name
        )

    # The selected generator uses serv/wrapper.sv, not the similarly named
    # boilerplate wrapper from the same checkout.
    staged = {
        "defines.sv": replace_once(
            sources["serv/boilerplate_insn/defines.sv"].decode(),
            "rvfi_xxxx",
            "rvfi_insn_add",
        ).encode(),
        "wrapper.sv": adapt_wrapper(sources["serv/wrapper.sv"].decode()).encode(),
        "tb.sv": adapt_testbench(sources["riscv-formal/tb.sv"].decode()).encode(),
        "rvfi_macros.vh": sources["riscv-formal/rvfi_macros.vh"],
        "rvfi_insn_check.sv": sources["riscv-formal/rvfi_insn_check.sv"],
        "insn_add.v": b'`default_nettype none `include "defines.sv"\n' + sources["insn_add.v"],
        "LICENSE.serv": sources["serv/LICENSE"],
        "COPYING.riscv-formal": sources["COPYING.riscv-formal"],
    }
    # These pinned modules use implicit wire types in ANSI port declarations.
    # Their port widths and types are otherwise untouched.
    for name in ("wrapper.sv", "tb.sv", "rvfi_insn_check.sv", "insn_add.v"):
        staged[name] = staged[name].replace(b"`default_nettype none", b"`default_nettype wire", 1)
    rtl = [Path(path).name for path in sources if path.startswith("serv/rtl/")]
    staged.update({name: sources[f"serv/rtl/{name}"] for name in rtl})

    # A single compilation unit preserves the include guards and macro scope.
    rtl_and_harness = rtl + ["insn_add.v", "rvfi_insn_check.sv", "wrapper.sv", "tb.sv"]
    staged["design.sv"] = "".join(f'`include "{name}"\n' for name in rtl_and_harness).encode()
    staged["serv.init"] = (HERE / "serv.init").read_bytes()
    staged["load.tcl"] = (HERE / "load.tcl").read_bytes()
    staged["b0.tcl"] = (HERE / "b0.tcl").read_bytes()
    staged["diagnose.tcl"] = (HERE / "diagnose.tcl").read_bytes()
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in staged.items()}
    staged["prepared.json"] = (
        json.dumps({"case_id": manifest["case_id"], "sha256": hashes}, indent=2) + "\n"
    ).encode()
    case = {
        "schema_version": 1,
        "case_id": manifest["case_id"],
        "scope": manifest["scope"],
        "original_targets": [f"<embedded>::{name}" for name in manifest["targets"]],
        "b0_script": "b0.tcl",
        "inputs": hashes,
        "environment": [
            "load.tcl", "serv.init", "tb.sv", "wrapper.sv", "defines.sv", "rvfi_macros.vh",
        ],
        "settings": {
            "execution_mode": "serial",
            "engine_mode": "auto",
            "engine_jobs": 2,
            "prove_limit_seconds": 60,
            "watchdog_seconds": 120,
            "queue_timeout_seconds": 300,
        },
    }
    staged["case.json"] = (json.dumps(case, indent=2) + "\n").encode()

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as intermediate:
        path = Path(intermediate) / "prepared"
        path.mkdir()
        for name, data in staged.items():
            (path / name).write_bytes(data)
        path.rename(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cill-exp", type=Path, required=True, help="Existing CIll Git clone")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    try:
        prepare(args.cill_exp.resolve(), args.output.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Preparation failed: {error}\n")


if __name__ == "__main__":
    main()
