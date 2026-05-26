import os
import struct
import sys
import time
import json
import numpy as np
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from utils.Database import Database

class NumpyEncoder(json.JSONEncoder):
    """Custom JSON encoder for NumPy data types"""
    def default(self, obj):
        if isinstance(obj, np.integer):
            return int(obj)
        elif isinstance(obj, np.floating):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        return super(NumpyEncoder, self).default(obj)

class SensorData:

    setup: bool = False

    def __init__(self, row=None):
        
        self.id = 0
        self.timestamp = None
        self.pressure = 0.0
        self.humidity = 0.0
        self.temp = 0.0
        self.mag_x = 0.0
        self.mag_y = 0.0
        self.mag_z = 0.0
        self.gamma = None
        self.dose_rate_usvh = None
        self.count_rate_cps = None
        self.duration_s = None
        self.a0 = None
        self.a1 = None
        self.a2 = None
        self.n_channels = None
        self.gas_resistance = None
        self.is_anomaly = False
        self.synced = False

        if row:
            self._from_row(row)

        if not SensorData.setup:

            SensorData.setup = True

            print("Setting up SensorData table...")

            # Create table for sparse sensor data
            Database.conn.execute("""
                CREATE TABLE IF NOT EXISTS sensor_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp INTEGER NOT NULL,   -- Unix timestamp in milliseconds
                    pressure REAL DEFAULT 0,      -- Pressure reading
                    humidity REAL DEFAULT 0,      -- Humidity reading
                    temp REAL DEFAULT 0,          -- Temperature reading
                    mag_x REAL DEFAULT 0,         -- Magnetometer X
                    mag_y REAL DEFAULT 0,         -- Magnetometer Y
                    mag_z REAL DEFAULT 0,         -- Magnetometer Z
                    gamma TEXT DEFAULT '',        -- Gamma samples, in tuples of (bin_index, count)
                    dose_rate_usvh REAL DEFAULT NULL,
                    count_rate_cps REAL DEFAULT NULL,
                    duration_s REAL DEFAULT NULL,
                    a0 REAL DEFAULT NULL,
                    a1 REAL DEFAULT NULL,
                    a2 REAL DEFAULT NULL,
                    n_channels INTEGER DEFAULT NULL,
                    gas_resistance REAL DEFAULT NULL,
                    is_anomaly INTEGER DEFAULT 0,
                    synced INTEGER DEFAULT 0      -- Sync status
                )
            """)

            existing_cols = {
                row[1] for row in Database.conn.execute("PRAGMA table_info(sensor_data)")
            }
            migrations = {
                "pressure": "REAL DEFAULT 0",
                "humidity": "REAL DEFAULT 0",
                "temp": "REAL DEFAULT 0",
                "mag_x": "REAL DEFAULT 0",
                "mag_y": "REAL DEFAULT 0",
                "mag_z": "REAL DEFAULT 0",
                "gamma": "TEXT DEFAULT ''",
                "dose_rate_usvh": "REAL DEFAULT NULL",
                "count_rate_cps": "REAL DEFAULT NULL",
                "duration_s": "REAL DEFAULT NULL",
                "a0": "REAL DEFAULT NULL",
                "a1": "REAL DEFAULT NULL",
                "a2": "REAL DEFAULT NULL",
                "n_channels": "INTEGER DEFAULT NULL",
                "gas_resistance": "REAL DEFAULT NULL",
                "is_anomaly": "INTEGER DEFAULT 0",
                "synced": "INTEGER DEFAULT 0",
            }
            for col, sql_type in migrations.items():
                if col not in existing_cols:
                    Database.conn.execute(
                        f"ALTER TABLE sensor_data ADD COLUMN {col} {sql_type}"
                    )
            
            # Create index on timestamp for fast time-based queries
            Database.conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp 
                ON sensor_data(timestamp)
            """)

            Database.conn.commit()

    @classmethod
    def find_all(
        cls,
        start_id=0,
        limit=100,
        start_time=None,
        synced=None,
        end_time=None,
        anomaly_only=False,
    ):
        conditions = []
        params = []
        
        if start_id:
            conditions.append("id > ?")
            params.append(start_id)

        if synced is not None:
            conditions.append("synced = ?")
            params.append(1 if synced else 0)

        if start_time:
            conditions.append("timestamp >= ?")
            params.append(start_time)

        if end_time:
            conditions.append("timestamp <= ?")
            params.append(end_time)

        if anomaly_only:
            conditions.append("is_anomaly = 1")

        if len(conditions) == 0:
            print("No conditions specified, fetching all records up to limit.")
            qry = (
                "SELECT id, timestamp, pressure, humidity, temp, mag_x, mag_y, "
                "mag_z, gamma, synced, dose_rate_usvh, count_rate_cps, "
                "duration_s, a0, a1, a2, n_channels, gas_resistance, is_anomaly FROM sensor_data "
                "ORDER BY id ASC LIMIT ?"
            )
        else:
            print(f"Conditions: {conditions}")
            qry = (
                "SELECT id, timestamp, pressure, humidity, temp, mag_x, mag_y, "
                "mag_z, gamma, synced, dose_rate_usvh, count_rate_cps, "
                "duration_s, a0, a1, a2, n_channels, is_anomaly FROM sensor_data WHERE "
                + " AND ".join(conditions)
                + " ORDER BY id ASC LIMIT ?"
            )

        print(f"Executing query: {qry} with params {params + [limit]}")

        params.append(limit)
        cursor = Database.conn.execute(qry, tuple(params))
        rows = cursor.fetchall()

        print(rows)
        result = []
        for row in rows:
            result.append(SensorData(row))
        return result

    def save(self):

        if not self.timestamp:
            self.timestamp = int(time.time() * 1000)

        cursor = Database.conn.execute("""
            INSERT INTO sensor_data (
                timestamp, pressure, humidity, temp, mag_x, mag_y, mag_z, gamma,
                synced, dose_rate_usvh, count_rate_cps, duration_s, a0, a1, a2,
                n_channels, gas_resistance, is_anomaly
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            self.timestamp,
            self.pressure,
            self.humidity,
            self.temp,
            self.mag_x,
            self.mag_y,
            self.mag_z,
            json.dumps(self.gamma, cls=NumpyEncoder),
            int(self.synced),
            self.dose_rate_usvh,
            self.count_rate_cps,
            self.duration_s,
            self.a0,
            self.a1,
            self.a2,
            self.n_channels,
            self.gas_resistance,
            int(self.is_anomaly),
        ))

        self.id = cursor.lastrowid
        Database.conn.commit()

    @classmethod
    def mark_synced(cls, ids: list):
        placeholders = ','.join('?' * len(ids))
        Database.conn.execute(
            f"UPDATE sensor_data SET synced = 1 WHERE id IN ({placeholders})",
            tuple(ids)
        )
        Database.conn.commit()

    def to_dict(self) -> dict:
        d = {
            'srcId': self.id,
            'timestamp': self.timestamp,
            'pressure': self.pressure,
            'humidity': self.humidity,
            'temp': self.temp,
            'mag_x': self.mag_x,
            'mag_y': self.mag_y,
            'mag_z': self.mag_z,
            'gamma': self.gamma,
            'is_anomaly': self.is_anomaly,
        }
        # Optional live-only fields (not in SQLite schema)
        for key in ('dose_rate_usvh', 'count_rate_cps', 'duration_s',
                    'a0', 'a1', 'a2', 'n_channels', 'gas_resistance'):
            val = getattr(self, key, None)
            if val is not None:
                d[key] = val
        return d

    def _from_row(self, row):
        self.id = row[0]
        self.timestamp = row[1]
        self.pressure = row[2]
        self.humidity = row[3]
        self.temp = row[4]
        self.mag_x = row[5]
        self.mag_y = row[6]
        self.mag_z = row[7]
        try:
            self.gamma = json.loads(row[8]) if row[8] else []
        except (json.JSONDecodeError, TypeError) as e:
            print(f"Warning: Failed to parse gamma data: {e}")
            self.gamma = []
        self.synced = bool(row[9])
        if len(row) > 10:
            self.dose_rate_usvh = row[10]
            self.count_rate_cps = row[11]
            self.duration_s = row[12]
            self.a0 = row[13]
            self.a1 = row[14]
            self.a2 = row[15]
            self.n_channels = row[16]
        if len(row) > 17:
            self.gas_resistance = row[17]
        if len(row) > 18:
            self.is_anomaly = bool(row[18])
    

if __name__ == "__main__":

    Database.connect()    

    data = SensorData()
    data.pressure = 101.3
    data.humidity = 45.2
    data.temp = 22.5
    data.mag_x = 0.1
    data.mag_y = 0.2
    data.mag_z = 0.3
    data.gamma = [(0, 10), (1, 20), (2, 30)]
    data.save()

    gammas = SensorData.find_all(limit=5)
    for g in gammas:
        print(f"SensorData ID: {g.id}, Timestamp: {g.timestamp}, Sparse Data: {g.gamma} bytes")
