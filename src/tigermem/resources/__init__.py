"""Typed resource namespaces for TigerMem."""

from tigermem.resources.common import ResourceBase
from tigermem.resources.decisions import DecisionsResource
from tigermem.resources.entities import EntitiesResource
from tigermem.resources.maintenance import MaintenanceResource
from tigermem.resources.preferences import PreferencesResource
from tigermem.resources.relations import RelationsResource
from tigermem.resources.sources import SourcesResource

__all__ = [
    "DecisionsResource",
    "EntitiesResource",
    "MaintenanceResource",
    "PreferencesResource",
    "RelationsResource",
    "ResourceBase",
    "SourcesResource",
]
