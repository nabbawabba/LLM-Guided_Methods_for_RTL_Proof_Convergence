#!/usr/bin/env python3
"""Stage AE unit tests (local, zero ssh, zero Jasper, zero model).  python3 -B -m unittest stage-ae/tools/test_ae.py"""
import importlib.util
import json
from pathlib import Path
import sys
import threading
import types
import unittest

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


srv = load("ae_server", HERE / "server" / "ae_server.py")
con = load("ae_con", HERE / "ae_con.py")
con.bind()


class T(unittest.TestCase):
    def test_subset_seed_keeps_order_and_pairs(self):
        names = ["civ_hc_seed_a", "civ_hc_seed_b", "civ_hc_seed_c"]
        block = []
        for n in names:
            block += ["assume -name %s {x}\n" % n, "civ::emit [dict create event h_contract name %s]\n" % n]
        seed = {"names": names, "block": block, "contracts": [{"name": n} for n in names], "block_sha256": "-"}
        s = srv.subset_seed(seed, {"civ_hc_seed_c", "civ_hc_seed_a"})
        self.assertEqual(s["names"], ["civ_hc_seed_a", "civ_hc_seed_c"])
        self.assertEqual(s["block"], block[0:2] + block[4:6])
        self.assertEqual([c["name"] for c in s["contracts"]], s["names"])
        self.assertEqual(srv.subset_seed(seed, set(names))["block"], block)
        self.assertEqual(srv.subset_seed(seed, set())["block"], [])

    def test_ae_con_binding(self):
        rp = con.rp_con
        self.assertEqual(rp.cell_id("BC", "sb", rp.ri.JOBS, 5), "ae-c-sb-5")
        self.assertEqual(rp.cell_id("BC", "add"), "ae-c-add-5")
        with self.assertRaises(SystemExit):
            rp.cell_id("BC", "add", rp.ri.JOBS, 1)
        self.assertEqual(sorted(rp.ri.DRIVER), sorted(con.CASES))
        self.assertTrue(rp.AREA.endswith("stage-ae/con") and rp.FINALS_M2C.endswith("stage-ae/con/finals-m2c"))
        src = rp.global_paths.__stage_u_retag__["source"]
        self.assertIn('f"ae-g-', src)
        self.assertIn('f"ae-m2c-', rp.Waiter.__init__.__stage_u_retag__["source"])

    def test_third_parses_the_m2_command(self):
        import ae_third
        cmd = ("cd /x && PYTHONPATH=.:src python3 -B /fp/artifacts/boundary-rfram-20261201/stage-ae/con/tools/lfs_l.py run "
               "/fp ae-c-sw-5 --seconds 1281 --final cut --jobs 8 --cell-area a --out-area b --worktree w --commit c "
               "--imports-spec /fp/i.json --offset 493.37431502342224")
        logged = []
        w = types.SimpleNamespace(g0=1000.0, clock=lambda: 1494.0, host="eda-3", bh_host=lambda: "eda-2",
                                  lcell="ae-c-sw-5", log=lambda **r: logged.append(r), rec_dir=HERE)
        th = ae_third.Third(w, "sw", 5, con.ids("sw"), con.STAGE, con.AE, con.REPROVE)
        th.run = lambda: None                                        # no thread work in the test
        th.start(cmd)
        th.thread.join()
        self.assertEqual((th.m2["limit"], th.m2["offset"], th.m2["dispatch"]), (1281, 493.37431502342224, 494.0))
        self.assertTrue(th.m2["out_dir"].endswith("stage-ae/con/finals-m2c/ae-c-sw-5-cut-1281s"))
        self.assertEqual(logged[0]["event"], "third_start")
        self.assertEqual(con.ids("sw")["third"], "ae-if-sw-5")


if __name__ == "__main__":
    unittest.main()
