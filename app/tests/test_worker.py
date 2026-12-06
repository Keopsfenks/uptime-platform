import worker


def test_unreachable_url_is_not_ok():
    result = worker.check_url("http://127.0.0.1:1")

    assert result["ok"] is False
    assert result["status_code"] is None
    assert result["error"]


class FakeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_successful_url_is_ok(monkeypatch):
    monkeypatch.setattr(worker.urllib.request, "urlopen",
                        lambda request, timeout: FakeResponse())

    result = worker.check_url("https://example.com")

    assert result["ok"] is True
    assert result["status_code"] == 200


def test_non_http_scheme_is_refused():
    result = worker.check_url("file:///etc/passwd")

    assert result["ok"] is False
    assert result["error"] == "unsupported scheme"
