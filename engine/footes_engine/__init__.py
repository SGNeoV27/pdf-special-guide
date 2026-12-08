"""Footes PDF Editor document engine.

The engine runs as a separate process beside the desktop app. It reads one
JSON request per line on stdin and writes one JSON reply per line on stdout.
Every change to a document happens here; the interface only asks.
"""

__version__ = "0.1.0"
