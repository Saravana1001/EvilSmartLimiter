# backend/services/devices.py
from typing import List, Optional, Dict, Any
from ..db import execute
from datetime import datetime

def upsert_device(ip: str, mac: Optional[str], hostname: Optional[str]=None) -> int:
    """
    Insert or update a device record and return its id.
    """
    # Try find existing
    cur = execute("SELECT id FROM devices WHERE ip=? AND (mac=? OR mac IS NULL)", (ip, mac))
    row = cur.fetchone()
    if row:
        device_id = row["id"]
        execute("UPDATE devices SET last_seen=CURRENT_TIMESTAMP WHERE id=?", (device_id,))
        return device_id

    # Insert new
    cur = execute("INSERT INTO devices (ip, mac, hostname) VALUES (?, ?, ?)", (ip, mac, hostname))
    return cur.lastrowid

def list_devices() -> List[Dict[str, Any]]:
    cur = execute("SELECT id, ip, mac, hostname, first_seen, last_seen FROM devices ORDER BY last_seen DESC")
    return [dict(row) for row in cur.fetchall()]

def create_limit(device_id: int, up_mbps: Optional[float], down_mbps: Optional[float]) -> int:
    cur = execute(
        "INSERT INTO limits (device_id, up_mbps, down_mbps, active) VALUES (?, ?, ?, 1)",
        (device_id, up_mbps, down_mbps)
    )
    return cur.lastrowid

def list_limits(active_only: bool = False) -> List[Dict[str, Any]]:
    if active_only:
        cur = execute("""SELECT l.id, l.device_id, l.up_mbps, l.down_mbps, l.active, d.ip, d.mac
                         FROM limits l JOIN devices d ON d.id = l.device_id
                         WHERE l.active=1 ORDER BY l.created_at DESC""")
    else:
        cur = execute("""SELECT l.id, l.device_id, l.up_mbps, l.down_mbps, l.active, d.ip, d.mac
                         FROM limits l JOIN devices d ON d.id = l.device_id
                         ORDER BY l.created_at DESC""")
    return [dict(row) for row in cur.fetchall()]

def free_limit(limit_id: int) -> None:
    execute("UPDATE limits SET active=0 WHERE id=?", (limit_id,))
