import pytest

from estatewatch.config import SHARED, load_source


@pytest.fixture
def read_fixture():
    def read(name: str) -> str:
        return (SHARED / "fixtures" / "immoland" / name).read_text(encoding="utf-8")

    return read


@pytest.fixture
def source():
    return load_source("immoland")
