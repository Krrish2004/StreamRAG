"""Bridge module for processing code changes into graph updates.

This module provides the DeltaGraphBridge class which orchestrates
the process of converting code changes into graph node and edge updates.
Split into focused submodules for maintainability.
"""
from streamrag.bridge.processor import DeltaGraphBridge

__all__ = ["DeltaGraphBridge"]
