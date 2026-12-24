"""Authorized resource source: the catalog behind search_resources and submit_downloads."""

from urllib.parse import quote

from ..errors import AgentError
from ..i18n import msg
from .http import HTTP, endpoint, secret


def resource_object(value):
    if not isinstance(value, dict):
        raise AgentError("remote_error", msg("provider_resource"))
    return value


class HTTPResourceSource:
    """JSON catalog over HTTP. Replies are untrusted; the service validates every field it uses."""

    def __init__(self, settings):
        token = settings.get("token_env") or settings.get("token_file")
        self.headers = {"Authorization": f"Bearer {secret(settings, 'token')}"} if token else {}
        self.http = HTTP(endpoint(settings))

    def search(self, query, limit):
        return resource_object(self.http.json("/search", query={"q": query, "limit": limit}, headers=self.headers))

    def item(self, resource_id):
        return resource_object(self.http.json("/items/" + quote(resource_id, safe=""), query=None, headers=self.headers))
