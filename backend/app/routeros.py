import re
from urllib.parse import urlsplit
import httpx

def record_id(value: str) -> str:
    """Validate a RouterOS record ID before using it as a REST path segment."""
    if (not isinstance(value, str) or value in (".", "..")
            or not re.fullmatch(r"[A-Za-z0-9*_.-]{1,64}", value)):
        raise ValueError("Invalid RouterOS record ID")
    return value


class RouterOS:
    """User Manager REST adapter; credentials supplied by trusted configuration."""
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
        return self._get("user-manager/profile", {".proplist": ".id,name,name-for-users,comment,validity,starts-when,override-shared-users"})
    def resource(self):
        return self._get("system/resource", {".proplist": "version"})
    def settings(self):
        return self._get("user-manager", {".proplist": "enabled,use-profiles"})
    def create_user(self, payload):
        response = self.client.put("user-manager/user", json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def update_user(self, user_id, payload):
        response = self.client.patch("user-manager/user/" + record_id(user_id), json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def delete_user(self, user_id):
        self._delete("user-manager/user/" + record_id(user_id))
    def limitations(self):
        return self._get("user-manager/limitation", {".proplist": ".id,name,comment,download-limit,upload-limit,transfer-limit,uptime-limit,rate-limit-rx,rate-limit-tx,reset-counters-interval"})
    def create_profile(self, payload):
        return self._put("user-manager/profile", payload)
    def update_profile(self, profile_id, payload):
        return self._patch("user-manager/profile/" + record_id(profile_id), payload)
    def delete_profile(self, profile_id):
        self._delete("user-manager/profile/" + record_id(profile_id))
    def create_limitation(self, payload):
        return self._put("user-manager/limitation", payload)
    def update_limitation(self, limitation_id, payload):
        return self._patch("user-manager/limitation/" + record_id(limitation_id), payload)
    def delete_limitation(self, limitation_id):
        self._delete("user-manager/limitation/" + record_id(limitation_id))
    def profile_limitations(self):
        return self._get("user-manager/profile-limitation", {".proplist": ".id,profile,limitation,from-time,till-time,weekdays,comment"})
    def create_profile_limitation(self, payload):
        return self._put("user-manager/profile-limitation", payload)
    def delete_profile_limitation(self, link_id):
        self._delete("user-manager/profile-limitation/" + record_id(link_id))
    def sessions(self):
        return self._get("user-manager/session", {".proplist": ".id,user,started,ended,active,download,upload,uptime,calling-station-id,nas-ip-address,status"})
    def monitor_user(self, username):
        users = self.users()
        if isinstance(users,dict):
            users = [users]
        match = next((user for user in users if isinstance(user,dict) and user.get("name")==username),None)
        if not match:
            raise ValueError("User Manager username not found")
        response = self.client.post("user-manager/user/monitor", json={"numbers": str(match.get(".id") or username), "once": ""})
        response.raise_for_status()
        return response.json() if response.content else []
    def user_profiles(self, username=None):
        params = {".proplist": ".id,user,profile,end-time,state"}
        if username:
            params["user"] = username
        return self._get("user-manager/user-profile", params)
    def assign_profile(self, username, profile_name):
        return self._put("user-manager/user-profile", {"user": username, "profile": profile_name})
    def delete_user_profile(self, assignment_id):
        self._delete("user-manager/user-profile/" + record_id(assignment_id))
    def activate_user_profile(self, assignment_id):
        response = self.client.post("user-manager/user-profile/activate-user-profile", json={"numbers": record_id(assignment_id)})
        response.raise_for_status()
        return response.json() if response.content else {}
    def _put(self, path, payload):
        response = self.client.put(path, json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def _patch(self, path, payload):
        response = self.client.patch(path, json=payload)
        response.raise_for_status()
        return response.json() if response.content else {}
    def _delete(self, path):
        response = self.client.delete(path)
        response.raise_for_status()
    def _get(self, path, params=None):
        response = self.client.get(path, params=params)
        response.raise_for_status()
        return response.json()
