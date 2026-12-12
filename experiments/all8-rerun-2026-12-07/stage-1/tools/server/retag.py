"""Stage U id retagging (process-local). Some Stage P functions build cell ids from string literals ("rp-c-", "rp-g-",
"rp-m2c-"). Rather than copying them, retag() re-compiles the function's OWN source text with exactly the expected
number of literal id-prefix replacements and nothing else, in the function's own module namespace (so every other
name still resolves to that module's globals at call time), and returns the new function. The test suite checks the
re-compiled source equals the original source with only those replacements."""
import inspect
import textwrap


def retag_source(func, replacements):
    """(original source, new source). replacements: [(old, new, expected_count), ...]; any count mismatch refuses."""
    src = textwrap.dedent(inspect.getsource(func))
    new = src
    for old, rep, n in replacements:
        if new.count(old) != n:
            raise SystemExit(f"retag {func.__qualname__}: {old!r} occurs {new.count(old)} times, expected {n}")
        new = new.replace(old, rep)
    return src, new


def retag(func, replacements):
    src, new = retag_source(func, replacements)
    ns = {}
    exec(compile(new, f"<stage-u retag of {func.__module__}.{func.__qualname__}>", "exec"), func.__globals__, ns)
    out = ns[func.__name__]
    out.__qualname__ = func.__qualname__
    out.__stage_u_retag__ = {"original": func.__qualname__, "replacements": [(a, b, n) for a, b, n in replacements],
                             "source": new}
    return out
