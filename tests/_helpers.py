import os
import unittest


class HermeticEnv(unittest.TestCase):
    """Test case that saves and restores os.environ, clearing proxy and BRAWN/BRAIN vars."""

    _ENV_VARS_TO_CLEAR = (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "NO_PROXY",
        "no_proxy",
        "BRAWN_API_BASE",
        "BRAWN_API_KEY",
        "BRAWN_TIMEOUT",
        "BRAIN_PACK_DIR",
    )

    def setUp(self) -> None:
        self._saved_env = dict(os.environ)
        for var in self._ENV_VARS_TO_CLEAR:
            os.environ.pop(var, None)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._saved_env)


def fake_gh_pat() -> str:
    """Return a fake GitHub personal access token built via concatenation."""
    return "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz"


def fake_openai_key() -> str:
    """Return a fake OpenAI API key built via concatenation."""
    return "sk-" + "1234567890abcdefghijklmnopqrstuvwxyz"


def fake_google_key() -> str:
    """Return a fake Google API key built via concatenation."""
    return "AIza" + "SyDummyTestKeyValue123456789012345"


def fake_db_uri() -> str:
    """Return a fake database URI built via concatenation."""
    return "postgres://user:" + "password" + "@localhost:5432/dbname"
