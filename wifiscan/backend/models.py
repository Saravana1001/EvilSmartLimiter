# backend/models.py
from pydantic import BaseModel, Field
from typing import Optional, List

class Device(BaseModel):
    id: int
    ip: str
    mac: Optional[str] = None
    hostname: Optional[str] = None

class DeviceCreate(BaseModel):
    ip: str = Field(..., description="IPv4 address")
    mac: Optional[str] = Field(None, description="MAC address if known")
    hostname: Optional[str] = None

class LimitRule(BaseModel):
    id: int
    device_id: int
    up_mbps: Optional[float] = None
    down_mbps: Optional[float] = None
    active: bool

class LimitCreate(BaseModel):
    device_id: int
    up_mbps: Optional[float] = Field(None, ge=0)
    down_mbps: Optional[float] = Field(None, ge=0)

class ARPCacheEntry(BaseModel):
    ip: str
    mac: Optional[str] = None
    iface: Optional[str] = None
    type: Optional[str] = None  # e.g., "complete", depending on OS parse

class InterfacesResponse(BaseModel):
    interfaces: List[str]
