#!/bin/bash
# Record one clip per case of a flower checkpoint (rl/flower/record_policy.py), one after the other; each recorder
# prints its result and stays, so it is ended by PID here.
#   cd ~/isaaclab-spike && . ./env.sh && bash ~/Dev/lumi-wave/rl/flower/record_cases.sh <model.pt> [task] [seconds] [cases...]
ckpt=$1; task=${2:-Lumi-Flower-v0}; secs=${3:-40}
cases="${*:4}"; cases=${cases:-random far slip lying left right front}
mkdir -p runs/flower_rec
for c in $cases; do
  log=runs/flower_rec/$(basename $(dirname $ckpt))_$(basename $ckpt .pt)_$c.log
  IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/record_policy.py --checkpoint $ckpt --task $task --case $c \
      --seconds $secs --viz newton > $log 2>&1 &
  pid=$!
  until grep -qE "^recorded|Traceback" $log || ! kill -0 $pid 2>/dev/null; do sleep 5; done
  grep -E "^recorded|Error" $log | tail -2
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
done
