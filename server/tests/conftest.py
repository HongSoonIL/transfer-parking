import json

import pytest

from config import FIXTURES_DIR


@pytest.fixture
def load_fixture():
    def _load(rel: str):
        path = FIXTURES_DIR / rel
        if not path.exists():
            pytest.skip(f"fixture 없음: {rel}")
        return json.loads(path.read_text(encoding="utf-8"))

    return _load
