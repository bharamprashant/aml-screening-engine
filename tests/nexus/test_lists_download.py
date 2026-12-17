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


def test_public_tenants_use_the_public_max_age(tmp_path, monkeypatch):
    from nexus import public
    from nexus.db import Tenant, make_engine, make_sessionmaker
    S = make_sessionmaker(make_engine(f"sqlite:///{tmp_path}/p.db"))
    with S.begin() as s:
        public.ensure_public_tenants(s)
        pol = s.get(Tenant, public.SANDBOX).policy
        ages = {r["authority"]: r["max_age_hours"] for r in pol["required_sources"]}
    assert ages == {a: public.PUBLIC_MAX_AGE_HOURS for a in public.real_sources()}
