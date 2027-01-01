"""How the service and its worker process talk: <I length of the head> <I length of the payload> head (JSON) payload (bytes)."""

import json
import struct


def pack(head, payload=b""):
    h = json.dumps(head).encode()
    return struct.pack("<II", len(h), len(payload)) + h + payload


def read(fh):
    """From a file. None at the end."""
    top = fh.read(8)
    if len(top) < 8:
        return None
    a, b = struct.unpack("<II", top)
    return json.loads(fh.read(a)), fh.read(b)


async def receive(reader):
    """From an asyncio.StreamReader. Raises IncompleteReadError when the other side has ended."""
    a, b = struct.unpack("<II", await reader.readexactly(8))
    return json.loads(await reader.readexactly(a)), await reader.readexactly(b)
