from urllib.parse import urlsplit
import httpx

class RouterOS:
    """Read-only REST adapter; credentials supplied by trusted server configuration."""
    def __init__(self, base_url: str, username: str, password: str, transport=None):
        url = urlsplit(base_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
            raise ValueError("A plain HTTPS router origin is required")
        self.client = httpx.Client(base_url=base_url.rstrip("/") + "/rest/", auth=(username, password), timeout=5, verify=True, follow_redirects=False, transport=transport)
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.client.close()
    def identity(self):
        return self._get("system/identity")
    def users(self):
        return self._get("user-manager/user", {".proplist": ".id,name,disabled"})
    def _get(self, path, params=None):
        response = self.client.get(path, params=params)
        response.raise_for_status()
        return response.json()
