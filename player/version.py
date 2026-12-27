"""Manifeste de version du lecteur (source unique de vérité).

Le workflow ``.github/workflows/release-windows.yml`` refuse de publier un tag
``vX.Y.Z`` dont la version ne correspond pas à ``__version__`` : mettre à jour
ce fichier avant de taguer.
"""
from __future__ import annotations

__version__ = "0.1.0"
APP_NAME = "MultiAudio Player"
