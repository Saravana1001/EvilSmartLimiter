// src/App.js or src/components/ScanNetwork.js
import React, { useState } from "react";

function ScanNetwork() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);

  const handleScan = async () => {
    setLoading(true);
    try {
      const response = await fetch("http://127.0.0.1:5000/scan");
      const result = await response.json();
      setData(result);
    } catch (error) {
      console.error("Error fetching scan data:", error);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="p-4">
      <button onClick={handleScan} className="bg-blue-500 text-white px-4 py-2 rounded">
        Scan Network
      </button>
      {loading && <p>Scanning...</p>}
      {data && (
        <div className="mt-4 bg-gray-100 p-4 rounded">
          <pre>{JSON.stringify(data, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}

export default ScanNetwork;
