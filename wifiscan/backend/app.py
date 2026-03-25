# backend.py
import platform
import re
import subprocess
import threading
import time
from time import sleep
from typing import List, Dict, Optional

from fastapi import FastAPI, HTTPException, Body
from fastapi.middleware.cors import CORSMiddleware

# Try import pydivert (WinDivert Python wrapper). If not present, we still keep scanner working.
try:
    from pydivert import WinDivert
    HAS_PYDIVERT = True
except Exception:
    WinDivert = None  # type: ignore
    HAS_PYDIVERT = False

app = FastAPI(title="Evillimiter-safe-backend-v3")

# CORS - for development allow all. In production, restrict.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory stores (thread-protected)
_devices_lock = threading.Lock()
_devices: List[Dict] = []
_next_device_id = 1

_limits_lock = threading.Lock()
_limits: List[Dict] = []
_next_limit_id = 1

# Registry for active WinDivert limiter threads
_active_diverters_lock = threading.Lock()
_active_diverters: Dict[str, Dict] = {}  # ip -> {"thread": Thread, "stop_event": Event, "bandwidth_kbps": int}


# -------------------------
# Utility helpers
# -------------------------
def run_cmd(cmd: List[str], timeout: int = 8) -> str:
    """Run a command and return its stdout (text). Exceptions are propagated."""
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT, timeout=timeout)


