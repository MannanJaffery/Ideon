"""Vector indexes: Qdrant when reachable, otherwise a persisted local numpy index."""

from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any, Protocol

import numpy as np

log = logging.getLogger("kb.index")


class VectorIndex(Protocol):
    backend: str

    def ids(self) -> set[str]: ...

    def reset(self, embedder_name: str, dim: int) -> None: ...

    def embedder_name(self) -> str | None: ...

    def upsert(self, ids: list[str], vectors: np.ndarray, payloads: list[dict[str, Any]]) -> None: ...

    def delete(self, ids: list[str]) -> None: ...

    def search(
        self,
        qvec: np.ndarray,
        k: int,
        source: str | None = None,
        date_ord_from: int | None = None,
        allowed: set[str] | None = None,
    ) -> list[tuple[str, float]]: ...

    def flush(self) -> None: ...


class LocalNumpyIndex:
    """Brute-force cosine index persisted to ``<dir>/vectors.npz`` (+ ``vectors.meta.json``)."""

    backend = "numpy"

    def __init__(self, directory: Path | None = None) -> None:
        self.dir = directory
        self._ids: list[str] = []
        self._pos: dict[str, int] = {}
        self._vecs = np.zeros((0, 0), dtype=np.float32)
        self._source: list[str] = []
        self._date: list[int] = []
        self._emb_name: str | None = None
        self._dirty = False
        self._load()

    def _paths(self) -> tuple[Path, Path] | None:
        if self.dir is None:
            return None
        return self.dir / "vectors.npz", self.dir / "vectors.meta.json"

    def _load(self) -> None:
        paths = self._paths()
        if paths is None or not paths[0].exists() or not paths[1].exists():
            return
        try:
            meta = json.loads(paths[1].read_text(encoding="utf-8"))
            with np.load(paths[0], allow_pickle=False) as data:
                self._ids = [str(x) for x in data["ids"].tolist()]
                self._vecs = data["vecs"].astype(np.float32)
                self._date = [int(x) for x in data["dates"].tolist()]
            self._source = list(meta["sources"])
            self._emb_name = meta["embedder"]
            self._pos = {i: n for n, i in enumerate(self._ids)}
        except Exception as exc:
            log.warning("could not load local vector index (%s); will rebuild", exc)
            self._ids, self._pos, self._source, self._date = [], {}, [], []
            self._vecs = np.zeros((0, 0), dtype=np.float32)
            self._emb_name = None

    def ids(self) -> set[str]:
        return set(self._ids)

    def embedder_name(self) -> str | None:
        return self._emb_name

    def reset(self, embedder_name: str, dim: int) -> None:
        self._ids, self._pos, self._source, self._date = [], {}, [], []
        self._vecs = np.zeros((0, dim), dtype=np.float32)
        self._emb_name = embedder_name
        self._dirty = True

    def upsert(self, ids: list[str], vectors: np.ndarray, payloads: list[dict[str, Any]]) -> None:
        if not ids:
            return
        if self._vecs.shape[1] != vectors.shape[1]:
            self._vecs = np.zeros((0, vectors.shape[1]), dtype=np.float32)
        new_rows: list[np.ndarray] = []
        for i, vec, pay in zip(ids, vectors, payloads, strict=True):
            if i in self._pos:
                n = self._pos[i]
                self._vecs[n] = vec
                self._source[n] = pay.get("source", "")
                self._date[n] = int(pay.get("date_ord", 0))
            else:
                self._pos[i] = len(self._ids)
                self._ids.append(i)
                self._source.append(pay.get("source", ""))
                self._date.append(int(pay.get("date_ord", 0)))
                new_rows.append(vec)
        if new_rows:
            self._vecs = np.vstack([self._vecs, np.stack(new_rows).astype(np.float32)])
        self._dirty = True

    def delete(self, ids: list[str]) -> None:
        drop = {i for i in ids if i in self._pos}
        if not drop:
            return
        keep = [n for n, i in enumerate(self._ids) if i not in drop]
        self._vecs = self._vecs[keep]
        self._ids = [self._ids[n] for n in keep]
        self._source = [self._source[n] for n in keep]
        self._date = [self._date[n] for n in keep]
        self._pos = {i: n for n, i in enumerate(self._ids)}
        self._dirty = True

    def search(
        self,
        qvec: np.ndarray,
        k: int,
        source: str | None = None,
        date_ord_from: int | None = None,
        allowed: set[str] | None = None,
    ) -> list[tuple[str, float]]:
        if not self._ids:
            return []
        mask = np.ones(len(self._ids), dtype=bool)
        if source:
            mask &= np.array([s == source for s in self._source], dtype=bool)
        if date_ord_from:
            mask &= np.array([d == 0 or d >= date_ord_from for d in self._date], dtype=bool)
        if allowed is not None:
            mask &= np.array([i in allowed for i in self._ids], dtype=bool)
        idx = np.flatnonzero(mask)
        if idx.size == 0:
            return []
        sims = self._vecs[idx] @ qvec.astype(np.float32)
        order = np.argsort(-sims)[:k]
        return [(self._ids[int(idx[o])], float(sims[o])) for o in order]

    def flush(self) -> None:
        paths = self._paths()
        if paths is None or not self._dirty:
            return
        assert self.dir is not None
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp_npz = self.dir / "vectors.tmp.npz"
        np.savez_compressed(
            tmp_npz,
            ids=np.array(self._ids, dtype=str),
            vecs=self._vecs,
            dates=np.array(self._date, dtype=np.int64),
        )
        os.replace(tmp_npz, paths[0])
        paths[1].write_text(
            json.dumps({"embedder": self._emb_name, "sources": self._source}), encoding="utf-8"
        )
        self._dirty = False


