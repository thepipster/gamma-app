#!/usr/bin/env python3
"""
Time Series Data Storage with SQLite
Optimized for Raspberry Pi Zero 2 - storing 1024 binned values every 200ms
"""

import sqlite3
import time
import numpy as np
import json
import threading
from collections import deque
from datetime import datetime, timedelta
import logging

class TimeSeriesDB:
    def __init__(self, db_path="timeseries.db", batch_size=50):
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
        conn.execute("PRAGMA cache_size=10000")  # 10MB cache
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=268435456")  # 256MB memory map
        
        # Create table for binned data
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sensor_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp INTEGER NOT NULL,  -- Unix timestamp in milliseconds
                bins BLOB NOT NULL,          -- Compressed binary data
                metadata TEXT                -- JSON metadata (optional)
            )
        """)
        
        # Create index on timestamp for fast time-based queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_timestamp 
            ON sensor_data(timestamp)
        """)
        
        conn.commit()
        conn.close()
    
    def compress_bins(self, bin_values):
        """
        Compress 1024 float values to binary format
        Using numpy's efficient binary representation
        """
        # Convert to numpy array and compress to 16-bit floats for space savings
        # Adjust dtype based on your precision needs
        arr = np.array(bin_values, dtype=np.float32)
        return arr.tobytes()
    
    def decompress_bins(self, binary_data):
        """Decompress binary data back to array"""
        return np.frombuffer(binary_data, dtype=np.float32)
    
    def add_sample(self, bin_values, metadata=None):
        """
        Add a new sample to the write queue (non-blocking)
        bin_values: list or array of 1024 values
        metadata: optional dict with additional info
        """
        if len(bin_values) != 1024:
            raise ValueError("Expected 1024 bin values")
        
        timestamp_ms = int(time.time() * 1000)
        compressed_bins = self.compress_bins(bin_values)
        metadata_json = json.dumps(metadata) if metadata else None
        
        with self.lock:
            self.write_queue.append((timestamp_ms, compressed_bins, metadata_json))
    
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
                        "INSERT INTO sensor_data (timestamp, bins, metadata) VALUES (?, ?, ?)",
                        batch
                    )
                    conn.commit()
                    conn.close()
                    
                    self.logger.info(f"Wrote batch of {len(batch)} samples")
                except Exception as e:
                    self.logger.error(f"Database write error: {e}")
            
            time.sleep(0.1)  # Small delay to prevent busy waiting
    
    def get_samples(self, start_time=None, end_time=None, limit=None):
        """
        Retrieve samples from database
        Times should be datetime objects or Unix timestamps
        """
        conn = sqlite3.connect(self.db_path)
        
        query = "SELECT timestamp, bins, metadata FROM sensor_data"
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
        
        query += " ORDER BY timestamp DESC"
        
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        
        cursor = conn.execute(query, params)
        results = []
        
        for row in cursor:
            timestamp, bins_data, metadata = row
            bins = self.decompress_bins(bins_data)
            metadata_dict = json.loads(metadata) if metadata else None
            results.append({
                'timestamp': datetime.fromtimestamp(timestamp / 1000),
                'bins': bins,
                'metadata': metadata_dict
            })
        
        conn.close()
        return results
    
    def get_stats(self):
        """Get database statistics"""
        conn = sqlite3.connect(self.db_path)
        
        # Count total samples
        cursor = conn.execute("SELECT COUNT(*) FROM sensor_data")
        total_samples = cursor.fetchone()[0]
        
        # Get time range
        cursor = conn.execute("SELECT MIN(timestamp), MAX(timestamp) FROM sensor_data")
        min_time, max_time = cursor.fetchone()
        
        # Get database size
        cursor = conn.execute("SELECT page_count * page_size as size FROM pragma_page_count(), pragma_page_size()")
        db_size = cursor.fetchone()[0]
        
        conn.close()
        
        return {
            'total_samples': total_samples,
            'time_range': (
                datetime.fromtimestamp(min_time / 1000) if min_time else None,
                datetime.fromtimestamp(max_time / 1000) if max_time else None
            ),
            'database_size_mb': db_size / (1024 * 1024),
            'queue_size': len(self.write_queue)
        }
    
    def cleanup_old_data(self, days_to_keep=7):
        """Remove data older than specified days"""
        cutoff_time = int((time.time() - days_to_keep * 24 * 3600) * 1000)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.execute("DELETE FROM sensor_data WHERE timestamp < ?", (cutoff_time,))
        deleted_count = cursor.rowcount
        conn.execute("VACUUM")  # Reclaim space
        conn.commit()
        conn.close()
        
        return deleted_count
    
    def close(self):
        """Gracefully shutdown the database"""
        self.running = False
        self.writer_thread.join(timeout=5)
        
        # Flush remaining queue
        if self.write_queue:
            batch = list(self.write_queue)
            conn = sqlite3.connect(self.db_path)
            conn.executemany(
                "INSERT INTO sensor_data (timestamp, bins, metadata) VALUES (?, ?, ?)",
                batch
            )
            conn.commit()
            conn.close()


def simulate_sensor_data():
    """Generate simulated 1024-bin sensor data"""
    # Simulate some kind of frequency spectrum or histogram
    bins = np.random.normal(0, 1, 1024).astype(np.float32)
    # Add some structure (e.g., peaks at certain frequencies)
    bins[100:110] += np.random.normal(5, 0.5, 10)
    bins[500:520] += np.random.normal(3, 0.3, 20)
    return bins


def main():
    """Example usage"""
    print("Starting time series data collection...")
    
    # Initialize database
    db = TimeSeriesDB("sensor_data.db", batch_size=25)
    
    try:
        # Simulate data collection every 200ms
        for i in range(100):  # Collect 100 samples (20 seconds worth)
            # Generate sample data
            bin_data = simulate_sensor_data()
            metadata = {
                'sample_id': i,
                'sensor_temp': 25.0 + np.random.normal(0, 1),
                'gain_setting': 'high'
            }
            
            # Add to database (non-blocking)
            db.add_sample(bin_data, metadata)
            
            print(f"Sample {i+1}/100 queued")
            time.sleep(0.2)  # 200ms interval
        
        # Wait a bit for writes to complete
        print("Waiting for writes to complete...")
        time.sleep(2)
        
        # Show statistics
        stats = db.get_stats()
        print(f"\nDatabase Stats:")
        print(f"Total samples: {stats['total_samples']}")
        print(f"Database size: {stats['database_size_mb']:.2f} MB")
        print(f"Queue size: {stats['queue_size']}")
        print(f"Time range: {stats['time_range'][0]} to {stats['time_range'][1]}")
        
        # Retrieve recent samples
        print(f"\nRetrieving last 5 samples...")
        recent_samples = db.get_samples(limit=5)
        for sample in recent_samples:
            print(f"Time: {sample['timestamp']}, "
                  f"Bins shape: {sample['bins'].shape}, "
                  f"Sample ID: {sample['metadata']['sample_id'] if sample['metadata'] else 'N/A'}")
    
    finally:
        db.close()
        print("Database closed.")


if __name__ == "__main__":
    main()