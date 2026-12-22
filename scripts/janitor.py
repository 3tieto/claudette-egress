#!/usr/bin/env python3
"""janitor: reap dead sshfs/claudette leftovers so nothing ever blocks on a dead
FUSE mount again (the "ls hangs forever in D state" failure mode).

Why a mount can be "dead" (from oshinop/claudette sources):

  src/run.rs / direct.rs build a shell wrapper that mounts the project as

      claudette __helper sftp <sock> <warm>   |   sshfs -f -o ... :/ <mnt>

  sshfs speaks SFTP over its stdin/stdout pipes to the helper, i.e. the two ends
  are a pipeline.  When claude inside the bwrap sandbox exits, its helper exits,
  sshfs sees EOF and claudette's watchdog (`ended()` in that shell wrapper)
  lazily unmounts <mnt>.  The failure we hit was: sshfs stayed alive in futex
  wait with a dead stdio pipe, FUSE requests were never answered, the mount
  stayed in /proc/mounts, and any stat() of the mountpoint (e.g. `ls --color`
  on /tmp) blocked in D state forever.

  A live mount always has: (1) an `sshfs` process whose argv names <mnt>,
  (2) a peer process holding the other end of sshfs' stdio pipes, and
  (3) an empty FUSE request queue (/sys/fs/fuse/connections/<minor>/waiting == 0).

Dead when any of:
  - no sshfs process owns the mount anymore, or
  - the stdio pipe has no peer (helper gone), or
  - <minor>/waiting stayed > 0 across two runs (>= 60s).

Remediation: write 1 to <minor>/abort (releases D-state waiters), lazily unmount
(fusermount3 -u -z), kill the leftover sshfs (and in the stuck case its helper
peer).  We never stat the mountpoint ourselves.

Also reaps: claudette session files in /tmp once no process references that
session id anymore, and empty claudette mountpoint directories.
"""
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STATE = "/run/claude-egress-janitor-state.json"
LOG = "/opt/claudette-proxy/janitor.log"
LOGSIZE = 200_000
DRY = "--dry-run" in sys.argv
OWNED_MOUNT_PREFIXES = ("/tmp/claudette-", "/root/.claudette/ws/")
SESSION_RE = re.compile(r"/tmp/claudette-([0-9a-f]+)")