class QdrantIndex:
    """Qdrant-backed index (server via QDRANT_URL, or an injected client e.g. ':memory:' for tests)."""

    backend = "qdrant"

    def __init__(self, url: str | None = None, collection: str = "ideon_chunks", client: Any = None) -> None:
        from qdrant_client import QdrantClient

        self.collection = collection
        self.client = client or QdrantClient(url=url, timeout=10)
        self._emb_name: str | None = None
        self._dim: int | None = None
        if self.client.collection_exists(collection):
            meta = self.client.retrieve(collection, ids=[self._pid("__meta__")], with_payload=True)
            if meta:
                self._emb_name = (meta[0].payload or {}).get("embedder")

    @staticmethod
    def _pid(evidence_id: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, evidence_id))

    def ids(self) -> set[str]:
        out: set[str] = set()
        if not self.client.collection_exists(self.collection):
            return out
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=1000, offset=offset, with_payload=["eid"], with_vectors=False
            )
            out.update(str(p.payload["eid"]) for p in points if p.payload and "eid" in p.payload)
            if offset is None:
                break
        return out

    def embedder_name(self) -> str | None:
        return self._emb_name

    def reset(self, embedder_name: str, dim: int) -> None:
        from qdrant_client import models

        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE)
        )
        self._dim, self._emb_name = dim, embedder_name
        self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(
                    id=self._pid("__meta__"),
                    vector=[1.0] + [0.0] * (dim - 1),
                    payload={"embedder": embedder_name, "meta": True},
                )
            ],
        )

    def upsert(self, ids: list[str], vectors: np.ndarray, payloads: list[dict[str, Any]]) -> None:
        from qdrant_client import models

        for start in range(0, len(ids), 256):
            sl = slice(start, start + 256)
            self.client.upsert(
                self.collection,
                points=[
                    models.PointStruct(id=self._pid(i), vector=v.tolist(), payload={"eid": i, **p})
                    for i, v, p in zip(ids[sl], vectors[sl], payloads[sl], strict=True)
                ],
            )

    def delete(self, ids: list[str]) -> None:
        from qdrant_client import models

        self.client.delete(
            self.collection, points_selector=models.PointIdsList(points=[self._pid(i) for i in ids])
        )

    def search(
        self,
        qvec: np.ndarray,
        k: int,
        source: str | None = None,
        date_ord_from: int | None = None,
        allowed: set[str] | None = None,
    ) -> list[tuple[str, float]]:
        from qdrant_client import models

        must: list[Any] = []
        if source:
            must.append(models.FieldCondition(key="source", match=models.MatchValue(value=source)))
        if date_ord_from:
            must.append(
                models.Filter(
                    should=[
                        models.FieldCondition(key="date_ord", range=models.Range(gte=date_ord_from)),
                        models.FieldCondition(key="date_ord", match=models.MatchValue(value=0)),
                    ]
                )
            )
        flt = models.Filter(
            must=must or None,
            must_not=[models.FieldCondition(key="meta", match=models.MatchValue(value=True))],
        )
        limit = k if allowed is None else max(k * 20, 400)
        res = self.client.query_points(
            self.collection, query=qvec.tolist(), query_filter=flt, limit=limit, with_payload=["eid"]
        ).points
        hits = [(str(p.payload["eid"]), float(p.score)) for p in res if p.payload and "eid" in p.payload]
        if allowed is not None:
            hits = [h for h in hits if h[0] in allowed]
        return hits[:k]

    def flush(self) -> None:
        return None


def probe_qdrant(url: str, timeout: float = 2.0) -> bool:
    import httpx

    try:
        return httpx.get(f"{url.rstrip('/')}/collections", timeout=timeout).status_code == 200
    except Exception:
        return False


def build_index(data_dir: Path | None, qdrant_url: str | None = None, use_qdrant: bool = True) -> VectorIndex:
    """Qdrant when ``QDRANT_URL`` is reachable, else the persisted local numpy index."""
    url = qdrant_url if qdrant_url is not None else os.getenv("QDRANT_URL", "")
    if use_qdrant and url:
        if probe_qdrant(url):
            try:
                return QdrantIndex(url=url)
            except Exception as exc:
                log.warning("Qdrant reachable but unusable (%s); using local index", exc)
        else:
            log.info("QDRANT_URL=%s not reachable; using local numpy index", url)
    return LocalNumpyIndex(data_dir)
