import os
import uuid


def get_hex_mac_address():

    # Get the MAC address as an integer
    mac_int = uuid.getnode()

    # Convert the integer to its hexadecimal representation
    # hex() returns a string prefixed with '0x', which needs to be removed
    mac_hex = hex(mac_int).replace('0x', '')

    # Ensure the MAC address is 12 characters long (6 bytes * 2 hex digits)
    # and pad with leading zeros if necessary
    mac_hex = mac_hex.zfill(12)

    # Format the MAC address with colons for readability (optional)
    formatted_mac = ':'.join(mac_hex[i:i+2] for i in range(0, 12, 2))
    return formatted_mac


def disc_space_info():
    return {            
        'discFree': str(round(os.statvfs('/').f_bavail * os.statvfs('/').f_frsize / (1024 * 1024))),  # in MB
        'discTotal': str(round(os.statvfs('/').f_blocks * os.statvfs('/').f_frsize / (1024 * 1024))),  # in MB
        'discAvailable': str(round(os.statvfs('/').f_bfree * os.statvfs('/').f_frsize / (1024 * 1024))),  # in MB
    }


def os_info():
    return {
        'hostname': os.uname().nodename,
        'os': os.uname().sysname,
        'osVersion': os.uname().release,
    }
