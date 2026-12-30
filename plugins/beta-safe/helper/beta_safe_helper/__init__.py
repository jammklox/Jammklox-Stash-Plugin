"""Beta Safe helper: censoring proxy in front of Stash."""

import os

# onnxruntime 1.32+ reports usage to Microsoft unless this is set before it is loaded
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
