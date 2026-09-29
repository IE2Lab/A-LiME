"""Modern, local optical chemical structure recognition.

Neural model imports and downloads occur only when recognition is requested.
"""

from .pipeline import extract

__all__ = ["extract"]
__version__ = "0.1.0"
