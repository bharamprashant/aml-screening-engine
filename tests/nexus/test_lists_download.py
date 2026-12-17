import pytest

from nexus import __main__ as cli


def test_web_page_is_not_a_list():
    assert cli.looks_like_web_page(b"\xef\xbb\xbf<!DOCTYPE html><html>")
    assert cli.looks_like_web_page(b"  <html><body>Maintenance")
    assert not cli.looks_like_web_page(b'<?xml version="1.0"?><export>')


def test_download_refuses_web_page_after_retries(monkeypatch):
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"<!DOCTYPE html><html>blocked</html>"
    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda *a, **k: R())
    with pytest.raises(cli.SourceUnavailable):
        cli.download("https://example.invalid/x", attempts=2, wait=0)
