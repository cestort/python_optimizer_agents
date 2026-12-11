import pytest
N = [0]
def pytest_collection_modifyitems(items):
    N[0] = len(items)
