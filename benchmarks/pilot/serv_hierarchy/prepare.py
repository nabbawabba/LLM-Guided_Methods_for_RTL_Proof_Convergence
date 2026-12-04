#!/usr/bin/env python3
"""Stage one pinned CIll SERV instruction case for the hierarchy pilot.

The accepted serv_insn_add preparation is reused read-only: the same pinned
CIll sources, the same wrapper/testbench port adaptation, and the same
load.tcl, serv.init and b0.tcl bytes. Per case only defines.sv names a
different riscv-formal spec model and the matching spec file is included, which
is exactly what CIll gen.sh varies. The executed instruction stream is not
restricted.

Two subcommands, both local file operations:
  vendor   copy the pinned riscv-formal spec files from a local checkout into
           vendor/, refusing any byte that does not match the pinned SHA-256
  stage    write one prepared case directory (fresh path only)
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parent / "serv_insn_add"
VENDOR = HERE / "vendor"
# Reused verbatim from the accepted pilot. diagnose.tcl is ADD-specific and is
# not staged here.
LEGACY_TCL = ("load.tcl", "b0.tcl")
ENVIRONMENT = ("load.tcl", "serv.init", "tb.sv", "wrapper.sv", "defines.sv", "rvfi_macros.vh")


def manifest():
    return json.loads((HERE / "manifest.json").read_text())


def legacy():
    """The accepted pilot's preparation helpers, pinned before anything executes.

    The bytes are read once, checked against the manifest pin, and those same
    bytes are compiled, so a modified legacy file is refused without running it.
    """
    path = LEGACY / "prepare.py"
    data = path.read_bytes()
    found = hashlib.sha256(data).hexdigest()
    if found != manifest()["legacy_prepare_sha256"]:
        raise ValueError(f"Legacy preparation {path} has SHA-256 {found}, not the pinned one")
    namespace = {"__name__": "serv_insn_add_prepare", "__file__": str(path)}
    exec(compile(data, str(path), "exec"), namespace)
    return namespace


def case_entry(case_id):
    for entry in manifest()["cases"]:
        if entry["case_id"] == case_id:
            return entry
    raise ValueError(f"Unknown hierarchy case: {case_id}")


def vendor_bytes(name):
    """A pinned spec file from vendor/, or from the legacy vendor/ for ADD and COPYING."""
    entry = manifest()["riscv_formal"]["vendor"][name]
    for directory in (VENDOR, LEGACY / "vendor"):
        path = directory / name
        if path.is_file():
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError(f"SHA-256 mismatch: {path}")
            return data
    raise FileNotFoundError(f"{name} is not vendored; run `prepare.py vendor` first")


def vendor(checkout):
    """Copy every pinned spec file from a local riscv-formal checkout, hash-checked."""
    VENDOR.mkdir(exist_ok=True)
    copied = []
    for name, entry in manifest()["riscv_formal"]["vendor"].items():
        data = (Path(checkout) / entry["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"] or len(data) != entry["bytes"]:
            raise ValueError(f"{entry['path']} in {checkout} does not match the pinned bytes")
        target = VENDOR / name
        if target.exists() and target.read_bytes() != data:
            raise ValueError(f"Refusing to overwrite a different {target}")
        target.write_bytes(data)
        copied.append(name)
    return copied


def stage(cill_exp, case_id):
    """The exact bytes of one prepared case, as a name -> bytes mapping."""
    helpers = legacy()
    entry = case_entry(case_id)
    insn = entry["insn"]
    spec = f"insn_{insn}.v"
    pins = json.loads((LEGACY / "manifest.json").read_text())["cill_exp"]
    sources = {}
    for path, expected in pins["sha256"].items():
        data = subprocess.check_output(
            ["git", "-C", str(cill_exp), "show", f"{pins['commit']}:{path}"]
        )
        sources[path] = helpers["require_hash"](data, expected, path)
    staged = {
        "defines.sv": helpers["replace_once"](
            sources["serv/boilerplate_insn/defines.sv"].decode(), "rvfi_xxxx", f"rvfi_insn_{insn}",
        ).encode(),
        "wrapper.sv": helpers["adapt_wrapper"](sources["serv/wrapper.sv"].decode()).encode(),
        "tb.sv": helpers["adapt_testbench"](sources["riscv-formal/tb.sv"].decode()).encode(),
        "rvfi_macros.vh": sources["riscv-formal/rvfi_macros.vh"],
        "rvfi_insn_check.sv": sources["riscv-formal/rvfi_insn_check.sv"],
        # The same one-line prefix CIll gen.sh writes before the spec body.
        spec: b'`default_nettype none `include "defines.sv"\n' + vendor_bytes(spec),
        "LICENSE.serv": sources["serv/LICENSE"],
        "COPYING.riscv-formal": vendor_bytes("COPYING.riscv-formal"),
    }
    # Same implicit-net-type treatment as the accepted pilot, same four files.
    for name in ("wrapper.sv", "tb.sv", "rvfi_insn_check.sv", spec):
        staged[name] = staged[name].replace(b"`default_nettype none", b"`default_nettype wire", 1)
    rtl = [Path(path).name for path in sources if path.startswith("serv/rtl/")]
    staged.update({name: sources[f"serv/rtl/{name}"] for name in rtl})
    order = rtl + [spec, "rvfi_insn_check.sv", "wrapper.sv", "tb.sv"]
    staged["design.sv"] = "".join(f'`include "{name}"\n' for name in order).encode()
    staged["serv.init"] = (LEGACY / "serv.init").read_bytes()
    for name in LEGACY_TCL:
        staged[name] = (LEGACY / name).read_bytes()
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in staged.items()}
    suite = manifest()
    staged["prepared.json"] = (json.dumps({"case_id": case_id, "sha256": hashes}, indent=2) + "\n").encode()
    staged["case.json"] = (json.dumps({
        "schema_version": 1, "case_id": case_id, "scope": suite["scope"],
        "original_targets": suite["original_targets"], "b0_script": "b0.tcl",
        "inputs": hashes, "environment": list(ENVIRONMENT), "settings": suite["settings"],
    }, indent=2) + "\n").encode()
    staged["hierarchy-case.json"] = (json.dumps({
        "suite_id": suite["suite_id"], "case": entry,
        "suite_manifest_sha256": hashlib.sha256((HERE / "manifest.json").read_bytes()).hexdigest(),
        "legacy_prepare_sha256": hashlib.sha256((LEGACY / "prepare.py").read_bytes()).hexdigest(),
        "this_prepare_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }, indent=2) + "\n").encode()
    return staged


def prepare(cill_exp, case_id, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"Output directory already exists: {output}")
    staged = stage(Path(cill_exp).resolve(strict=True), case_id)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as intermediate:
        path = Path(intermediate) / "prepared"
        path.mkdir()
        for name, data in staged.items():
            (path / name).write_bytes(data)
        path.rename(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    vend = commands.add_parser("vendor", help="Copy pinned spec files from a local checkout")
    vend.add_argument("--riscv-formal", type=Path, required=True)
    st = commands.add_parser("stage", help="Write one prepared case directory")
    st.add_argument("--cill-exp", type=Path, required=True, help="Existing CIll Git clone")
    st.add_argument("--case", required=True, choices=[c["case_id"] for c in manifest()["cases"]])
    st.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    try:
        if args.command == "vendor":
            print(json.dumps({"vendored": vendor(args.riscv_formal)}))
        else:
            print(json.dumps({"prepared": str(prepare(args.cill_exp, args.case, args.output))}))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Preparation failed: {error}\n")


if __name__ == "__main__":
    main()
