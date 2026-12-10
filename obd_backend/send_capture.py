"""
FILE OVERVIEW
Re-sends a saved capture to the backend.

Usage: python send_capture.py captures/<file>.json
Loads the JSON and POSTs it to /captures via capture.post_capture(). Handy for
testing diagnosis without a car, or retrying a failed upload.
"""

import json, sys
from capture import post_capture

with open(sys.argv[1]) as f:
    post_capture(json.load(f))