import pytest
from fastapi.testclient import TestClient
from backend.main import app


@pytest.mark.parametrize("path", ["/", "/api/health", "/api/config", "/api/dataset", "/api/dataset?source=uploads"])
def test_local_service(path):
    with TestClient(app) as client:
        response = client.get(path)
        assert response.status_code == 200
        if path.startswith("/api/"):
            assert isinstance(response.json(), (dict, list))


def test_numeric_export():
    import numpy as np
    from backend.engine.jsonutil import json_safe

    values = np.array([1.5, np.nan, np.inf, -np.inf])
    assert json_safe({"series": values}) == {"series": [1.5, None, None, None]}
