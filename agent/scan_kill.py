"""Stops every running Dyna search inside the sandbox (the sandbox has no ps/pkill). Run by the dashboard Stop button."""
import os, signal, time
me = {os.getpid(), os.getppid()}
word = b"morning_" + b"scan"
def hunt(kill):
    n = 0
    for p in os.listdir("/proc"):
        if not p.isdigit() or int(p) in me:
            continue
        try:
            cmd = open("/proc/%s/cmdline" % p, "rb").read()
        except OSError:
            continue
        if word in cmd and b"scan_kill" not in cmd:
            n += 1
            print("found", p, cmd.replace(b"\0", b" ")[:90].decode(errors="replace"))
            if kill:
                os.kill(int(p), signal.SIGKILL)
    return n
print("old searches stopped:", hunt(True))
time.sleep(3)
print("still running after stop:", hunt(False))
