"""Tag Review service: looks at pictures and scenes, suggests tags and names, learns from the answers."""

import os

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")   # onnxruntime must not report usage
