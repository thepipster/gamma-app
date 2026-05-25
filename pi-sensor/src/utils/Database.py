#!/usr/bin/python
import datetime
import os
import sqlite3
from datetime import datetime


class Database:

    conn = None

    @classmethod
    def commit(cls): 
        cls.conn.commit()

    @classmethod
    def connect(cls):
        """ Connect to the SQLite database server """
        
        db_path = "/home/mike/gamma-pi-sensor/sensor_data.db"
        # db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..') + '/sensor_data.db'
        print(f"\nDatabase path: {db_path}")

        try:

            # Initialize database with optimized settings for Pi Zero 2

            # connect to the SQLite server
            print('Connecting to the SQLite database...')
            cls.conn = sqlite3.connect(db_path)
            
            # Performance optimizations for Pi Zero 2
            cls.conn.execute("PRAGMA journal_mode=WAL")  # Better for concurrent access
            cls.conn.execute("PRAGMA synchronous=NORMAL")  # Balance safety/performance
            cls.conn.execute("PRAGMA cache_size=8000")  # 8MB cache (reduced for Pi Zero)
            cls.conn.execute("PRAGMA temp_store=MEMORY")
            cls.conn.execute("PRAGMA mmap_size=134217728")  # 128MB memory map

            # create a cursor
            cls.cursor = cls.conn.cursor()

            return cls.cursor

        except (Exception) as error:
            print(error)

    @classmethod
    def close(cls):
        # close the communication with the SQLite
        if (cls.conn):
            cls.conn.close()

    @classmethod
    def get_stats(cls):
        """Get database statistics"""
        conn = cls.conn

        # Count total samples
        cursor = conn.execute("SELECT COUNT(*) FROM count_data")
        total_samples = cursor.fetchone()[0]
        
        # Get time range
        cursor = conn.execute("SELECT MIN(timestamp), MAX(timestamp) FROM count_data")
        min_time, max_time = cursor.fetchone()
        
        # Get database size
        cursor = conn.execute("SELECT page_count * page_size as size FROM pragma_page_count(), pragma_page_size()")
        db_size = cursor.fetchone()[0]
                        
        return {
            'total_samples': total_samples,
            'time_range': (
                datetime.fromtimestamp(min_time / 1000) if min_time else None,
                datetime.fromtimestamp(max_time / 1000) if max_time else None
            ),
            'database_size_mb': db_size / (1024 * 1024)
        }
    
if __name__ == '__main__':
    db = Database()
    db.connect()
    db.close()
