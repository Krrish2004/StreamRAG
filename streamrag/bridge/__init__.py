"""Bridge module for processing code changes into graph updates.

This module provides the DeltaGraphBridge class which orchestrates
the process of converting code changes into graph node and edge updates.
Split into focused submodules for maintainability.
"""
# Temporarily import from _original.py during refactoring
# Once refactoring is complete, this will import from processor.py
from streamrag.bridge._original import DeltaGraphBridge

__all__ = ["DeltaGraphBridge"]
