import os
import struct
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from utils.Database import Database

class Gamma:

    # id: int
    # timestamp: int
    # sparse_data: bytes
    # synced: bool

    def __init__(self, id: int, timestamp: int, sparse_data: bytes):
        self.id = id
        self.timestamp = timestamp
        self.sparse_data = sparse_data

        # Create table for sparse count data
        Database.conn.execute("""
            CREATE TABLE IF NOT EXISTS count_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp INTEGER NOT NULL,  -- Unix timestamp in milliseconds
                sparse_data BLOB NOT NULL    -- Packed sparse format: bin_index(2 bytes) + count(1 byte)
            )
        """)
        
        # Create index on timestamp for fast time-based queries
        Database.conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_timestamp 
            ON count_data(timestamp)
        """)
        
        Database.conn.commit()

    @classmethod
    def find_all(cls, start_id=0, limit=100, start_time=None, end_time=None):
        conditions = []
        params = []
        
        if start_id:
            conditions.append("id > ?")
            params.append(start_id)

        if start_time:
            conditions.append("timestamp >= ?")
            params.append(start_time)

        if end_time:
            conditions.append("timestamp <= ?")
            params.append(end_time)

        if len(conditions) == 0:
            print("No conditions specified, fetching all records up to limit.")
            qry = "SELECT id, timestamp, sparse_data FROM count_data ORDER BY id ASC LIMIT ?"
        else:
            print(f"Conditions: {conditions}")
            qry = "SELECT id, timestamp, sparse_data FROM count_data WHERE " + " AND ".join(conditions) + " ORDER BY id ASC LIMIT ?"

        print(f"Executing query: {qry} with params {params + [limit]}")
        params.append(limit)
        cursor = Database.conn.execute(qry, tuple(params))
        rows = cursor.fetchall()
        result = []
        for row in rows:
            print(row)
            result.append(cls._from_row(row))
        return result

    @classmethod
    def _from_row(cls, row):
        return cls(
            id=row[0],
            timestamp=row[1],
            sparse_data=cls._unpack_sparse_data(row[2])
        )
    
    @classmethod
    def _unpack_sparse_data(cls, packed_data):
        """
        Unpack sparse data back to full 1024-bin array
        Returns numpy-like list of counts
        """
        full_bins = [0] * 1024
        
        # Each entry is 3 bytes: 2 for index, 1 for count
        for i in range(0, len(packed_data), 3):
            if i + 2 < len(packed_data):
                idx, count = struct.unpack('<HB', packed_data[i:i+3])
                if idx < 1024:  # Safety check
                    full_bins[idx] = count
        
        return full_bins

    @classmethod
    def _pack_sparse_data(cls, bin_counts):
        """
        Pack sparse count data into binary format
        Only stores non-zero bins
        Format: [bin_index(uint16), count(uint8)] repeated for each non-zero bin
        """
        if len(bin_counts) != 1024:
            raise ValueError("Expected 1024 bin values")
        
        # Find non-zero bins
        non_zero_indices = []
        non_zero_counts = []
        
        for i, count in enumerate(bin_counts):
            if count > 0:
                if count > 100:
                    count = 100  # Clamp to max value
                non_zero_indices.append(i)
                non_zero_counts.append(int(count))
        
        # Pack into binary format: 2 bytes for index + 1 byte for count
        packed_data = bytearray()
        for idx, count in zip(non_zero_indices, non_zero_counts):
            packed_data.extend(struct.pack('<HB', idx, count))  # Little-endian: uint16 + uint8
        
        return bytes(packed_data)
    

if __name__ == "__main__":

    db_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..') + '/sensor_data.db'
    print(f"\nDatabase path: {db_file}")
    Database.connect(db_path=db_file)    

    gammas = Gamma.find_all(limit=5)
    for g in gammas:
        print(f"Gamma ID: {g.id}, Timestamp: {g.timestamp}, Sparse Data Length: {len(g.sparse_data)} bytes")