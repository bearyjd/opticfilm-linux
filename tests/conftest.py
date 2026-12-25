import pytest

from opticfilm_linux.sweepstore import save_sweep
from synthetic import make_sweep


@pytest.fixture(autouse=True)
def isolated_scanner_paths(tmp_path, monkeypatch):
    """Keep scanner locks, logs and scan scratch files out of the real home folder."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    # The app's old work area: in the test's own folder, never the real home folder. The test folder
    # is under /tmp, which the app rightly refuses; tests about that refusal call
    # work_area.unsafe_reason or restore place_problem themselves.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    from opticfilm_linux.app import work_area

    monkeypatch.setattr(work_area, "place_problem", lambda path: "")


@pytest.fixture
def synthetic_sweep_dir(tmp_path):
    """A stored 600 dpi four-slide sweep with a few dust specks."""
    directory = tmp_path / "sweep"
    save_sweep(make_sweep(dpi=600, dust=12), directory)
    return directory


@pytest.fixture(scope="session")
def sweep600_dir(tmp_path_factory):
    """A stored 600 dpi four-slide sweep, shared by the whole session (read-only)."""
    directory = tmp_path_factory.mktemp("sweep600") / "sweep"
    save_sweep(make_sweep(dpi=600), directory)
    return directory
