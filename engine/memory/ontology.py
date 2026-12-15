"""Ontology grounding for Cognee Cloud writes.

Cognee's server grounds entity extraction in an uploaded RDF ontology: upload once via
``POST /api/v1/ontologies`` (form ``ontology_key`` + ``ontology_file``), then pass
``ontology_key`` to ``/api/v1/remember``. Cognee 1.6.13's ``CloudClient.remember`` does not
forward ``ontology_key``, so this subclass adds the two ontology calls and a grounded
remember for plain-text documents (the only kind the runtime writes).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import aiohttp
from cognee.api.v1.serve.cloud_client import CloudClient

ONTOLOGY_DIR = Path(__file__).resolve().parent / "ontology"
DEFAULT_ONTOLOGY_PATH = ONTOLOGY_DIR / "swarm.ttl"
DEFAULT_ONTOLOGY_KEY = "swarm-engineering-v1"


class GroundedCloudClient(CloudClient):
    async def list_ontologies(self) -> dict:
        session = await self._get_session()
        async with session.get(f"{self.service_url}/api/v1/ontologies") as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Remote ontology list failed ({resp.status}): {await resp.text()}")
            return await resp.json()

    async def upload_ontology(self, key: str, path: Path, description: str = "") -> dict:
        session = await self._get_session()
        form = aiohttp.FormData()
        form.add_field("ontology_key", key)
        if description:
            form.add_field("description", description)
        form.add_field("ontology_file", path.read_bytes(), filename=path.name, content_type="text/turtle")
        async with session.post(f"{self.service_url}/api/v1/ontologies", data=form) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Remote ontology upload failed ({resp.status}): {await resp.text()}")
            return await resp.json()

    async def remember(self, data: Any, dataset_name: str = "main_dataset", **kwargs) -> dict:
        keys = kwargs.pop("ontology_key", None)
        if not keys or not isinstance(data, str):
            return await super().remember(data, dataset_name=dataset_name, **kwargs)
        session = await self._get_session()
        form = aiohttp.FormData()
        form.add_field("datasetName", dataset_name)
        for key in keys:
            form.add_field("ontology_key", key)
        form.add_field("data", io.BytesIO(data.encode("utf-8")), filename="record.txt", content_type="text/plain")
        async with session.post(f"{self.service_url}/api/v1/remember", data=form) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Remote remember failed ({resp.status}): {await resp.text()}")
            return await resp.json()
