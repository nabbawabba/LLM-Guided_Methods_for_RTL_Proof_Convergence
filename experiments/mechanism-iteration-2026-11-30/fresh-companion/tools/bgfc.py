#!/usr/bin/env python3
"""fresh-companion branch final: the staged unchanged m2 b2_final.py with this lane's area and pin (lcgc), checking the
root witness (P0 driving, root SST) against the root target and the child batch against the child target when one
remaining-target switch is recorded (lcgc.drivings). Without a switch it is b2_final exactly."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lcgc  # noqa: E402  (area, pin and switch-aware pin reader first)
import pair_final as pf  # noqa: E402
import b2_final  # noqa: E402


BASE = b2_final.B2Final


class CFinal(BASE):
    def originals(self):
        given = self.driving
        root, child = lcgc.drivings(self.server_cell, given)
        self.report["drivings"] = {"root": root, "child": child}
        real = pf.PairFinal.originals

        def root_part(s):
            s.driving = root
            try:
                return real(s)
            finally:
                s.driving = child
        pf.PairFinal.originals = root_part
        try:
            return BASE.originals(self)
        finally:
            pf.PairFinal.originals = real
            self.driving = given


b2_final.B2Final = CFinal
if __name__ == "__main__":
    raise SystemExit(b2_final.main())
