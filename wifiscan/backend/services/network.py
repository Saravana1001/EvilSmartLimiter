# backend/services/network.py
import platform
import subprocess
import re
from typing import List, Dict, Optional
import psutil
from time import sleep

def list_interfaces() -> List[str]:
    """
    Returns names of network interfaces present on this host.
    Uses psutil for cross-platform compatibility.
    """
    return list(psutil.net_if_addrs().keys())

def read_arp_cache() -> List[Dict[str, Optional[str]]]:
    """
    Parse ARP cache without crafting packets.
    Linux:   /proc/net/arp
    Win/mac: system 'arp -a'
    Returns list of dicts: {ip, mac, iface, type}
    """
    system = platform.system().lower()
    entries = []

    if system == "linux":
        try:
            with open("/proc/net/arp", "r", encoding="utf-8") as f:
                lines = f.read().strip().splitlines()
            # Skip header
            for line in lines[1:]:
                parts = re.split(r"\s+", line)
                if len(parts) >= 6:
                    ip, hwtype, flags, mac, mask, iface = parts[:6]
                    entry_type = "complete" if flags == "0x2" else "incomplete"
                    entries.append({"ip": ip, "mac": mac, "iface": iface, "type": entry_type})
        except FileNotFoundError:
            pass

    # Fallback for Windows/macOS or as a supplement
    if not entries:
        try:
            out = subprocess.check_output(["arp", "-a"], text=True, stderr=subprocess.STDOUT)
            for line in out.splitlines():
                # Typical formats vary; handle common cases
                m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F:-]{11,17})", line)
                if m:
                    ip = m.group(1)
                    mac = m.group(2)
                    entries.append({"ip": ip, "mac": mac, "iface": None, "type": "cached"})
        except Exception:
            # 'arp' may not exist on all systems
            pass

    # Deduplicate by IP/MAC pair
    seen = set()
    deduped = []
    for e in entries:
        key = (e.get("ip"), e.get("mac"))
        if key not in seen:
            seen.add(key)
            deduped.append(e)

    return deduped

def ping(ip: str, timeout_ms: int = 800) -> bool:
    """
    Low-impact reachability check using system ping.
    No raw sockets, no ARP spoofing, just 1 echo request.
    """
    system = platform.system().lower()
    if system == "windows":
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), ip]
    else:
        # -c 1: one packet, -W timeout in seconds (rounded up)
        sec = max(1, int((timeout_ms + 999) / 1000))
        cmd = ["ping", "-c", "1", "-W", str(sec), ip]

    try:
        subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True)
        return True
    except subprocess.CalledProcessError:
        return False

def gentle_ping_sweep(candidates: List[str], per_second: int = 5) -> Dict[str, bool]:
    """
    Very gentle sweep of a list of IPs (e.g., from ARP cache),
    rate-limited to avoid noise. Returns {ip: reachable}.
    """
    results: Dict[str, bool] = {}
    bucket = 0
    for i, ip in enumerate(candidates, 1):
        results[ip] = ping(ip)
        bucket += 1
        if bucket >= per_second:
            sleep(1.0)
            bucket = 0
    return results
