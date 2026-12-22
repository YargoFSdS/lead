import importlib
import sys


def test_python_version() -> None:
    assert sys.version_info[:2] >= (3, 12)


def test_app_importable() -> None:
    importlib.import_module("app")
