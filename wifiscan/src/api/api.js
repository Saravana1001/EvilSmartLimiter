const API_URL = "http://127.0.0.1:5000"; // your FastAPI/Flask backend

export async function getArpCache() {
  const res = await fetch(`${API_URL}/get_arp_cache`);
  return await res.json();
}

export async function scanPing() {
  const res = await fetch(`${API_URL}/scan/ping`);
  return await res.json();
}

export async function getDevices() {
  const res = await fetch(`${API_URL}/devices`);
  return await res.json();
}

export async function getLimits() {
  const res = await fetch(`${API_URL}/limits`);
  return await res.json();
}

export async function createLimit(device_id, up, down) {
  const res = await fetch(`${API_URL}/create_limit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ device_id, up, down }),
  });
  return await res.json();
}

export async function freeLimit(limit_id) {
  const res = await fetch(`${API_URL}/free_limit/${limit_id}`, {
    method: "DELETE",
  });
  return await res.json();
}
