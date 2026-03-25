// src/components/DeviceTable.jsx

function DeviceTable({ devices, onLimit }) {
    return (
        <div>
            <h2>Devices Found</h2>
            <table border="1" cellPadding="8">
                <thead>
                    <tr>
                        <th>ID</th>
                        <th>IP</th>
                        <th>MAC</th>
                        <th>Hostname</th>
                        <th>Action</th>
                    </tr>
                </thead>
                <tbody>
                    {devices.map(device => (
                        <tr key={device.id}>
                            <td>{device.id}</td>
                            <td>{device.ip}</td>
                            <td>{device.mac || "-"}</td>
                            <td>{device.hostname || "-"}</td>
                            <td>
                                <button onClick={() => onLimit(device)}>Limit</button>
                            </td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

export default DeviceTable;
