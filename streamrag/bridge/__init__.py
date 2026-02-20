"""Bridge module for processing code changes into graph updates.

This module provides the DeltaGraphBridge class which orchestrates
the process of converting code changes into graph node and edge updates.
Split into focused submodules for maintainability.
"""
from streamrag.bridge.processor import DeltaGraphBridge
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.edge_resolver import EdgeResolver

__all__ = [
    "DeltaGraphBridge",
    "ExternalDetector",
    "NodeFinder",
    "EdgeCreator",
    "EdgeResolver",
]
