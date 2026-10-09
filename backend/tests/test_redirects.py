from app.auth.redirects import sanitize_next


def test_sanitize_next_allows_internal_paths():
    assert sanitize_next("/command-center") == "/command-center"
    assert sanitize_next("/projects/new") == "/projects/new"


def test_sanitize_next_rejects_open_redirects():
    assert sanitize_next("https://evil.example") == "/dashboard"
    assert sanitize_next("//evil.example") == "/dashboard"
    assert sanitize_next("/login") == "/dashboard"
    assert sanitize_next(None) == "/dashboard"