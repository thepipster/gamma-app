from datetime import datetime


def fromEpoch(epoch_milliseconds):
    # Convert milliseconds to seconds
    epoch_seconds = epoch_milliseconds / 1000.0
    # Create a datetime object from the epoch time
    dt_object = datetime.fromtimestamp(epoch_seconds)
    return dt_object


# Convert datetime to epoch milliseconds
def toEpoch(datetime_string):
    
    # Try multiple datetime formats to handle different inputs
    formats_to_try = [
        "%Y-%m-%dT%H:%M:%S.%fZ",      # ISO 8601 with Z (UTC)
        "%Y-%m-%dT%H:%M:%S.%f",       # ISO 8601 without Z
        "%Y-%m-%dT%H:%M:%SZ",         # ISO 8601 without microseconds, with Z
        "%Y-%m-%dT%H:%M:%S",          # ISO 8601 without microseconds or Z
        "%Y-%m-%d %H:%M:%S.%f",       # Original format with microseconds
        "%Y-%m-%d %H:%M:%S",          # Original format without microseconds
    ]
    
    dt_object = None
    for datetime_format in formats_to_try:
        try:
            # 1. Parse the datetime string into a datetime object
            dt_object = datetime.strptime(datetime_string, datetime_format)
            break
        except ValueError:
            continue
    
    if dt_object is None:
        raise ValueError(f"Unable to parse datetime string: {datetime_string}")

    # 2. Get the Unix timestamp (seconds since epoch)
    unix_timestamp_seconds = dt_object.timestamp()

    # 3. Convert to milliseconds and cast to integer
    epoch_milliseconds = int(unix_timestamp_seconds * 1000)

    print(f"Datetime string: {datetime_string}")
    print(f"Epoch milliseconds: {epoch_milliseconds}")

    return epoch_milliseconds    