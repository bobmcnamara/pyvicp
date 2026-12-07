# -*- coding: utf-8 -*-
"""Pure Python implementation of LeCroy VICP protocol


:copyright: 2003-2022 by Anthony Cake, Urs Schroffenegger, and Bob McNamara,
:see AUTHORS for more details.
:
:license: LGPL-2.1-or-later, see LICENSE for more details.
"""

from .error_status_register import EXR_LOOKUP
from .vicpclient import SERVER_PORT_NUM, Client, ProtocolError

__all__ = [
    "EXR_LOOKUP",
    "SERVER_PORT_NUM",
    "Client",
    "ProtocolError",
    "__version__",
]

try:
    from importlib.metadata import PackageNotFoundError, version
except ImportError:  # Python < 3.8
    from importlib_metadata import PackageNotFoundError, version  # type: ignore

try:
    __version__ = version("pyvicp")
except PackageNotFoundError:  # running from a source tree that isn't installed
    __version__ = "0.0.0+unknown"