def detect_local_subnet() -> Optional[str]:
    """
    Try to detect local IPv4 subnet base like '192.168.1' from ipconfig (Windows) or ip addr (Linux/macOS).
    Returns the first private-class C base found or None.
    """
    system = platform.system().lower()
    try:
        if system == "windows":
            out = run_cmd(["ipconfig"])
            m = re.search(r"IPv4 Address.*?:\s*([0-9]+\.[0-9]+\.[0-9]+)\.[0-9]+", out)
            if m:
                return m.group(1)
        else:
            # Linux / macOS
            out = run_cmd(["/sbin/ip", "addr"]) if subprocess.call(["which", "ip"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0 else run_cmd(["ifconfig"])
            m = re.search(r"inet\s+([0-9]+\.[0-9]+\.[0-9]+)\.[0-9]+", out)
            if m:
                return m.group(1)
    except Exception:
        return None
    return None


def read_arp_cache() -> List[Dict[str, Optional[str]]]:
    """
    Read ARP cache in a cross-platform way.
    Returns list of {ip, mac, iface, type}
    """
    entries: List[Dict[str, Optional[str]]] = []
    system = platform.system().lower()

    if system == "linux":
        try:
            with open("/proc/net/arp", "r", encoding="utf-8") as f:
                lines = f.read().strip().splitlines()
            for line in lines[1:]:
                parts = re.split(r"\s+", line)
                if len(parts) >= 6:
                    ip, hwtype, flags, mac, mask, iface = parts[:6]
                    entry_type = "complete" if flags == "0x2" else "incomplete"
                    entries.append({"ip": ip, "mac": mac, "iface": iface, "type": entry_type})
        except FileNotFoundError:
            pass

    # Fallback to arp -a (Windows / macOS / other)
    if not entries:
        try:
            out = run_cmd(["arp", "-a"])
            for line in out.splitlines():
                m = re.search(r"(\d+\.\d+\.\d+\.\d+).*?([0-9a-fA-F:-]{11,17})", line)
                if m:
                    ip = m.group(1)
                    mac = m.group(2)
                    entries.append({"ip": ip, "mac": mac, "iface": None, "type": "cached"})
        except Exception:
            pass

    # Deduplicate
    seen = set()
    dedup = []
    for e in entries:
        key = (e.get("ip"), e.get("mac"))
        if key not in seen:
            seen.add(key)
            dedup.append(e)
    return dedup


def ping_once(ip: str, timeout_ms: int = 800) -> bool:
    system = platform.system().lower()
    if system == "windows":
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    else:
        sec = max(1, int((timeout_ms + 999) / 1000))
        cmd = ["ping", "-c", "1", "-W", str(sec), ip]
    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=5)
        return True
    except Exception:
        return False


def gentle_ping_sweep(ips: List[str], per_second: int = 25) -> Dict[str, bool]:
    """Ping a list of IPs in a rate-limited way to avoid flooding the network."""
    results: Dict[str, bool] = {}
    bucket = 0
    for ip in ips:
        results[ip] = ping_once(ip)
        bucket += 1
        if bucket >= per_second:
            sleep(1.0)
            bucket = 0
    return results


# -------------------------
# Device & Limit management
# -------------------------
def upsert_device(ip: str, mac: Optional[str], hostname: Optional[str] = None) -> int:
    global _next_device_id
    with _devices_lock:
        for d in _devices:
            if d.get("ip") == ip:
                if mac and not d.get("mac"):
                    d["mac"] = mac
                if hostname and not d.get("hostname"):
                    d["hostname"] = hostname
                return d["id"]
        did = _next_device_id
        _devices.append({"id": did, "ip": ip, "mac": mac, "hostname": hostname})
        _next_device_id += 1
        return did


def list_devices() -> List[Dict]:
    with _devices_lock:
        return [dict(d) for d in _devices]


def create_limit(device_id: int, up_mbps: Optional[float], down_mbps: Optional[float]) -> Dict:
    global _next_limit_id
    with _limits_lock:
        new = {
            "id": _next_limit_id,
            "device_id": device_id,
            "up_mbps": up_mbps,
            "down_mbps": down_mbps,
            "active": True,
            "enforced": False,
            "enforce_message": None,
        }
        _limits.append(new)
        _next_limit_id += 1
        return dict(new)


def list_limits(active_only: bool = False) -> List[Dict]:
    with _limits_lock:
        return [dict(l) for l in _limits if not active_only or l.get("active")]


def free_limit_by_id(limit_id: int) -> bool:
    with _limits_lock:
        for l in _limits:
            if l.get("id") == limit_id and l.get("active"):
                l["active"] = False
                l["enforced"] = False
                return True
    return False


def free_limits_for_device(device_id: int) -> int:
    changed = 0
    with _limits_lock:
        for l in _limits:
            if l.get("device_id") == device_id and l.get("active"):
                l["active"] = False
                l["enforced"] = False
                changed += 1
    return changed


# -------------------------
# Scanning functions
# -------------------------
def full_network_scan() -> List[Dict]:
    """
    Detect local subnet and actively scan all addresses in .1 - .254.
    Fills _devices with reachable IPs and any MACs found in ARP cache.
    """
    base = detect_local_subnet()
    if not base:
        raise HTTPException(status_code=500, detail="Could not detect local subnet. Ensure 'ipconfig' (Windows) or 'ip/ifconfig' (Linux) is available.")

    ips = [f"{base}.{i}" for i in range(1, 255)]
    results = gentle_ping_sweep(ips, per_second=30)

    arp_entries = read_arp_cache()
    for ip, ok in results.items():
        if ok:
            mac = next((e.get("mac") for e in arp_entries if e.get("ip") == ip), None)
            upsert_device(ip, mac)
    return list_devices()


# -------------------------
# WinDivert-based enforcement (Windows)
# -------------------------
def _diverter_thread(ip: str, bandwidth_kbps: int, stop_event: threading.Event):
    """
    Intercepts packets to/from `ip` using WinDivert and delays them to approximate the bandwidth limit.
    This is a best-effort user-space throttling approach; accuracy will vary.
    Requires:
      - Windows
      - pydivert installed
      - WinDivert driver accessible (WinDivert64.sys)
      - Elevated (Administrator) privileges
    """
    # Build a filter: capture IPv4 packets where src or dst matches the target IP
    filt = f"ip and (ip.SrcAddr == {ip} or ip.DstAddr == {ip})"

    try:
        with WinDivert(filt) as w:
            # Very small receive timeout to allow stop_event to be serviced
            w.recv = True
            while not stop_event.is_set():
                try:
                    packet = w.recv()  # blocks until packet or until driver timeout
                except Exception:
                    # network driver error or interrupted - break if stopping
                    if stop_event.is_set():
                        break
                    continue

                if packet is None:
                    continue

                # Estimate packet size defensively
                size = 0
                try:
                    raw = getattr(packet, "raw", None)
                    if raw:
                        size = len(raw)
                    else:
                        payload = getattr(packet, "payload", None)
                        if payload:
                            size = len(payload)
                except Exception:
                    size = 1500

                if size <= 0:
                    size = 1500

                # compute delay in seconds = bytes / (kbps * 1024 / 8) -> bytes / (kbps * 128)
                # but we used a simpler form: seconds = size_bytes / (bandwidth_kbps * 1024)
                # This is approximate; adjust multiplier if observed speeds are off.
                delay = size / (bandwidth_kbps * 1024.0)
                if delay > 0:
                    # allow early termination while sleeping in small increments
                    elapsed = 0.0
                    step = min(0.05, delay)
                    while elapsed < delay and not stop_event.is_set():
                        sleep(step)
                        elapsed += step

                try:
                    w.send(packet)
                except Exception:
                    # ignore send errors, continue unless stopping
                    if stop_event.is_set():
                        break
                    continue

    except Exception as ex:
        # register failure so caller sees the message
        with _active_diverters_lock:
            rec = _active_diverters.get(ip)
            if rec:
                rec["error"] = str(ex)


def start_win_divert_limit(ip: str, bandwidth_kbps: int) -> (bool, str):
    """
    Start a WinDivert-based limiter for ip at bandwidth_kbps.
    Returns (started, message).
    """
    system = platform.system().lower()
    if system != "windows":
        return False, "WinDivert-based enforcement only supported on Windows."

    if not HAS_PYDIVERT:
        return False, "pydivert not installed. Install with `pip install pydivert` and ensure WinDivert driver is available."

    with _active_diverters_lock:
        if ip in _active_diverters and _active_diverters[ip].get("running"):
            return False, "A limiter is already active for this IP."

        stop_event = threading.Event()
        t = threading.Thread(target=_diverter_thread, args=(ip, int(bandwidth_kbps), stop_event))
        t.daemon = True
        _active_diverters[ip] = {"thread": t, "stop_event": stop_event, "bandwidth_kbps": int(bandwidth_kbps), "running": True, "error": None}
        t.start()
        # give thread a moment to start and possibly record early errors
        sleep(0.2)
        err = _active_diverters[ip].get("error")
        if err:
            # thread experienced immediate error
            _active_diverters[ip]["running"] = False
            return False, f"Failed to start WinDivert diverter: {err}"
        return True, f"Started WinDivert throttler for {ip} at {bandwidth_kbps} kbps."


def stop_win_divert_limit(ip: str) -> (bool, str):
    with _active_diverters_lock:
        rec = _active_diverters.get(ip)
        if not rec or not rec.get("running"):
            return False, "No active limiter for this IP."
        rec["stop_event"].set()
        rec["thread"].join(timeout=2.0)
        rec["running"] = False
        # cleanup
        del _active_diverters[ip]
        return True, f"Stopped WinDivert throttler for {ip}."


# -------------------------
# Enforcement helpers (OS dependent)
# -------------------------
def enforce_limit_system(device_ip: str, up_mbps: Optional[float], down_mbps: Optional[float]) -> (bool, Optional[str]):
    """
    Attempt to apply bandwidth limit for device_ip.
    - On Windows with pydivert available: start a WinDivert-based throttler (uses kbps).
    - On Linux: previously provided tc-based enforcement (not changed here).
    Returns (success_flag, message)
    """
    system = platform.system().lower()
    if system == "windows":
        # choose a sensible kbps from provided Mbps (prefer downlink cap if given)
        kbps = None
        if down_mbps:
            kbps = int(max(1, down_mbps * 1024))
        elif up_mbps:
            kbps = int(max(1, up_mbps * 1024))
        else:
            kbps = 128  # default 128 kbps

        started, msg = start_win_divert_limit(device_ip, kbps)
        return started, msg

    # fallback to earlier Linux example (unchanged)
    if system == "linux":
        # reuse previous implementation -- no changes here
        try:
            out = run_cmd(["ip", "route", "show", "default"])
            m = re.search(r"dev\s+([^\s]+)", out)
            if not m:
                return False, "Could not detect default network interface on this Linux host."
            iface = m.group(1)
            handle = abs(hash(device_ip)) & 0xFFFF
            if up_mbps:
                rate = f"{int(max(1, up_mbps))}mbit"
                try:
                    run_cmd(["tc", "qdisc", "add", "dev", iface, "root", "handle", "1:", "htb"])
                except Exception:
                    pass
                run_cmd(["tc", "class", "add", "dev", iface, "parent", "1:", "classid", f"1:{handle}", "htb", "rate", rate])
                run_cmd(["tc", "filter", "add", "dev", iface, "protocol", "ip", "parent", "1:", "prio", "1", "u32", "match", "ip", "dst", device_ip, "flowid", f"1:{handle}"])
            return True, f"Attempted 'tc' egress limit on iface {iface}. (Up={up_mbps} Mbps Down={down_mbps} Mbps)"
        except Exception as ex:
            return False, f"Linux enforcement failed: {ex}"

    return False, ("Enforcement not performed on this OS. "
                   "To enforce limits on Windows use pydivert + WinDivert driver (run as Administrator), "
                   "or run backend on Linux as root with tc.")


# -------------------------
# API Endpoints
# -------------------------
@app.get("/devices")
def api_get_devices():
    return {"devices": list_devices()}


@app.get("/limits")
def api_get_limits():
    return {"limits": list_limits()}


@app.get("/arp-cache")
@app.get("/get_arp_cache")
def api_get_arp_cache():
    entries = read_arp_cache()
    # also upsert into devices store for convenience
    for e in entries:
        ip = e.get("ip")
        mac = e.get("mac")
        if ip:
            upsert_device(ip, mac)
    return {"entries": entries, "count": len(entries)}


@app.get("/scan/full")
def api_scan_full():
    devices = full_network_scan()
    return {"devices": devices, "count": len(devices)}


@app.get("/scan_ping")
@app.get("/scan/ping")
def api_scan_ping():
    # ARP scan using Scapy
    from scapy.all import ARP, Ether, srp

    target_range = " 192.168.1.0/24"  # You can make this dynamic later

    arp = ARP(pdst=target_range)
    ether = Ether(dst="ff:ff:ff:ff:ff:ff")
    packet = ether / arp

    # Send ARP Request and collect responses
    result = srp(packet, timeout=2, retry=1, verbose=0)[0]

    found_devices = []

    for sent, received in result:
        ip = received.psrc
        mac = received.hwsrc

        # Store in your existing device list
        device_id = upsert_device(ip, mac)

        found_devices.append({
            "id": device_id,
            "ip": ip,
            "mac": mac,
            "hostname": "-"
        })

    return {
        "count": len(found_devices),
        "devices": found_devices
    }


@app.post("/limit")
def api_create_limit(payload: Dict = Body(...)):
    """
    payload example:
    {
      "device_id": 3,
      "up_mbps": 1.5,
      "down_mbps": 2.0
    }
    This stores the limit record and attempts enforcement (best-effort).
    """
    device_id = payload.get("device_id") or payload.get("device")
    if device_id is None:
        raise HTTPException(status_code=400, detail="device_id is required")

    up_mbps = payload.get("up_mbps")
    down_mbps = payload.get("down_mbps")

    # Validate device exists
    device = next((d for d in list_devices() if d["id"] == device_id), None)
    if not device:
        raise HTTPException(status_code=404, detail=f"device {device_id} not found")

    limit = create_limit(device_id, up_mbps, down_mbps)

    # Attempt to enforce immediately (best-effort, returns message)
    success, message = enforce_limit_system(device["ip"], up_mbps, down_mbps)
    with _limits_lock:
        for l in _limits:
            if l["id"] == limit["id"]:
                l["enforced"] = success
                l["enforce_message"] = message
                limit = dict(l)
                break

    return {"status": "ok", "limit": limit, "enforcement_attempt": {"success": success, "message": message}}


@app.post("/start_limit/{device_id}")
def api_start_limit(device_id: int, payload: Dict = Body(...)):
    """
    Start active WinDivert throttling for a device (Windows only).
    payload example: {"kbps": 128}
    """
    kbps = payload.get("kbps")
    if kbps is None:
        raise HTTPException(status_code=400, detail="kbps is required in payload")

    device = next((d for d in list_devices() if d["id"] == device_id), None)
    if not device:
        raise HTTPException(status_code=404, detail="device not found")

    ip = device["ip"]
    success, msg = start_win_divert_limit(ip, int(kbps))
    # Mark corresponding limit records as enforced if present
    with _limits_lock:
        for l in _limits:
            if l.get("device_id") == device_id and l.get("active"):
                l["enforced"] = success
                l["enforce_message"] = msg
    return {"success": success, "message": msg}


@app.delete("/stop_limit/{device_id}")
def api_stop_limit(device_id: int):
    device = next((d for d in list_devices() if d["id"] == device_id), None)
    if not device:
        raise HTTPException(status_code=404, detail="device not found")
    ip = device["ip"]
    success, msg = stop_win_divert_limit(ip)
    # update stored limits
    with _limits_lock:
        for l in _limits:
            if l.get("device_id") == device_id and l.get("active"):
                l["enforced"] = False
                l["enforce_message"] = f"Stopped: {msg}"
    return {"success": success, "message": msg}


@app.delete("/free_limit/{limit_id}")
def api_free_limit(limit_id: int):
    ok = free_limit_by_id(limit_id)
    if not ok:
        raise HTTPException(status_code=404, detail="limit not found or already freed")
    return {"status": "ok", "freed": limit_id}


@app.delete("/free_device/{device_id}")
def api_free_device(device_id: int):
    changed = free_limits_for_device(device_id)
    if changed:
        return {"status": "ok", "freed_limits_for_device": device_id, "count": changed}
    else:
        raise HTTPException(status_code=404, detail=f"No active limits found for device {device_id}")


@app.post("/create_limit")
def api_create_limit_compat(payload: Dict = Body(...)):
    device_id = payload.get("device_id") or payload.get("device")
    up = payload.get("up") if "up" in payload else payload.get("up_mbps")
    down = payload.get("down") if "down" in payload else payload.get("down_mbps")
    if device_id is None:
        raise HTTPException(status_code=400, detail="device_id is required")
    return api_create_limit({"device_id": device_id, "up_mbps": up, "down_mbps": down})


# -------------------------
# CLI Runner
# -------------------------
if __name__ == "__main__":
    import uvicorn
    print("✅ Evillimiter-safe-backend-v3 starting on http://127.0.0.1:5000")
    print(f"pydivert available: {HAS_PYDIVERT}; OS: {platform.system()}")
    uvicorn.run(app, host="0.0.0.0", port=5000)
