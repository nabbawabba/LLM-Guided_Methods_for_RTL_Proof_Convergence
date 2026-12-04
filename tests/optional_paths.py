"""Locations of optional evidence that may sit beside a checkout (never required by the offline suite)."""

from pathlib import Path

ABSENT = ".absent-optional-evidence"


def beside(anchor, levels, *parts):
    """`anchor.parents[levels]` joined with `parts`, or a path that does not exist.

    Some source-specific tests read a retained evidence tree from the original shared workspace layout when no
    environment variable names it. A clean checkout can live anywhere, including a shallow path with fewer
    ancestors; then there is no such sibling and the caller's existing skip applies. Never raises.
    """
    anchor = Path(anchor).resolve()
    if levels >= len(anchor.parents):
        return anchor.joinpath(ABSENT, *parts)
    return anchor.parents[levels].joinpath(*parts)
