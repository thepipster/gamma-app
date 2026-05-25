import os
import struct
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from utils.Database import Database

class Meta:

    setup: bool = False

    def __init__(self, row=None):
        
        self.id = 0
        self.radiacode_serial = ""
        self.radiacode_calibration = ""

        if row:
            self._from_row(row)

        if not Meta.setup:

            Meta.setup = True

            # Create table for sparse sensor data
            Database.conn.execute("""
                CREATE TABLE IF NOT EXISTS meta (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    radiacode_serial TEXT NOT NULL,
                    radiacode_calibration TEXT NOT NULL,
                )
            """)

            Database.conn.commit()

    @classmethod
    def find_all(cls, start_id=0, limit=100, start_time=None, synced=None, end_time=None):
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

        if len(conditions) == 0:
            print("No conditions specified, fetching all records up to limit.")
            qry = "SELECT id, timestamp, gamma FROM count_data ORDER BY id ASC LIMIT ?"
        else:
            print(f"Conditions: {conditions}")
            qry = "SELECT id, timestamp, gamma FROM count_data WHERE " + " AND ".join(conditions) + " ORDER BY id ASC LIMIT ?"

        print(f"Executing query: {qry} with params {params + [limit]}")
        params.append(limit)
        cursor = Database.conn.execute(qry, tuple(params))
        rows = cursor.fetchall()
        result = []
        for row in rows:
            result.append(Meta(row))
        return result

    def _from_row(self, row):        
        self.id = row[0]
        self.radiacode_serial = row[1]
        self.radiacode_calibration = row[2]


if __name__ == "__main__":

    db_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..') + '/sensor_data.db'
    print(f"\nDatabase path: {db_file}")
    Database.connect(db_path=db_file)    

    gammas = Meta.find_all(limit=5)
    for g in gammas:
        print(f"Meta ID: {g.id}, Timestamp: {g.timestamp}, Sparse Data Length: {len(g.gamma)} bytes")