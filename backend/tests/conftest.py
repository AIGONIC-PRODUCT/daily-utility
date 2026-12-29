import pytest

from app.core.security_rate_limit import reset_in_memory_rate_limits


@pytest.fixture(autouse=True)
def _reset_rate_limits_between_tests():
    reset_in_memory_rate_limits()
    yield
    reset_in_memory_rate_limits()
