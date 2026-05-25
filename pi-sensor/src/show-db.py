from utils.Database import Database
from models.SensorData import SensorData
import time

# Initialize database
Database.connect()

time.sleep(0.5)

# Show statistics
stats = Database.get_stats()
print(f"\nDatabase Stats:")
print(f"Total samples: {stats['total_samples']}")
print(f"Database size: {stats['database_size_mb']:.2f} MB")

# Retrieve recent samples in sparse format
print(f"\nRetrieving last 5 samples (sparse format)...")
gammas = SensorData.find_all(limit=5)
for g in gammas:
    print(f"SensorData ID: {g.id}, Timestamp: {g.timestamp}, Sparse Data: {g.gamma} bytes")


Database.close()    