def log(msg):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
    print(line, flush=True)
    if DRY:
        return
    try:
        with open(LOG, "a") as fh:
            fh.write(line + "\n")
        if os.path.getsize(LOG) > LOGSIZE:
            with open(LOG, "rb") as fh:
                tail = fh.read()[-LOGSIZE // 2:]
            with open(LOG, "wb") as fh:
                fh.write(tail)
    except OSError:
        pass


def run(*args, timeout=15):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return subprocess.CompletedProcess(args, 1, "", str(exc))


def unescape(p):
    return re.sub(r"\\(\d{3})", lambda m: chr(int(m.group(1), 8)), p)


def fuse_sshfs_mounts():
    """[(mountpoint, minor)] for every fuse.sshfs mount"""
    out = []
    try:
        lines = Path("/proc/self/mountinfo").read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        left, _, right = line.partition(" - ")
        fields = left.split()
        if len(fields) < 6:
            continue
        if not right or right.split()[0] != "fuse.sshfs":
            continue
        _, minor = fields[2].split(":")
        out.append((unescape(fields[4]), int(minor)))
    return out


def proc_cmdlines():
    for entry in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            raw = Path(entry).read_bytes()
        except OSError:
            continue
        argv = [a for a in raw.decode("utf-8", "ignore").split("\0") if a]
        if argv:
            yield int(entry.split("/")[2]), argv


def sshfs_pid_for(mountpoint):
    for pid, argv in proc_cmdlines():
        if os.path.basename(argv[0]) == "sshfs" and mountpoint in argv:
            return pid
    return None


def fd_holders(target):
    """pids holding an fd that readlinks to `target` (pipe:[N], socket:[N], path)"""
    out = []
    for entry in glob.glob("/proc/[0-9]*/fd/*"):
        try:
            if os.readlink(entry) == target:
                out.append(int(entry.split("/")[2]))
        except OSError:
            continue
    return out


def stdio_pipe_inodes(pid):
    inodes = set()
    for fd in ("0", "1"):
        try:
            target = os.readlink(f"/proc/{pid}/fd/{fd}")
        except OSError:
            continue
        m = re.fullmatch(r"pipe:\[(\d+)\]", target)
        if m:
            inodes.add(m.group(1))
    return inodes


def pipe_peer_pids(pid):
    peers = set()
    for inode in stdio_pipe_inodes(pid):
        peers.update(p for p in fd_holders(f"pipe:[{inode}]") if p != pid)
    return peers


def waiting(minor):
    try:
        return int(Path(f"/sys/fs/fuse/connections/{minor}/waiting").read_text())
    except (OSError, ValueError):
        return None


def abort_fuse(minor):
    try:
        Path(f"/sys/fs/fuse/connections/{minor}/abort").write_text("1")
        return True
    except OSError:
        return False


def unmount(mountpoint):
    for cmd in (("/run/wrappers/bin/fusermount3", "-u", "-z", mountpoint),
                ("/run/wrappers/bin/fusermount", "-u", "-z", mountpoint),
                ("/run/wrappers/bin/umount", "-l", mountpoint)):
        if os.path.exists(cmd[0]) and run(*cmd).returncode == 0:
            return True
    return False


def load_state():
    try:
        return json.loads(Path(STATE).read_text())
    except (OSError, ValueError):
        return {}


def save_state(state):
    if DRY:
        return
    try:
        Path(STATE).write_text(json.dumps(state))
    except OSError:
        pass


def reap_dead_mounts(state):
    now = time.time()
    for mountpoint, minor in fuse_sshfs_mounts():
        if not mountpoint.startswith(OWNED_MOUNT_PREFIXES):
            continue
        pid = sshfs_pid_for(mountpoint)
        peers = pipe_peer_pids(pid) if pid else set()
        reason = None
        kill_peers = False
        if pid is None:
            reason = "no sshfs process"
        elif stdio_pipe_inodes(pid) and not peers:
            reason = f"helper gone (stdio pipe has no peer; sshfs pid {pid})"
        elif (w := waiting(minor)) is not None and w > 0:
            key = str(minor)
            first = state.setdefault(key, now)
            if now - first >= 60:
                reason = f"FUSE queue stuck (waiting={w} for {int(now - first)}s; sshfs pid {pid})"
                kill_peers = True
        else:
            state.pop(str(minor), None)
        if reason is None:
            continue
        log(f"DEAD mount {mountpoint}: {reason}")
        if DRY:
            continue
        if abort_fuse(minor):
            log(f"  aborted FUSE connection minor={minor}")
        if unmount(mountpoint):
            log(f"  lazily unmounted {mountpoint}")
        else:
            log(f"  WARN could not unmount {mountpoint}")
        if pid:
            run("kill", "-9", str(pid))
            log(f"  killed sshfs pid {pid}")
        if kill_peers:
            for peer in peers:
                run("kill", "-9", str(peer))
                log(f"  killed helper pid {peer}")
        state.pop(str(minor), None)


def referenced_sessions():
    """session ids still named by some process' command line"""
    out = set()
    for _, argv in proc_cmdlines():
        m = SESSION_RE.search(" ".join(argv))
        if m:
            out.add(m.group(1))
    return out


def reap_tmp_artifacts():
    referenced = referenced_sessions()
    ids = set()
    for path in glob.glob("/tmp/claudette-*"):
        m = SESSION_RE.match(path)
        if m:
            ids.add(m.group(1))
    for sid in sorted(ids - referenced):
        base = f"/tmp/claudette-{sid}"
        artifacts = [p for p in glob.glob(base + "*") if os.path.lexists(p)]
        files = [p for p in artifacts if not os.path.isdir(p)]
        if files and any(time.time() - os.path.getmtime(p) < 600 for p in files):
            continue  # freshly created; give the session time to start
        for p in files:
            log(f"STALE artifact {p}")
            if not DRY:
                try:
                    os.unlink(p)
                except OSError:
                    pass
        for p in artifacts:
            if os.path.isdir(p) and not os.path.islink(p):
                try:
                    if not any(os.scandir(p)):
                        log(f"STALE empty dir {p}")
                        if not DRY:
                            os.rmdir(p)
                except OSError:
                    pass


def reap_empty_ws_dirs():
    for d in glob.glob("/root/.claudette/ws/*/*"):
        if not os.path.isdir(d):
            continue
        try:
            if not any(os.scandir(d)):
                log(f"STALE empty dir {d}")
                if not DRY:
                    os.rmdir(d)
        except OSError:
            pass


def read_conf(path):
    vals = {}
    try:
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return vals


def fix_host_resolver():
    """sing-box inside the netns announces its TUN address as DNS through
    systemd-resolved's D-Bus API; ifindexes are per-netns, so resolved can apply
    it to a host link and break the host's own DNS.  Clear it on our links."""
    conf = read_conf("/opt/claudette-proxy/conf/egress.conf")
    links = [conf.get("MESH_IF", "et0"), conf.get("VETH_HOST", "veth-claude-h")]
    for link in links:
        out = run("resolvectl", "dns", link)
        if out.returncode != 0:
            continue
        for line in out.stdout.splitlines():
            if "(" in line and ":" in line and line.split(":", 1)[1].strip():
                log(f"HOSTDNS {link} had {line.strip()} -> clearing")
                if not DRY:
                    run("resolvectl", "dns", link, "")
                    run("resolvectl", "domain", link, "")
                    run("resolvectl", "default-route", link, "no")


def main():
    state = load_state()
    reap_dead_mounts(state)
    save_state(state)
    reap_tmp_artifacts()
    reap_empty_ws_dirs()
    fix_host_resolver()


if __name__ == "__main__":
    main()
