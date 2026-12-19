"""Phase 8: hospital discovery and location services.

A separate component from the emergency engine (Phase 3): nothing here imports the emergency, NLP, ML, RAG or assistant packages, and none of them imports this one.
"""
from .distance_service import calculate_distance
from .hospital_search import find_nearby_hospitals, get_hospital_details, search_hospitals
from .location_service import LocationError, validate_coordinates

__all__ = ["calculate_distance", "find_nearby_hospitals", "get_hospital_details", "search_hospitals", "LocationError", "validate_coordinates"]
