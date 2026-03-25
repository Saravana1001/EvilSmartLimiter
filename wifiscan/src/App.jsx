// src/App.jsx
import { useState, useEffect } from "react";
import {
  getArpCache,
  getDevices,
  scanPing,
  getLimits,
  createLimit,
  freeLimit,
} from "./api/api";
import DeviceTable from "./components/DeviceTable";
import LimitDialog from "./components/LimitDialog";

function App() {
  const [devices, setDevices] = useState([]);
  const [limits, setLimits] = useState([]);
  const [loading, setLoading] = useState(false);
  const [showDialog, setShowDialog] = useState(false);
  const [selectedDevice, setSelectedDevice] = useState(null);

  useEffect(() => {
    loadDevices();
    loadLimits();
  }, []);

  async function loadDevices() {
    const list = await getDevices();
    setDevices(list.devices || []); // expect { devices: [...] }
  }

  async function loadLimits() {
    const list = await getLimits();
    setLimits(list.limits || []);
  }

  async function handleScan() {
    setLoading(true);
    try {
      await getArpCache();
      await scanPing();
      await loadDevices();
    } catch (err) {
      console.error("Error scanning network:", err);
    } finally {
      setLoading(false);
    }
  }

  function openLimitDialog(device) {
    setSelectedDevice(device);
    setShowDialog(true);
  }

  async function handleCreateLimit(device_id, up, down) {
    await createLimit(device_id, up, down);
    setShowDialog(false);
    loadLimits();
  }

  async function handleFreeLimit(limit_id) {
    const res = await freeLimit(limit_id);
  if (res.message) {
    setLimits((prev) => prev.filter((l) => l.id !== limit_id)); // remove freed one
  }
  }

  return (
    <div style={{ padding: "20px" }}>
      <h1>🕵️ EvilLimiter Web Dashboard</h1>
      <button onClick={handleScan} disabled={loading}>
        {loading ? "Scanning..." : "Scan Network"}
      </button>

      <h2>Devices</h2>
      <DeviceTable devices={devices} onLimit={openLimitDialog} />

      <h2>Active Limits</h2>
      {limits.length > 0 ? (
        <ul>
          {limits.map((lim) => (
            <li key={lim.id}>
              {lim.device_id} — Up: {lim.up_mbps || "N/A"} Mbps, Down:{" "}
              {lim.down_mbps || "N/A"} Mbps
              <button
                onClick={() => handleFreeLimit(lim.id)}
                style={{ marginLeft: "10px" }}
              >
                Free
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p>No active limits.</p>
      )}

      {showDialog && (
        <LimitDialog
          device={selectedDevice}
          onClose={() => setShowDialog(false)}
          onSave={handleCreateLimit}
        />
      )}
    </div>
  );
}

export default App;
