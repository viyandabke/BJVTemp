import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolated_artifacts(tmp_path_factory: pytest.TempPathFactory):
    """Keep evaluation artifacts out of the repository during tests."""

    patch = pytest.MonkeyPatch()
    patch.setenv("EVALS_ARTIFACT_DIR", str(tmp_path_factory.mktemp("eval-artifacts")))
    yield
    patch.undo()
