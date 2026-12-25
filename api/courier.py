"""Courier client for tracking and cancelling. Booking itself is done by n8n."""
import time

import httpx

from . import config


class CourierError(Exception):
    pass


class Courier:
    def __init__(self, transport=None):
        self.http = httpx.Client(base_url=config.COURIER_URL, timeout=8, transport=transport)
        self.token, self.expires = None, 0

    def _refresh(self):
        r = self.http.post(config.COURIER_URL + "/oauth/token", data={"grant_type": "client_credentials"},
                           auth=(config.COURIER_CLIENT_ID, config.get("COURIER_CLIENT_SECRET")))
        if r.status_code != 200:
            raise CourierError(f"courier login failed ({r.status_code})")
        body = r.json()
        self.token, self.expires = body["access_token"], time.time() + body["expires_in"] - 60

    def call(self, method, path):
        try:
            for attempt in (1, 2):
                if time.time() > self.expires:
                    self._refresh()
                r = self.http.request(method, config.COURIER_URL + path, headers={"Authorization": f"Bearer {self.token}"})
                if r.status_code == 401 and attempt == 1:
                    self.expires = 0  # expired early, so log in again once
                    continue
                break
        except httpx.HTTPError as e:
            raise CourierError(f"courier not reachable: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise CourierError(f"courier answered {r.status_code}")
        return r.json()

    def track(self, number):
        return self.call("GET", f"/shipments/{number}")

    def cancel(self, number):
        return self.call("POST", f"/shipments/{number}/cancel")


client = Courier()
