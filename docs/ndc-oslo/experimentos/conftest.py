"""Reusa los fixtures del repo (red cerrada, mundo congelado, DB en memoria) sin tocar api/app ni api/tests."""
from tests.conftest import *  # noqa: F401,F403
from tests.golden.conftest import *  # noqa: F401,F403
