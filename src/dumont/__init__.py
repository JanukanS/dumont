"""Dumont: prototype MCP servers whose tools reload as you edit their source.

.. include:: ../../README.md
"""

from dumont.server import Dumont, discover_functions, serve

__all__ = ["Dumont", "discover_functions", "serve"]
