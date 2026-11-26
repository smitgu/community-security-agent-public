"""Thin client for the Lumbrook Payouts v2 API, used by payout-gateway."""

from __future__ import annotations

import httpx

from .secrets import read_secret
from .settings import CONFIG


class LumbrookError(RuntimeError):
    pass


class LumbrookClient:
    def __init__(self) -> None:
        cfg = CONFIG["lumbrook"]
        secret = read_secret(cfg["api_key"]["secret_ref"])  # Vaultmere, via workload identity
        self._http = httpx.Client(
            base_url=cfg["base_url"],
            headers={
                "Authorization": f"Bearer {secret}",
                "Lumbrook-Org": cfg["org_id"],
            },
            timeout=cfg["timeouts"]["request_seconds"],
        )

    def _call(self, method: str, path: str, **kwargs) -> dict:
        r = self._http.request(method, path, **kwargs)
        if r.status_code >= 400:
            raise LumbrookError(f"{method} {path} -> {r.status_code} {r.text[:200]}")
        return r.json() if r.content else {}

    # --- batches:write -------------------------------------------------------------
    def create_batch(self, reference: str, items: list[dict], start_on_hold: bool = True) -> dict:
        """Create a batch. Items reference beneficiaries by ID; Lumbrook pays the bank details
        or wallet address stored on the beneficiary at release time."""
        return self._call(
            "POST",
            "/batches",
            json={"reference": reference, "start_on_hold": start_on_hold, "items": items},
            headers={"Idempotency-Key": reference},
        )

    # --- releases:manage -----------------------------------------------------------
    def pause_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/batches/{batch_id}/pause")

    def resume_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/batches/{batch_id}/resume")

    # --- payouts:read --------------------------------------------------------------
    def get_batch(self, batch_id: str) -> dict:
        return self._call("GET", f"/batches/{batch_id}")

    def list_items(self, batch_id: str, state: str | None = None) -> list[dict]:
        params = {"state": state} if state else {}
        return self._call("GET", f"/batches/{batch_id}/items", params=params)["items"]

    # --- beneficiaries:write -------------------------------------------------------
    def create_beneficiary(self, external_id: str, name: str, email: str, payout: dict) -> dict:
        """payout is {"bank": {...}} or {"wallet_address": "0x..."} for stablecoin merchants."""
        return self._call(
            "POST",
            "/beneficiaries",
            json={"external_id": external_id, "name": name, "email": email, **payout},
        )

    def update_beneficiary_contact(self, beneficiary_id: str, fields: dict) -> dict:
        allowed = set(CONFIG["beneficiary_sync"]["update_fields"])
        body = {k: v for k, v in fields.items() if k in allowed}
        return self._call("PATCH", f"/beneficiaries/{beneficiary_id}", json=body)
