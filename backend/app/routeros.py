from urllib.parse import urlsplit
import httpx

class RouterOS:
    """Read-only REST adapter; credentials supplied by trusted server configuration."""
    def __init__(self, base_url: str, username: str, password: str, transport=None, verify=True):
        url = urlsplit(base_url)
        if url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None or url.path not in ("", "/") or url.query or url.fragment:
            raise ValueError("A plain HTTPS router origin is required")
        self.client = httpx.Client(base_url=base_url.rstrip("/") + "/rest/", auth=(username, password), timeout=5, verify=verify, follow_redirects=False, trust_env=False, transport=transport)
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.client.close()
    def identity(self):
        return self._get("system/identity", {".proplist": "name"})
    def users(self):
        return self._get("user-manager/user", {".proplist": ".id,name,disabled"})
    def profiles(self):
        return self._get("user-manager/profile", {".proplist": ".id,name,validity,starts-when"})
    def resource(self):
        return self._get("system/resource", {".proplist": "version"})
    def create_user(self, payload):
        response = self.client.put("user-manager/user", json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def update_user(self, user_id, payload):
        response = self.client.patch("user-manager/user/" + str(user_id), json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def delete_user(self, user_id):
        response = self.client.delete("user-manager/user/" + str(user_id))
        response.raise_for_status()
    def _get(self, path, params=None):
        response = self.client.get(path, params=params)
        response.raise_for_status()
        return response.json()
