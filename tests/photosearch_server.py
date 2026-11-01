"""Test launcher for the Chrome scenario of the photo search (tests/test_web_photosearch_e2e.py): the real review_server app with a FAKE face engine and a
gallery of deterministic synthetic embeddings (the blind-subset faces are written into the gallery file on purpose, to prove that they are never returned).
Usage: python tests/photosearch_server.py <port>   (environment as for `python -m review_server`; REVIEW_PHOTO_SEARCH=1 is set by the caller)
No model is loaded and no real photograph is involved."""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def emb_for(face_id):
    v = np.random.default_rng(int(hashlib.sha1(face_id.encode()).hexdigest()[:8], 16)).normal(size=512).astype(np.float32)
    return v / np.linalg.norm(v)


class FakeEngine:
    def __init__(self, targets):
        self.targets = targets

    def faces(self, rgb):
        h, w = rgb.shape[:2]
        return [{"box": [w * 0.1, h * 0.15, w * 0.3, h * 0.4], "score": 0.99, "emb": emb_for(self.targets[0])},
                {"box": [w * 0.55, h * 0.2, w * 0.25, h * 0.35], "score": 0.9, "emb": emb_for(self.targets[1])}]


def main():
    import uvicorn
    from review_server import db, photosearch as PS, repo
    from review_server.app import create_app
    from review_server.config import Settings
    from review_server.routes_explore import Index
    port = int(sys.argv[1])
    settings = Settings.from_env()
    settings.photo_search_per_min = int(os.environ.get("PS_PER_MIN", settings.photo_search_per_min))
    app = create_app(settings)
    conn = db.connect(app.state.db_path)
    pkg = repo.active_package(conn)
    idx = Index(conn, pkg["package_id"])
    every = {}
    for r in conn.execute("SELECT item_id, payload_json FROM items WHERE task='image'"):
        for f in json.loads(r["payload_json"]).get("faces") or []:
            every[f["id"]] = r["item_id"]
    conn.close()
    fids = sorted(every)
    npz, js = PS.gallery_paths(settings.data_dir)
    npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez(npz, emb=np.stack([emb_for(f) for f in fids]), face_ids=np.array(fids), image_ids=np.array([every[f] for f in fids]))
    js.write_text(json.dumps({"format": PS.GALLERY_FORMAT, "package_id": pkg["package_id"], "n_faces": len(fids), "n_images": len(set(every.values()))}))
    visible = sorted(idx.face_image)
    blind_face = [f for f in fids if every[f] in idx.blind][0]
    app.state.photo_engine = FakeEngine([visible[0], blind_face])
    uvicorn.run(app, host="127.0.0.1", port=port, server_header=False)


if __name__ == "__main__":
    main()
