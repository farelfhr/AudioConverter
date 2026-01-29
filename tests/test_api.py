import io

from fastapi.testclient import TestClient

from main import app


client = TestClient(app)


def test_health_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_invalid_file_extension_returns_error() -> None:
    # Upload a .txt file which should fail extension validation.
    file_content = io.BytesIO(b"not an audio file")
    files = {
        "file": ("invalid.txt", file_content, "text/plain"),
    }

    response = client.post("/api/convert", files=files)

    assert response.status_code == 400
    body = response.json()
    assert "error" in body
    assert isinstance(body["error"], str)
    assert "extension" in body["error"].lower()

