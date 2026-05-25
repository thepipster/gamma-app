import sqlite3
import time
import requests
import socket
from datetime import datetime
from SparseTimeSeriesDB import SparseTimeSeriesDB
import os
from utils.Database import Database
from utils.TimeUtils import fromEpoch
from utils.TimeUtils import toEpoch
from utils.SystemInfo import get_hex_mac_address
from utils.SystemInfo import os_info
from utils.SystemInfo import disc_space_info
from utils.Database import Database
from models.Gamma import Gamma


class DataSync:     
    
    serverUrl = 'http://thor.local:5643/api'

    # Constructor
    def __init__(self):
        self.mac = self.get_hex_mac_address()
        self.hostname = socket.gethostname()
        self.lastSyncId = 0
        print(f"DataSync initialized for host {self.hostname} with MAC {self.mac}")


    def update_box_stats(self):

        headers = {
            'Content-Type': 'application/json',
            'gamma-hostname': self.hostname,
            'gamma-mac': self.mac
        }

        os_meta = os_info()
        disc_meta = disc_space_info()

        boxMeta = {
            'box': {
                'os': os_meta['os'],
                'osVersion': os_meta['osVersion'],
                'discFree': disc_meta['discFree'],
                'discTotal': disc_meta['discTotal'],
                'discAvailable': disc_meta['discAvailable'],
            }
        }

        resp = requests.put(f"{DataSync.serverUrl}/box", json=boxMeta, headers=headers)
        data = resp.json()
        self.lastSyncId = data['lastSync']

    def _add_sample(self, dataset):

        headers = {
            'Content-Type': 'application/json',
            'gamma-hostname': self.hostname,
            'gamma-mac': self.mac
        }

        resp = requests.post(f"{DataSync.serverUrl}/gamma", json={'data': dataset}, headers=headers)
        data = resp.json()
        self.lastSyncId = data['lastSyncId']
        print(f"Response: {data}")


    def next(self):

        recent = Gamma.find_all(start_id=self.lastSyncId, limit=25)

        if len(recent) == 0:
            print("No more samples to sync.")
            return False
        
        dataset = []
        
        for i, sample in enumerate(recent):
            # print(f"Sample {i+1} at {sample['timestamp']} with {len(sample['non_zero_bins'])} active bins")
            # Show first few non-zero bins
            # bins_preview = list(sample['non_zero_bins'].items())[:5]
            # print(f"  First few: {bins_preview}")

            # Send to central API
            # gamma-hostname
            # print(f"Sending sample {sample[0]} to central server...")

            id = sample.id
            timestamp = fromEpoch(sample.timestamp)
            sparse_data = sample.sparse_data

            # Format for PostgreSQL with millisecond precision
            milliseconds = int(round(timestamp.microsecond / 1000))
            postgres_datetime_string = timestamp.strftime('%Y-%m-%d %H:%M:%S') + f'.{milliseconds:03d}'

            data = {
                'id': id,
                'timestamp': postgres_datetime_string,
                'bins': sparse_data
            }

            dataset.append(data)

            # Keep track of the last timestamp processed
            # data_sync.lastSync = timestamp

        print(f"Updated lastSync to {data_sync.lastSyncId}")
        data_sync._add_sample(dataset)

        return True



# On each Pi
db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../sensor_data.db')
print(f"\nDatabase path: {db_path}")
Database.connect(db_path=db_path)

data_sync = DataSync()
data_sync.update_box_stats()

has_more = True

while has_more:
    print(f"Fetching samples after {data_sync.lastSyncId}...")
    has_more = data_sync.next()


print("Data sync complete.")