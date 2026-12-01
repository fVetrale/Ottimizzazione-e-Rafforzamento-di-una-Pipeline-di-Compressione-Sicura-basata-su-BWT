"""Light scrypt parameters for the tests that are not about the KDF.

The real parameters take about 0.3 s per call. ``secure_keys`` reads them at
every call, so patching the parent process is enough: the spawned workers never
run scrypt.
"""

import os
import sys
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import secure_keys


def light_scrypt():
    """Context manager (or patcher) that lowers the scrypt cost and restores it."""
    return mock.patch.multiple(secure_keys, SCRYPT_N=2**4, SCRYPT_R=1, SCRYPT_P=1)


class LightScryptMixin:
    """Light scrypt for a whole TestCase, restored even if setUpClass fails."""

    @classmethod
    def setUpClass(cls):
        patcher = light_scrypt()
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        super().setUpClass()
