"""Private, receipt-pinned inputs. Only visible() is a source of search prompts."""
import hashlib
import io
import json
import zipfile
from pathlib import Path


RUN = "07e09abfbd8a4aa0ad6df4ef88d59a11"
REVISION = "57bbd254e161585873f56950ff19ba6dc4aeb66c"
SOURCE = "18b930e41ef9556022f1a16e3e7dde026abc126b"
CHECKPOINT = "1800550ae85cb6a20e62dfe87d5754a67faa7b478ea3cc854583fc10d77cf84e"
MANIFEST = "6205d5e9bc733ac102dce5ba4575cf8505481af4c70ed7c91bc400f968abe32f"
CORPUS = "20a4e40dbfd98c1e8760da71b25059c36ff2844526ec97f522b7d1c024b088c4"
EARLIER = "e4d013514a3f29f024564ae8a7afb1cee2361f894a606b69c834ccfe91dd4ac8"


def check(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"receipt mismatch for {path.name}")
    return path


def rows(path):
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            with z.open(name) as f:
                for line in f:
                    yield json.loads(line)


class Export:
    def __init__(self, folder):
        self.folder = Path(folder)
        manifest, = rows(check(self.folder / "00-manifest-001.zip", MANIFEST))
        if (manifest["generation"], manifest["revision"], manifest["checkpoint_digest"]) != (
                29, REVISION, CHECKPOINT):
            raise ValueError("different publication")
        self.files = manifest["files"]
        self.coverage = manifest["visible"]
        if self.coverage["exported"] + self.coverage["unavailable"] != manifest["indexed"]:
            raise ValueError("unaccounted prompt")

    def part(self, number):
        name, = [key for key in self.files if key.startswith(f"{number:02d}-")]
        return check(self.folder / name, self.files[name])

    def visible(self):
        seen = set()
        for entry, indices, values in rows(self.part(4)):
            if entry in seen or not 0 < len(indices) <= 20 or len(set(indices)) != len(indices):
                raise ValueError(f"invalid visible split {entry}")
            seen.add(entry)
            yield entry, tuple(zip(indices, values, strict=True))
        if len(seen) != self.coverage["exported"]:
            raise ValueError("incomplete prompt projection")

    def memberships(self):
        return rows(self.part(2))

    def programs(self):
        return rows(self.part(3))

    def verification(self):
        # These are exported canonical pairs. File hashes identify the claimed
        # original, but a projection cannot be promoted to authenticated raw bytes.
        return rows(self.part(5))

    def reports(self):
        return rows(self.part(1))

    def verify(self, catalog, earlier=None):
        import torch
        from oeis_learn.discovery_windows import window
        from oeis_learn.learning import Learner
        from oeis_learn.state import check_model_receipt

        receipt = json.loads(check(Path(catalog), CORPUS).read_bytes())
        if receipt["snapshot"]["commit"] != REVISION or not receipt["objects_verified"]:
            raise ValueError("invalid inventory")
        for name, digest in self.files.items():
            check(self.folder / name, digest)
        records = list(self.reports())
        saves = {r["metrics"]["save_generation"]: r["metrics"] for r in records if r["kind"] == "save"}
        progress = [r["metrics"] for r in records if r["kind"] == "progress"]
        summary = window(progress[1], progress[-1])
        if any(s["run_id"] != RUN or s["catalog_revision"] != REVISION for s in saves.values()):
            raise ValueError("different run")
        if saves[29]["source_revision"] != SOURCE:
            raise ValueError("wrong overnight revision")
        models = {29: self.part(6)}
        if earlier:
            models.update(dict.fromkeys([1, 18], check(Path(earlier), EARLIER)))
        verified = {}
        for g, path in models.items():
            with zipfile.ZipFile(path) as z:
                raw = z.read(f"model-{g:08d}.pt")
            model = torch.load(io.BytesIO(raw), map_location="cpu", weights_only=True)
            save = saves[g]
            expected = {key: save[key] for key in ("run_id", "catalog_revision", "model_version", "source_revision")}
            # Only generation 29 has an independent whole-checkpoint receipt.
            expected.update(generation=g, checkpoint_digest=CHECKPOINT if g == 29 else
                            model["publication"]["checkpoint_digest"])
            check_model_receipt(model, expected, save["compact_weights_sha256"])
            Learner(torch.device("cpu")).load_compact(model)
            verified[g] = expected["model_version"]
        return dict(models=verified, visible=sum(1 for _ in self.visible()),
                    gaps=self.coverage["unavailable"], interval=summary)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export")
    parser.add_argument("catalog")
    parser.add_argument("--earlier")
    args = parser.parse_args()
    print(json.dumps(Export(args.export).verify(args.catalog, args.earlier)))
