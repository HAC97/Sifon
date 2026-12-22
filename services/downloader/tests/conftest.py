import pytest


@pytest.fixture(autouse=True)
def _own_data_dir(tmp_path_factory, monkeypatch):
    """No test may read or write the preferences, history and logs of whoever runs it."""
    monkeypatch.setenv("SIFON_DATA_DIR", str(tmp_path_factory.mktemp("data")))
