#!/usr/bin/env python3
"""Build vpngate-jp-nodes.yaml: a Mihomo proxy-provider file of Japan residential
VPN Gate nodes, each routed through the airport group "前置" via dialer-proxy.

Wraps scripts/build_clash.py (kept unmodified from erick-hj010/vpngate-auto-sub):
  build_clash.py --country JP --tcp-only --top-n <requested + relay slots>
then
  1. drops public-vpn relay nodes (Tsukuba shared relays),
  2. keeps at most --top-n of the remaining proxies and appends
     dialer-proxy: "前置" to each entry,
  3. writes the output atomically. Zero non-relay nodes, or a degraded IP
     check with --require-ip-check, exits non-zero and leaves any existing
     output file untouched.

Stdlib only. Exit codes: 0 ok, 1 build/parse failure or 0 non-relay nodes,
2 ip-check degraded (only with --require-ip-check).
"""
import argparse, json, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIALER = '    dialer-proxy: "前置"'
# build_clash.py forces this many public-vpn rows into the candidate window
# (`picked_pub = pub[:min(6, cand_n)]`) and then keeps only --top-n ranked
# nodes. Those relays are the highest-score Japan rows, so they occupy
# main-pool slots that this wrapper then deletes. Ask for the same number of
# extra slots so --top-n non-relay TCP nodes still fit when they exist.
# Keep this in sync with the min(6, ...) cap in build_clash.py.
RELAY_SLOT_CAP = 6


def log(*a):
    print(*a, file=sys.stderr)


def split_proxies(text):
    """Return list of proxy entry blocks (list of lines) from the top-level proxies: key."""
    lines = text.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.rstrip() == "proxies:")
    except StopIteration:
        return []
    entries, cur = [], None
    for l in lines[start + 1:]:
        if l and not l[0].isspace():  # next top-level key
            break
        if l.startswith("  - name:"):
            if cur:
                entries.append(cur)
            cur = [l]
        elif cur is not None:
            cur.append(l)
    if cur:
        entries.append(cur)
    out = []
    for e in entries:
        while e and not e[-1].strip():
            e.pop()
        out.append(e)
    return out


def entry_name(e):
    m = re.match(r'\s*- name:\s*"?([^"]+)"?\s*$', e[0])
    return m.group(1) if m else ""


def entry_valid(e):
    body = "\n".join(e)
    return ("type: openvpn" in body and re.search(r"^\s+server: \S+", body, re.M)
            and "-----BEGIN CERTIFICATE-----" in body and "proto: tcp" in body)


def load_build_result(stdout, stderr):
    """build_clash prints the summary object on stdout and the node report
    array on stderr. Reading only stdout left relay_names empty."""
    report, summary = [], {}
    for blob in (stdout or "", stderr or ""):
        for line in blob.splitlines():
            line = line.strip()
            if not line or line[0] not in "{[":
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and "ip_check" in obj:
                summary = obj
            elif isinstance(obj, list):
                report = obj
    return report, summary


def emit_summary(payload):
    print(json.dumps(payload, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "vpngate-jp-nodes.yaml"))
    ap.add_argument("--top-n", type=int, default=15,
                    help="non-relay Japan TCP nodes to keep (default: 15)")
    ap.add_argument("--csv", help="offline VPN Gate list snapshot (testing)")
    ap.add_argument("--require-ip-check", action="store_true",
                    help="exit 2 without writing if the ip-api check was degraded (CI uses this)")
    a = ap.parse_args()
    if a.top_n < 1:
        log("ERROR: --top-n must be >= 1")
        return 1

    tmp = tempfile.NamedTemporaryFile(suffix=".yaml", delete=False)
    tmp.close()
    try:
        return build(a, tmp.name)
    finally:
        if os.path.exists(tmp.name):
            try:
                os.unlink(tmp.name)
            except OSError:
                pass


def build(a, tmp_name):
    clash_top_n = a.top_n + RELAY_SLOT_CAP
    cmd = [sys.executable, os.path.join(HERE, "build_clash.py"), "--country", "JP",
           "--tcp-only", "--top-n", str(clash_top_n), "--out", tmp_name]
    if a.csv:
        cmd += ["--csv", a.csv]
    log("run:", " ".join(cmd))
    log("build_clash top-n=%d (keep %d non-relay + %d relay slots)"
        % (clash_top_n, a.top_n, RELAY_SLOT_CAP))
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        log("build_clash.py timed out after 600s; output untouched")
        return 1
    sys.stderr.write(p.stderr or "")
    if p.returncode != 0:
        log("build_clash.py failed (exit %d); output untouched" % p.returncode)
        return 1

    report, summary = load_build_result(p.stdout, p.stderr)
    ipc = summary.get("ip_check", {}) if isinstance(summary, dict) else {}
    # A missing summary, or a summary that does not say the check finished,
    # is degraded: --require-ip-check must not publish an unranked pool.
    if not isinstance(ipc, dict) or "degraded" not in ipc:
        degraded = True
    else:
        degraded = bool(ipc["degraded"])
    log("ip_check: degraded=%s candidates=%s flagged=%s proxy=%s unknown=%s report_rows=%d"
        % (degraded, ipc.get("candidates_checked"), ipc.get("flagged_candidates"),
           ipc.get("proxy_candidates"), ipc.get("unknown_candidates"), len(report)))

    relay_names = {r["name"] for r in report if str(r.get("host", "")).startswith("public-vpn")}
    with open(tmp_name, encoding="utf-8") as fh:
        text_in = fh.read()
    entries = [e for e in split_proxies(text_in) if entry_valid(e)]
    is_relay = lambda e: entry_name(e) in relay_names or "pubvpn" in entry_name(e) \
        or entry_name(e).startswith("JP-public-vpn")
    clean = [e for e in entries if not is_relay(e)]
    log("valid TCP JP nodes: %d (relay public-vpn: %d, non-relay: %d)"
        % (len(entries), len(entries) - len(clean), len(clean)))
    if not clean:
        log("ERROR: 0 non-relay nodes; not overwriting %s" % a.out)
        return 1

    chosen = clean[:a.top_n]
    if len(clean) > a.top_n:
        log("keeping top %d of %d non-relay nodes" % (a.top_n, len(clean)))
    names = [entry_name(e) for e in chosen]
    if len(set(names)) != len(names) or any(not n for n in names):
        log("ERROR: duplicate or empty node names; not overwriting")
        return 1

    payload = {"nodes": len(chosen), "names": names, "relay_fallback": False,
               "ip_check_degraded": degraded,
               "relays_dropped": len(entries) - len(clean),
               "wrote": False}
    # Score-only output (verdict unknown) must not replace a published file.
    # Writing first and then returning 2 lets a later commit step publish it.
    if a.require_ip_check and degraded:
        log("ip-api check was degraded and --require-ip-check set; not overwriting %s" % a.out)
        emit_summary(payload)
        return 2

    lines = ["# Generated by scripts/build_jp_provider.py - Mihomo proxy-provider file.",
             "# Japan VPN Gate OpenVPN (TCP) nodes, chained behind group \"前置\" (airport).",
             "# Do not edit by hand; regenerated every 3h by GitHub Actions.",
             "proxies:"]
    for e in chosen:
        lines.extend(e)
        lines.append(DIALER)
    text = "\n".join(lines) + "\n"
    d = os.path.dirname(os.path.abspath(a.out)) or "."
    fd, t2 = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(t2, a.out)
    except Exception:
        try:
            os.unlink(t2)
        except OSError:
            pass
        raise
    payload["wrote"] = True
    log("wrote %s: %d nodes" % (a.out, len(chosen)))
    emit_summary(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
