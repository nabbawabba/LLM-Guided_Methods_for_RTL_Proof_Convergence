"""Guards over the RVFI macro header and the loader defines of a prepared SERV job.

`macro_pin` pins the bytes of the prepared `rvfi_macros.vh` and accepts only its
guarded default `RISCV_FORMAL_VALIDADDR` definition, with each address-guard
macro declared once across the compiled sources. `loader_defines` accepts only
the expected compilation defines of the prepared loader. Every check raises
`Refused` when it does not hold.
"""

from pathlib import Path
import re

from .generation import digest


MACRO_FILE = "rvfi_macros.vh"
MACRO_SHA256 = "e8c3933048eb64a0beef15f7541a451ae6b0ea9e51daf0ef7f7f2e81eca46d68"
# The pinned header's own guarded default is the definition the guard relies on.
# Any other definition, in that file or in any other compiled source, is a
# redefinition that could change the guard, so it fails closed.
MACRO_DEFAULT = "`define RISCV_FORMAL_VALIDADDR(addr) 1"
MACRO_DEFINITION = re.compile(r"`define[ \t]+RISCV_FORMAL_VALIDADDR\b[^\n]*")
# The address-guard macros the guarded assertions expand through.
ADDR_MACRO_NAME = re.compile(
    r"`define[ \t]+(rvformal_addr_(?:eq_io|valid|io|eq)|RISCV_FORMAL_(?:VALIDADDR|IOADDR))\b"
)
EXPECTED_DEFINES = ("FORMAL", "YOSYS_SLANG")
DEFINE_TOKEN = re.compile(r"\+define\+([A-Za-z_][A-Za-z0-9_]*)")


class Refused(ValueError):
    """A gate refused to continue. The job keeps whatever it already recorded."""


def loader_defines(job) -> tuple:
    """The effective compilation defines of the prepared loader, as written."""
    text = (Path(job) / "prepared" / "load.tcl").read_text(encoding="utf-8")
    found = tuple(DEFINE_TOKEN.findall(text))
    if found != EXPECTED_DEFINES:
        raise Refused(f"Prepared loader defines changed: {found}")
    return found


def macro_definitions(sources) -> dict:
    """Every RISCV_FORMAL_VALIDADDR definition line, per compiled source."""
    found = {}
    for name in sorted(sources):
        lines = [match.strip() for match in MACRO_DEFINITION.findall(sources[name])]
        if lines:
            found[name] = lines
    return found


def check_macro_definitions(definitions) -> dict:
    """Accept only the pinned header's own guarded default definition.

    The pinned header legitimately carries that default inside an `ifndef`, so
    that exact line in that exact file is expected. Any additional or different
    definition, there or in another compiled source, is refused.
    """
    allowed = {MACRO_FILE: [MACRO_DEFAULT]}
    if definitions != allowed:
        raise Refused(
            "Unexpected RISCV_FORMAL_VALIDADDR definitions outside the pinned "
            f"default: {definitions}"
        )
    return allowed


def macro_pin(job, sources) -> dict:
    """Pin the macro header bytes, then accept only its guarded default."""
    found = digest((Path(job) / "prepared" / MACRO_FILE).read_bytes())
    if found != MACRO_SHA256:
        raise Refused(f"{MACRO_FILE} digest changed: {found}")
    definitions = macro_definitions(sources)
    allowed = check_macro_definitions(definitions)
    # The guard expands through every address macro, so a second declaration of
    # any of them, in this file or another compiled source, is refused too.
    declared = [name for text in sources.values() for name in ADDR_MACRO_NAME.findall(text)]
    duplicated = sorted({name for name in declared if declared.count(name) > 1})
    if duplicated:
        raise Refused(f"Address guards declared more than once: {duplicated}")
    return {
        "file": MACRO_FILE, "sha256": found, "definitions": definitions,
        "allowed": allowed, "scanned_sources": sorted(sources),
        "effective_guard": "`rvformal_addr_valid(a)` reduces to 1",
    }
