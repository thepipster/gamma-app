#!/usr/bin/env python3
"""
Sparse Time Series Data Storage with SQLite
Optimized for count data (0-100) - only stores non-zero bins
Designed for Raspberry Pi Zero 2
"""

import sqlite3
import time
import struct
import threading
from collections import deque
from datetime import datetime
import logging

class SparseTimeSeriesDB:
    def __init__(self, db_path="sparse_timeseries.db", batch_size=50):
        self.db_path = db_path
        self.batch_size = batch_size
        self.write_queue = deque()
        self.lock = threading.Lock()
        self.running = True
        
        # Setup database
        self.setup_database()
        
        # Start background writer thread
        self.writer_thread = threading.Thread(target=self._background_writer, daemon=True)
        self.writer_thread.start()
        
        logging.basicConfig(level=logging.INFO)
        self.logger = logging.getLogger(__name__)
    
    def setup_database(self):
        """Initialize database with optimized settings for Pi Zero 2"""
        conn = sqlite3.connect(self.db_path)
        
        # Performance optimizations for Pi Zero 2
        conn.execute("PRAGMA journal_mode=WAL")  # Better for concurrent access
        conn.execute("PRAGMA synchronous=NORMAL")  # Balance safety/performance
        conn.execute("PRAGMA cache_size=8000")  # 8MB cache (reduced for Pi Zero)
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=134217728")  # 128MB memory map
        
        # Create table for sparse count data
        conn.execute("""
            CREATE TABLE IF NOT EXISTS count_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp INTEGER NOT NULL,  -- Unix timestamp in milliseconds
                sparse_data BLOB NOT NULL    -- Packed sparse format: bin_index(2 bytes) + count(1 byte)
            )
        """)
        
        # Create index on timestamp for fast time-based queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_timestamp 
            ON count_data(timestamp)
        """)
        
        conn.commit()
        conn.close()
    
    def pack_sparse_data(self, bin_counts):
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
    
    def unpack_sparse_data(self, packed_data):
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
    
    def add_sample(self, bin_counts):
        """
        Add a new sample to the write queue (non-blocking)
        bin_counts: list or array of 1024 count values (0-100)
        """
        timestamp_ms = int(time.time() * 1000)
        sparse_data = self.pack_sparse_data(bin_counts)
        
        with self.lock:
            self.write_queue.append((timestamp_ms, sparse_data))
    
    def _background_writer(self):
        """Background thread that writes batches to database"""
        while self.running:
            batch = []
            
            # Collect batch
            with self.lock:
                while len(batch) < self.batch_size and self.write_queue:
                    batch.append(self.write_queue.popleft())
            
            # Write batch to database
            if batch:
                try:
                    conn = sqlite3.connect(self.db_path)
                    conn.executemany(
                        "INSERT INTO count_data (timestamp, sparse_data) VALUES (?, ?)",
                        batch
                    )
                    conn.commit()
                    conn.close()
                    
                    #self.logger.info(f"Wrote batch of {len(batch)} samples")
                except Exception as e:
                    self.logger.error(f"Database write error: {e}")
            
            time.sleep(0.1)  # Small delay to prevent busy waiting
    
    def get_samples(self, start_time=None, end_time=None, limit=None):
        """
        Retrieve samples from database
        Times should be datetime objects or Unix timestamps
        Returns full 1024-bin arrays
        """

        # print(f"Entering get_samples: start_time = {start_time}")


        conn = sqlite3.connect(self.db_path)
        
        query = "SELECT id, timestamp, sparse_data FROM count_data"
        params = []
        
        if start_time or end_time:
            conditions = []
            if start_time:
                start_ms = int(start_time.timestamp() * 1000) if isinstance(start_time, datetime) else start_time
                conditions.append("timestamp >= ?")
                params.append(start_ms)
                print(f"start_ms = {start_ms}, start_time = {start_time}")
            if end_time:
                end_ms = int(end_time.timestamp() * 1000) if isinstance(end_time, datetime) else end_time
                conditions.append("timestamp <= ?")
                params.append(end_ms)
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY timestamp ASC"

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        
        print (f"Executing query: {query} with params: {params}")
        cursor = conn.execute(query, params)
        results = []
        
        for row in cursor:
            id, timestamp, sparse_data = row
            full_bins = self.unpack_sparse_data(sparse_data)
            results.append({
                'id': id,
                'timestamp': datetime.fromtimestamp(timestamp / 1000),
                'bins': full_bins
            })
        
        conn.close()
        return results
    
    def get_sparse_samples(self, start_time=None, end_time=None, limit=None):
        """
        Retrieve samples in sparse format (only non-zero bins)
        More efficient for analysis when you don't need full arrays
        """
        conn = sqlite3.connect(self.db_path)
        
        query = "SELECT id, timestamp, sparse_data FROM count_data"
        params = []
        
        if start_time or end_time:
            conditions = []
            if start_time:
                start_ms = int(start_time.timestamp() * 1000) if isinstance(start_time, datetime) else start_time
                conditions.append("timestamp >= ?")
                params.append(start_ms)
            if end_time:
                end_ms = int(end_time.timestamp() * 1000) if isinstance(end_time, datetime) else end_time
                conditions.append("timestamp <= ?")
                params.append(end_ms)
            query += " WHERE " + " AND ".join(conditions)

        query += " ORDER BY timestamp ASC"

        if limit:
            query += " LIMIT ?"
            params.append(limit)
        
        cursor = conn.execute(query, params)
        results = []
        
        for row in cursor:
            id, timestamp, sparse_data = row
            
            # Parse sparse data into dict of {bin_index: count}
            sparse_dict = {}
            for i in range(0, len(sparse_data), 3):
                if i + 2 < len(sparse_data):
                    idx, count = struct.unpack('<HB', sparse_data[i:i+3])
                    if idx < 1024:
                        sparse_dict[idx] = count
            
            results.append({
                'id': id,
                'timestamp': datetime.fromtimestamp(timestamp / 1000),
                'non_zero_bins': sparse_dict
            })
        
        conn.close()
        return results
    
    def get_stats(self):
        """Get database statistics"""
        conn = sqlite3.connect(self.db_path)
        
        # Count total samples
        cursor = conn.execute("SELECT COUNT(*) FROM count_data")
        total_samples = cursor.fetchone()[0]
        
        # Get time range
        cursor = conn.execute("SELECT MIN(timestamp), MAX(timestamp) FROM count_data")
        min_time, max_time = cursor.fetchone()
        
        # Get database size
        cursor = conn.execute("SELECT page_count * page_size as size FROM pragma_page_count(), pragma_page_size()")
        db_size = cursor.fetchone()[0]
        
        # Calculate average sparsity (compression ratio)
        cursor = conn.execute("SELECT AVG(LENGTH(sparse_data)) FROM count_data")
        avg_sparse_size = cursor.fetchone()[0] or 0
        
        conn.close()
        
        return {
            'total_samples': total_samples,
            'time_range': (
                datetime.fromtimestamp(min_time / 1000) if min_time else None,
                datetime.fromtimestamp(max_time / 1000) if max_time else None
            ),
            'database_size_mb': db_size / (1024 * 1024),
            'avg_sparse_size_bytes': avg_sparse_size,
            'compression_ratio': 1024 / (avg_sparse_size / 3) if avg_sparse_size > 0 else 0,
            'queue_size': len(self.write_queue)
        }
    
    def cleanup_old_data(self, days_to_keep=7):
        """Remove data older than specified days"""
        cutoff_time = int((time.time() - days_to_keep * 24 * 3600) * 1000)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.execute("DELETE FROM count_data WHERE timestamp < ?", (cutoff_time,))
        deleted_count = cursor.rowcount
        conn.execute("VACUUM")  # Reclaim space
        conn.commit()
        conn.close()
        
        return deleted_count
    
    def clear_all_data(self):
        """
        Clear all data from the database
        Returns the number of records deleted
        """
        conn = sqlite3.connect(self.db_path)
        
        # Get count before deletion
        cursor = conn.execute("SELECT COUNT(*) FROM count_data")
        total_count = cursor.fetchone()[0]
        
        # Delete all records
        conn.execute("DELETE FROM count_data")
        
        # Reset auto-increment counter
        conn.execute("DELETE FROM sqlite_sequence WHERE name='count_data'")
        
        # Reclaim disk space
        conn.execute("VACUUM")
        
        conn.commit()
        conn.close()
        
        self.logger.info(f"Cleared {total_count} records from database")
        return total_count
    
    def close(self):
        """Gracefully shutdown the database"""
        self.running = False
        self.writer_thread.join(timeout=5)
        
        # Flush remaining queue
        if self.write_queue:
            batch = list(self.write_queue)
            conn = sqlite3.connect(self.db_path)
            conn.executemany(
                "INSERT INTO count_data (timestamp, sparse_data) VALUES (?, ?)",
                batch
            )
            conn.commit()
            conn.close()


def simulate_count_data():
    """Generate simulated 1024-bin count data (sparse)"""
    import random
    
    bins = [0] * 1024
    
    # Simulate sparse events - only 5-15% of bins have counts
    num_active_bins = random.randint(50, 150)  # 5-15% of 1024
    active_indices = random.sample(range(1024), num_active_bins)
    
    for idx in active_indices:
        # Random count between 1-100
        bins[idx] = random.randint(1, 100)
    
    return bins


def main():
    """Example usage"""
    print("Starting sparse time series data collection...")
    
    # Initialize database
    db = SparseTimeSeriesDB("count_data.db", batch_size=25)
    db.clear_all_data()  # Start fresh for demo    
    try:
        # Simulate data collection every 200ms
        for i in range(100):  # Collect 100 samples (20 seconds worth)
            # Generate sparse count data
            count_data = simulate_count_data()
            
            # Count non-zero bins for info
            non_zero_count = sum(1 for x in count_data if x > 0)
            
            # Add to database (non-blocking)
            db.add_sample(count_data)
            
            print(f"Sample {i+1}/100 queued ({non_zero_count} non-zero bins)")
            time.sleep(0.2)  # 200ms interval
        
        # Wait a bit for writes to complete
        print("Waiting for writes to complete...")
        time.sleep(2)
        
        # Show statistics
        stats = db.get_stats()
        print(f"\nDatabase Stats:")
        print(f"Total samples: {stats['total_samples']}")
        print(f"Database size: {stats['database_size_mb']:.2f} MB")
        print(f"Average sparse size: {stats['avg_sparse_size_bytes']:.1f} bytes")
        print(f"Compression ratio: {stats['compression_ratio']:.1f}x")
        print(f"Queue size: {stats['queue_size']}")
        print(f"Time range: {stats['time_range'][0]} to {stats['time_range'][1]}")
        
        # Retrieve recent samples in sparse format
        print(f"\nRetrieving last 3 samples (sparse format)...")
        recent_sparse = db.get_sparse_samples(limit=3)
        for i, sample in enumerate(recent_sparse):
            print(f"Sample {i+1}: {len(sample['non_zero_bins'])} active bins")
            # Show first few non-zero bins
            bins_preview = list(sample['non_zero_bins'].items())[:5]
            print(f"  First few: {bins_preview}")
        
        # Demonstrate clear functionality
        print(f"\nDemonstrating clear functionality...")
        input("Press Enter to clear all data...")
        cleared_count = db.clear_all_data()
        print(f"Cleared {cleared_count} records")
        
        # Show stats after clearing
        final_stats = db.get_stats()
        print(f"Final stats - Total samples: {final_stats['total_samples']}")
    
    finally:
        db.close()
        print("Database closed.")


if __name__ == "__main__":
    main()