// src/components/LimitDialog.jsx
import { useState } from 'react';

function LimitDialog({ device, onClose, onSave }) {
    const [up, setUp] = useState("");
    const [down, setDown] = useState("");

    function handleSubmit(e) {
        e.preventDefault();
        onSave(device.id, parseFloat(up) || null, parseFloat(down) || null);
    }

    return (
        <div style={{
            position: "fixed",
            top: "20%",
            left: "50%",
            transform: "translate(-50%, 0)",
            background: "#fff",
            border: "1px solid #ccc",
            padding: "20px",
            zIndex: 1000
        }}>
            <h3>Limit Device: {device.ip}</h3>
            <form onSubmit={handleSubmit}>
                <div>
                    <label>Upload Mbps: </label>
                    <input type="number" step="0.1" value={up} onChange={e => setUp(e.target.value)} />
                </div>
                <div>
                    <label>Download Mbps: </label>
                    <input type="number" step="0.1" value={down} onChange={e => setDown(e.target.value)} />
                </div>
                <div style={{ marginTop: '10px' }}>
                    <button type="submit">Save Limit</button>
                    <button type="button" onClick={onClose}>Cancel</button>
                </div>
            </form>
        </div>
    );
}

export default LimitDialog;
