#!/bin/bash
# Hold the shared GPU lock for as long as our stdin stays open.
#
#   hold_lock.sh <lockfile> <wait>     wait: 0 = give up at once if busy
#                                            -1 = wait as long as it takes
#                                             N = wait up to N seconds
#
# It prints LOCKED once it owns the lock (or BUSY and exits 2), then sits in
# `cat` until stdin closes. The harness keeps the other end of that pipe. If the
# harness exits, crashes or is killed, the pipe closes, `cat` ends, this script
# ends, and the kernel drops the lock. There is no way to leave it locked.
#
# It takes the same kind of lock (flock) on the same file as
# `flock /tmp/gpu.lock <command>`, so the two wait for each other.
lockfile="$1"
wait="$2"
exec 9>>"$lockfile" || { echo "ERROR cannot open $lockfile"; exit 3; }
if [ "$wait" = "0" ]; then
    flock -n 9 || { echo BUSY; exit 2; }
elif [ "$wait" = "-1" ]; then
    flock 9 || { echo "ERROR flock failed"; exit 3; }
else
    flock -w "$wait" 9 || { echo BUSY; exit 2; }
fi
echo LOCKED
cat > /dev/null
