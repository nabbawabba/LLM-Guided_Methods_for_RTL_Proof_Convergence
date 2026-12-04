#!/bin/bash
# Chained launch: start the Stage AI dispatcher once the Stage AG dispatcher has finished.
cd "$(dirname "$0")/.." || exit 1
export PATH="$PWD/stage-z/bin:$PATH"
until tail -2 stage-ag/dispatch-ag.log | grep -q 'dispatcher finished'; do sleep 60; done
date >> stage-ai/start-after-ag.log
python3 -c 'import subprocess,sys; subprocess.Popen(sys.argv[2:], start_new_session=True, stdin=subprocess.DEVNULL, stdout=open(sys.argv[1],"a"), stderr=subprocess.STDOUT); print("spawned")' stage-ai/dispatch-ai.out python3 -B stage-ai/dispatch-ai.py all >> stage-ai/start-after-ag.log 2>&1
