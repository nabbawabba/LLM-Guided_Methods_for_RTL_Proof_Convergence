"""Reviewed provider-pair native cut boundary and trace projection."""

from dataclasses import dataclass

from .contract_flow import StructuralTransfer
from .facts import ProofContext
from .structural_transfer import LOADER_PIN, SOURCE_PINS


INSTANCE = "original_providers"
TASK = "<embedded>"
INPUTS = ("clk", "rst", "shared")
OUTPUTS = ("left", "right")
FREE_INPUTS = ("clk", "rst", "shared", "tag")
CLOCK_CONFIG = "clocks clk configuration {{clk clk 1 1}} none false clock_declared true"
CUT_RATE = "default fastest clock, posedge clk"
NATIVE_SCOPE = "reviewed_native_stopat:" + INSTANCE
TARGET_PREFIX = "connected.check_targets."
# Only the two audited provider-pair fixtures were reviewed for this boundary.
# The Gray stress template keeps its local cut and is out of native-cut scope.
SUPPORTED_TEMPLATES = ("sequential-provider-pair", "stateless-provider-pair")


@dataclass(frozen=True)
class BoundaryPort:
    name: str
    direction: str
    width: int
    equivalent_nets: tuple[str, ...]


@dataclass(frozen=True)
class NativeBoundary:
    instance: str
    task: str
    ports: tuple[BoundaryPort, ...]
    clock_configuration: str
    cut_rate: str
    original_free_inputs: tuple[str, ...]
    cut_stopats: tuple[str, ...]


@dataclass(frozen=True)
class NativeCutTransfer:
    """Typed composition of provider projection and the reviewed native cut."""

    provider_projection: StructuralTransfer
    native_context: ProofContext
    boundary: NativeBoundary
    structural_rules: tuple[str, ...]
    kind: str = "native_cut_structural_transfer"


def parse_boundary(events, instance=INSTANCE):
    if instance != INSTANCE:
        raise ValueError("Only the reviewed provider-pair instance may be cut")
    metadata = [event for event in events if event.get("event") == "native_boundary"]
    if len(metadata) != 1:
        raise ValueError("Expected exactly one native cut boundary")
    record = metadata[0]
    required = {
        "instance": INSTANCE, "task": TASK, "module": "provider_pair",
        "clock_config": CLOCK_CONFIG, "task_clock": "", "fastest_clocks": "clk",
        "parameters": "", "env_stopats": "", "stopats_before": "",
        "stopats_after": INSTANCE,
    }
    if any(record.get(key) != value for key, value in required.items()):
        raise ValueError("Unexpected native task, clock, parameter, or stopat configuration")
    if (
        tuple(sorted(record.get("inputs", "").split())) != INPUTS
        or tuple(sorted(record.get("outputs", "").split())) != OUTPUTS
        or tuple(sorted(record.get("free_inputs", "").split())) != FREE_INPUTS
        or set(record.get("all_after", "").split()) != {*FREE_INPUTS, INSTANCE}
    ):
        raise ValueError("Native cut changes the reviewed input/output roster")
    ports = []
    rows = [event for event in events if event.get("event") == "native_port"]
    for name in INPUTS + OUTPUTS:
        matching = [row for row in rows if row.get("name") == name]
        direction = "input" if name in INPUTS else "output"
        if len(matching) != 1:
            raise ValueError(f"Expected one metadata record for {name}")
        row = matching[0]
        equivalent = tuple(row.get("equivalent", "").split())
        full_name = f"{INSTANCE}.{name}"
        if (
            row.get("instance") != INSTANCE or row.get("direction") != direction
            or row.get("width") != "1" or row.get("parent_width") != "1"
            or not {name, full_name} <= set(equivalent)
            or (direction == "output" and {"clk", "rst"} & set(equivalent))
        ):
            raise ValueError(f"Unreviewed direction, width, or net mapping for {name}")
        ports.append(BoundaryPort(name, direction, 1, equivalent))
    if len(rows) != len(ports):
        raise ValueError("Unexpected boundary port or hidden referenced signal")
    return NativeBoundary(
        INSTANCE, TASK, tuple(ports), CLOCK_CONFIG, CUT_RATE, FREE_INPUTS, (INSTANCE,),
    )


