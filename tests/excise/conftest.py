import pytest


@pytest.fixture(autouse=True, scope="session")
def sample_vendors():
    """Every test starts from the bundled sample vendors, whatever the shell
    has EXCISE_VENDORS set to."""
    mp = pytest.MonkeyPatch()
    mp.delenv("EXCISE_VENDORS", raising=False)
    yield
    mp.undo()
