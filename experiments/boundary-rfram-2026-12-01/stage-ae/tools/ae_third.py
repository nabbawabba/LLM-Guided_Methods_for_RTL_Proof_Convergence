"""Stage AE third final (rf_ram_if cut), driven from the M2-con waiter process (ae_con.Waiter2AE). No model call.

Started at the moment the waiter issues the M2 cut final (the same dispatch moment), in a thread of the waiter
process; the M2 final itself and the waiter's own record are untouched. Steps, each logged to the waiter's wait.jsonl
(event third_*) and recorded in m2c/cells/<m2c id>/third.json (exclusive):

  1. this cell's reprove record (stage-ae/reprove/cells/ae-r-<case>-<d>/reprove.json): waited for if not yet written
     (logged as third_reprove_wait); only laws re-proved there may be used; an invalid reprove = no third final;
  2. the M2 final's own cut/script.tcl, polled on the M2 host (the writer; `ls -a` revalidation, as the v2 waiter);
  3. build on the M2 host: ae_server.py build3 (Stage AD's render_seeds + derive, unchanged), helper set unchanged;
  4. host: the least-loaded of the hosts that run neither the BH final nor the M2 final (three different hosts
     where possible; else the M2 host, else the BH host); load and gate count recorded;
  5. launch detached on that host (setsid nohup aecall.sh -> Stage AA t2run.sh -> civ.runner, 8 jobs, limit = the
     M2 final's limit, watchdog limit + 120 s); dispatch3 = case clock just before that ssh;
  6. confirm call.started (<= 180 s), wait for call.json (poll 30 s), collect3 (Stage AD one_call validity).
The case clock is the waiter's (g0 = the global cell's t0, whole seconds). Credit is computed by the reader."""
import json
import os
import re
import shlex
import threading
import time

try:
    FP = os.environ.get("CIV_SITE_ROOT") or open(os.path.expanduser("~/.civ_site_root")).read().strip()
except OSError:
    FP = ""
if not FP.startswith("/"):
    raise SystemExit("set CIV_SITE_ROOT (or ~/.civ_site_root) to the absolute project root on the hosts")
HOSTS = ("eda-1", "eda-2", "eda-3", "eda-4")
TOTAL, RESERVE, FINAL_MIN = 1800.0, 25.0, 30
SCRIPT_WINDOW = 300.0          # the M2 final writes cut/script.tcl after its imports re-verification (seconds)
START_WINDOW = 180.0
POLL_END = 30.0
END_GRACE = 900.0


