import pytest

from app.core.config import settings
from app.core.security_rate_limit import reset_in_memory_rate_limits


@pytest.fixture(autouse=True)
def _isolate_test_settings_and_rate_limits():
    orig_env = settings.app_env
    orig_seed = settings.seed_test_accounts
    orig_otp_dev = settings.otp_dev_mode
    settings.app_env = "test"
    settings.seed_test_accounts = True
    settings.otp_dev_mode = True
    reset_in_memory_rate_limits()
    try:
        yield
    finally:
        settings.app_env = orig_env
        settings.seed_test_accounts = orig_seed
        settings.otp_dev_mode = orig_otp_dev
        reset_in_memory_rate_limits()