def reviewed_boundary(boundary) -> bool:
    """Re-check the typed shape `parse_boundary` accepts before any transfer."""
    if not isinstance(boundary, NativeBoundary) or (
        boundary.instance, boundary.task, boundary.clock_configuration, boundary.cut_rate,
        boundary.original_free_inputs, boundary.cut_stopats,
    ) != (INSTANCE, TASK, CLOCK_CONFIG, CUT_RATE, FREE_INPUTS, (INSTANCE,)):
        return False
    if not isinstance(boundary.ports, tuple) or not all(
        isinstance(port, BoundaryPort) for port in boundary.ports
    ):
        return False
    if tuple(port.name for port in boundary.ports) != INPUTS + OUTPUTS:
        return False
    for port in boundary.ports:
        nets = set(port.equivalent_nets)
        if (
            port.width != 1
            or port.direction != ("input" if port.name in INPUTS else "output")
            or not {port.name, f"{INSTANCE}.{port.name}"} <= nets
            or (port.direction == "output" and {"clk", "rst"} & nets)
        ):
            return False
    return True


def normalized_trace(original: bytes) -> bytes:
    """Retarget only the reviewed top scope for the existing replay reader."""
    lines = original.splitlines(keepends=True)
    scopes = [index for index, line in enumerate(lines) if line.lstrip().startswith(b"$scope ")]
    if not scopes or lines[scopes[0]].strip() != b"$scope module connected $end":
        raise ValueError("Expected the connected native trace root")
    root = scopes[0]
    if sum(line.strip() == b"$scope module connected $end" for line in lines) != 1:
        raise ValueError("Ambiguous connected trace root")
    if any(line.strip() == b"$scope module local_cut $end" for line in lines):
        raise ValueError("Unexpected retained-cut scope in the connected native trace")
    lines[root] = lines[root].replace(b"module connected", b"module local_cut", 1)
    return b"".join(lines)


def transfer_native(provider_projection, boundary, native_context):
    """Bind one independently proved provider contract to the verified native cut.

    The caller must pass the boundary parsed from the actual cut run and the
    exact context of that native query. This never proves C on the connected
    model, never invents a native event, and refuses a projection that carries
    private provider helpers: the native cut template was reviewed only for a
    contract discharged directly in the audited provider.
    """
    if (
        not isinstance(provider_projection, StructuralTransfer)
        or provider_projection.kind != "structural_transfer"
        or provider_projection.template not in SUPPORTED_TEMPLATES
        or SOURCE_PINS.get(provider_projection.template) != provider_projection.source_sha256
        or provider_projection.loader_sha256 != LOADER_PIN
        or not provider_projection.contract.run
        or not reviewed_boundary(boundary)
        or not isinstance(native_context, ProofContext)
        or provider_projection.consumer_context.environment != native_context.environment
        or provider_projection.consumer_context.reset != native_context.reset
        or provider_projection.source_sha256 + ":connected" != native_context.model.removeprefix("sha256:")
        or native_context.scope != NATIVE_SCOPE
        or not native_context.target.startswith(TARGET_PREFIX)
        or provider_projection.consumer_context.target.replace("local_cut.", "connected.", 1)
        != native_context.target
        or provider_projection.private_helpers
    ):
        raise ValueError("Native cut and provider projection do not bind the original target context")
    return NativeCutTransfer(
        provider_projection, native_context, boundary,
        (
            "Original clock and reset setup stays in the connected task and reset analysis",
            "The exact RTL contains no crossing read-only references into the original consumer/checker",
            "The two scalar provider outputs are free on the same single clock during proof",
            "Every original trace projects to those same output samples and retained history",
        ),
    )