class Third:
    def __init__(self, waiter, case, draw, ids, stage, ae_area, reprove_dir):
        self.w, self.case, self.draw, self.ids = waiter, case, draw, ids
        self.stage, self.ae, self.reprove_dir = stage, ae_area, reprove_dir
        self.cell = ids["third"]
        self.lock = threading.RLock()
        self.started = False
        self.thread = None
        self.rec = {"kind": "stage_ae_third_final", "cell": self.cell, "case": case, "draw": draw,
                    "reprove_cell": ids["reprove"], "m2c_cell": ids["m2c"], "launched": False}

    # --- helpers ---------------------------------------------------------------------------------------------------
    def ssh(self, host, cmd, stdin=None, timeout=300):
        return self.w._remote(host, cmd, stdin=stdin, timeout=timeout)

    def now(self):
        return None if self.w.g0 is None else self.w.clock() - self.w.g0

    def log(self, **row):
        self.w.log(**dict(row, event="third_" + row.pop("event")))

    def load_gate(self, host):
        out = self.ssh(host, f"cut -d' ' -f1 /proc/loadavg; ls -a {FP}/.jasper-run-slots | grep -vc '^\\.'", timeout=60)
        try:
            a, b = out["stdout"].split()[:2]
            return float(a), int(b)
        except (ValueError, KeyError):
            return None, None

    # --- control ---------------------------------------------------------------------------------------------------
    def start(self, cmd):
        """Called by the waiter just before it issues the M2 final's ssh (`cmd`)."""
        with self.lock:
            if self.started:
                return
            self.started = True
            lim = int(re.search(r" --seconds (\d+) ", cmd).group(1))
            off = float(re.search(r" --offset (\S+)$", cmd).group(1))
            self.m2 = {"limit": lim, "offset": off, "dispatch": self.now(), "dispatch_epoch": self.w.clock(),
                       "host": self.w.host, "bh_host": self.w.bh_host(),
                       "out_dir": f"{FP}/{self.w_finals()}/{self.w.lcell}-cut-{lim}s"}
            self.rec["m2"] = dict(self.m2)
            self.log(event="start", m2_dispatch=self.m2["dispatch"], limit=lim, offset=off)
            self.thread = threading.Thread(target=self.run, name="third-final", daemon=True)
            self.thread.start()

    def w_finals(self):
        import rp_con
        return rp_con.FINALS_M2C

    def finish(self, waiter_out):
        if self.thread is not None:
            self.thread.join(timeout=self.m2["limit"] + 120 + END_GRACE + SCRIPT_WINDOW + 600)
            if self.thread.is_alive():
                self.rec.setdefault("outcome", "driver_timeout: the third-final thread did not finish")
        else:
            final = (waiter_out or {}).get("final_label")
            self.rec.update(outcome="not_launched", reason="the M2 final was not dispatched "
                            f"(waiter outcome {waiter_out.get('outcome') if waiter_out else None}, label {final})")
        self.write()

    def write(self):
        with self.lock:
            if self.rec.get("written"):
                return
            self.rec["written"] = True
            self.rec["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            path = self.w.rec_dir / "third.json"
            if self.w.rec_dir.is_dir() and not path.exists():
                with path.open("x") as f:
                    f.write(json.dumps(self.rec, indent=1, sort_keys=True, default=str) + "\n")

    def summary(self):
        return {k: self.rec.get(k) for k in ("cell", "outcome", "reason", "launched", "host", "dispatch3")}

    # --- the thread ------------------------------------------------------------------------------------------------
    def run(self):
        try:
            self.steps()
        except Exception as exc:                                   # recorded, never retried
            self.rec["outcome"] = f"driver_error: {type(exc).__name__}: {exc}"
            self.log(event="error", error=self.rec["outcome"])

    def steps(self):
        q = shlex.quote
        rec, m2 = self.rec, self.m2
        # 1. reprove record
        rpath = self.reprove_dir / self.ids["reprove"] / "reprove.json"
        waited = False
        while not rpath.is_file():
            if not waited:
                self.log(event="reprove_wait")
                waited = True
            if self.now() > TOTAL - RESERVE - FINAL_MIN:
                rec.update(outcome="not_launched", reason="no reprove record before the clock ran out")
                return
            time.sleep(2)
        rp = json.loads(rpath.read_text())
        rec["reprove"] = {"valid": rp.get("valid"), "admitted": rp.get("admitted"), "seen_at": self.now(),
                          "waited": waited, "server_record": rp.get("server_record"),
                          "start_epoch": rp.get("start_epoch"), "end_epoch": rp.get("end_epoch")}
        if not rp.get("valid"):
            rec.update(outcome="not_launched", reason="the reprove of this cell is not valid")
            self.log(event="stop", reason=rec["reason"])
            return
        # 2. the M2 final's own script, on the M2 host (writer)
        out_dir = m2["out_dir"]
        poll = (f"for i in $(seq 1 600); do ls -a {q(out_dir)} >/dev/null 2>&1; ls -a {q(out_dir + '/cut')} >/dev/null 2>&1; "
                f"if [ -s {q(out_dir + '/cut/script.tcl')} ] && grep -q '^set civ_reason \\[prove ' {q(out_dir + '/cut/script.tcl')}; "
                f"then sleep 1; echo @@seen $(date +%s.%N); exit 0; fi; sleep 0.1; done; echo @@none")
        t0 = time.time()
        seen = None
        while seen is None and time.time() - t0 < SCRIPT_WINDOW:
            out = self.ssh(m2["host"], poll, timeout=180)
            if "@@seen" in (out.get("stdout") or ""):
                seen = self.now()
            elif time.time() - t0 < 5:
                time.sleep(5)
        rec["m2_script_seen"] = seen
        self.log(event="m2_script", seen=seen)
        if seen is None:
            rec.update(outcome="not_launched", reason=f"the M2 final's cut/script.tcl was not written within "
                                                       f"{SCRIPT_WINDOW:.0f} s (M2 final refused before Jasper?)")
            return
        # 3. build on the M2 host
        if not self.w.verified_raw:
            rec.update(outcome="not_launched", reason="no rl_imports verification captured from the waiter")
            return
        tools = f"{FP}/{self.ae}/tools"
        build = (f"cd /; python3 -I {q(tools + '/ae_server.py')} build3 --cell {self.cell} --case {self.case} "
                 f"--draw {self.draw} --m2-script {q(out_dir + '/cut/script.tcl')} --limit {m2['limit']} "
                 f"--offset {m2['offset']!r} --dispatch-m2 {m2['dispatch']!r} "
                 f"--reprove {q(rp['server_record'])}")
        out = self.ssh(m2["host"], build, stdin=self.w.verified_raw, timeout=300)
        try:
            built = json.loads(out["stdout"])
        except (ValueError, KeyError):
            built = {"refused": [f"build3 output unreadable: {out.get('stderr', '')[-500:]}"]}
        rec["build"] = dict(built, returncode=out.get("returncode"), built_at=self.now())
        self.log(event="built", ok=built.get("ok"), internal=built.get("internal_naming"),
                 helpers=built.get("helper_names"), laws=len(built.get("seed_names") or []))
        if not built.get("ok"):
            rec.update(outcome="not_launched", reason=f"build3 refused: {built.get('refused')}")
            return
        # 4. host
        others = [h for h in HOSTS if h not in (m2["host"], m2["bh_host"])]
        probes = {h: self.load_gate(h) for h in others}
        live = [h for h in others if probes[h][0] is not None]
        if live:
            host = min(live, key=lambda h: probes[h][0])
            why = "least-loaded host running neither the BH nor the M2 final"
        else:
            host = m2["host"]
            why = "no other host answered: the M2 host"
            probes[host] = self.load_gate(host)
        load, gate = probes[host]
        rec.update(host=host, host_rule=why, probes={h: list(v) for h, v in probes.items()},
                   load_at_dispatch=load, gate_at_dispatch=gate, three_hosts=host not in (m2["host"], m2["bh_host"]))
        # 5. launch, detached
        tag = built["tag"]
        nohup = f"{FP}/{self.ae}/logs/{tag}.nohup.log"
        launch = (f"cd /; mkdir -p {q(FP + '/' + self.ae + '/logs')}; setsid nohup bash {q(tools + '/aecall.sh')} "
                  f"{self.cell} 1 </dev/null >{q(nohup)} 2>&1 &")
        rec["dispatch3"] = self.now()
        rec["dispatch3_epoch"] = self.w.clock()
        rec["lag_after_m2_dispatch"] = rec["dispatch3"] - m2["dispatch"]
        out = self.ssh(host, launch, timeout=60)
        rec.update(launched=True, tag=tag, launch_returncode=out.get("returncode"), nohup_log=nohup)
        self.log(event="dispatch", host=host, load=load, gate=gate, dispatch3=rec["dispatch3"],
                 lag=rec["lag_after_m2_dispatch"])
        # 6. confirm, wait, collect
        calls = f"{FP}/{self.ae}/calls"
        started = None
        t0 = time.time()
        while started is None and time.time() - t0 < START_WINDOW:
            o = self.ssh(host, f"ls -a {q(calls)} >/dev/null 2>&1; cat {q(calls + '/' + tag + '.call.started')} 2>/dev/null",
                         timeout=60)
            if (o.get("stdout") or "").strip():
                started = (o["stdout"] or "").strip()
            else:
                time.sleep(5)
        rec["call_started"] = started
        self.log(event="started", line=started)
        if started is None:
            rec.update(outcome="launch_unconfirmed", reason=f"no {tag}.call.started within {START_WINDOW:.0f} s")
            return
        deadline = time.time() + m2["limit"] + 120 + END_GRACE
        ended = False
        while time.time() < deadline:
            o = self.ssh(host, f"ls -a {q(calls)} >/dev/null 2>&1; test -s {q(calls + '/' + tag + '.call.json')} && echo @@end",
                         timeout=60)
            if "@@end" in (o.get("stdout") or ""):
                ended = True
                break
            time.sleep(POLL_END)
        rec["end_seen"] = self.now() if ended else None
        o = self.ssh(host, f"cd /; python3 -I {q(tools + '/ae_server.py')} collect3 --cell {self.cell}", timeout=300)
        try:
            rec["collect"] = json.loads(o["stdout"])
        except (ValueError, KeyError):
            rec["collect"] = {"error": (o.get("stderr") or "")[-500:]}
        rec["outcome"] = "completed" if ended else "end_not_seen"
        self.log(event="end", valid=(rec["collect"] or {}).get("valid"), ended=ended)
