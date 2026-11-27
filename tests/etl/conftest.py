import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from pg_target import provision_test_db


@pytest.fixture
def target_db():
    with provision_test_db() as database:
        yield database
