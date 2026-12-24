"""Carry the judge's weights to the machine that runs it, and put them together there.

    python scripts/judge_weights.py squeeze base/model.safetensors squeezed   # once per base
    python scripts/judge_weights.py slim taught reader judge                  # after teaching
    python scripts/judge_weights.py restore squeezed out taught               # on the host

The judge is a public 2-billion-parameter model with a small adapter taught on verdicts
(`scripts/train_judge.py`). Whole it is 3.8 GB, and the machine with the GPU may be a slow
link away. So the base goes over once, squeezed to 1.4 GB, and after each teaching only the
adapter follows, about 90 MB.

`squeeze` writes each row of a large matrix in steps of a twentieth of its own spread, which
is about what an 8-bit model keeps, and packs the steps with Huffman codes; small tensors go
over exactly. ``--used`` names a numpy file of booleans, one per token: tokens the texts never
hold are written more coarsely. `slim` joins adapters taught one on top of the other into one,
in half precision. `restore` checks every part against its digest, adds the adapter, and
writes a folder `ollama create` takes: the weights, and the tokenizer and config found beside
the parts.

Numpy only, which the tracker has already. `docs/judge.md` has the whole road.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

#: Steps to one standard deviation of a row, for the weights and for tokens never met.
FINE, COARSE = 20.0, 2.0
#: Bytes in a part: small enough to send again when a connection drops.
PART = 6 << 20
#: Below this many weights a tensor is not worth coding.
SMALL = 1_000_000
BESIDE = ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json",
          "vocab.json", "merges.txt")  # fmt: skip


def _header(path: Path) -> tuple[dict, int]:
    """A safetensors file's table of contents, and where its data begins."""
    with path.open("rb") as f:
        size = struct.unpack("<Q", f.read(8))[0]
        table = json.loads(f.read(size))
    table.pop("__metadata__", None)
    return table, 8 + size


def _write(path: Path, shapes: dict[str, list[int]], kind: str, blobs) -> None:
    """A safetensors file of two-byte numbers, its tensors in the order of `shapes`."""
    table, at = {"__metadata__": {"format": "pt"}}, 0
    for name, shape in shapes.items():
        size = 2 * int(np.prod(shape))
        table[name] = {"dtype": kind, "shape": shape, "data_offsets": [at, at + size]}
        at += size
    head = json.dumps(table, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 8)
    part = path.with_name(path.name + ".part")
    with part.open("wb") as f:
        f.write(struct.pack("<Q", len(head)) + head)
        for blob in blobs:
            f.write(blob)
    part.replace(path)


def _beside(source: Path, out: Path) -> None:
    """The small files a model needs beside its weights. Without their mode: a tokenizer
    that came read-only could not be written over the second time."""
    for name in BESIDE:
        if (source / name).is_file():
            shutil.copyfile(source / name, out / name)


def _to_float(raw: bytes, kind: str) -> np.ndarray:
    if kind == "F32":
        return np.frombuffer(raw, np.float32)
    if kind == "F16":
        return np.frombuffer(raw, np.float16).astype(np.float32)
    if kind == "BF16":
        return (np.frombuffer(raw, np.uint16).astype(np.uint32) << 16).view(np.float32)
    raise ValueError(f"cannot read {kind} weights")


def _to_bf16(x: np.ndarray) -> bytes:
    """Rounded to the nearest, ties to even, as torch does."""
    bits = np.ascontiguousarray(x, np.float32).view(np.uint32)
    return ((bits + 0x7FFF + ((bits >> 16) & 1)) >> 16).astype(np.uint16).tobytes()


# --- the base, once ------------------------------------------------------------------------


def _huffman(raw: bytes) -> bytes:
    pack = zlib.compressobj(9, zlib.DEFLATED, 15, 9, zlib.Z_HUFFMAN_ONLY)
    return pack.compress(raw) + pack.flush()


def _encode(name: str, shape: list[int], raw: bytes, used: np.ndarray | None) -> tuple[dict, bytes]:
    count = int(np.prod(shape))
    if len(shape) != 2 or count < SMALL:
        packed = zlib.compress(raw, 6)
        return {"name": name, "shape": shape, "how": "exact", "sizes": [len(packed)]}, packed
    weights = _to_float(raw, "BF16").reshape(shape)
    fine = np.full((shape[0], 1), FINE, np.float32)
    if used is not None and "embed" in name:
        fine[~used] = COARSE
    step = np.maximum(weights.std(1, keepdims=True), 1e-12) / fine
    codes = np.rint(weights / step)
    far = np.flatnonzero(np.abs(codes) > 127)  # kept as they were
    bits = [
        _huffman(np.clip(codes, -127, 127).astype(np.int8).tobytes()),
        zlib.compress(step.astype(np.float32).tobytes(), 6),
        zlib.compress(far.astype(np.uint32).tobytes(), 6),
        zlib.compress(np.frombuffer(raw, np.uint16)[far].tobytes(), 6),
    ]
    entry = {"name": name, "shape": shape, "how": "coded", "sizes": [len(b) for b in bits]}
    return entry, b"".join(bits)


def _decode(entry: dict, blob: bytes) -> np.ndarray:
    bits, at = [], 0
    for size in entry["sizes"]:
        bits.append(zlib.decompress(blob[at : at + size]))
        at += size
    if entry["how"] == "exact":
        return _to_float(bits[0], "BF16").reshape(entry["shape"])
    codes = np.frombuffer(bits[0], np.int8).reshape(entry["shape"]).astype(np.float32)
    weights = codes * np.frombuffer(bits[1], np.float32).reshape(-1, 1)
    weights.reshape(-1)[np.frombuffer(bits[2], np.uint32)] = _to_float(bits[3], "BF16")
    return weights


def squeeze(source: Path, out: Path, used: Path | None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    table, begins = _header(source)
    raw = np.memmap(source, np.uint8, "r")
    met = None if used is None else np.load(used)

    def one(name: str) -> tuple[dict, bytes]:
        if table[name]["dtype"] != "BF16":
            raise ValueError(f"{name} is {table[name]['dtype']}, not BF16")
        a, b = table[name]["data_offsets"]
        return _encode(name, table[name]["shape"], raw[begins + a : begins + b].tobytes(), met)

    with ThreadPoolExecutor(6) as pool:
        coded = list(pool.map(one, table))
    blob = b"".join(b for _, b in coded)
    parts = [blob[at : at + PART] for at in range(0, len(blob), PART)]
    for i, part in enumerate(parts):
        (out / f"p{i:04d}").write_bytes(part)
    index = {
        "records": [entry for entry, _ in coded],
        "parts": [[len(p), hashlib.sha256(p).hexdigest()] for p in parts],
    }
    (out / "index.json").write_text(json.dumps(index), encoding="utf-8")
    _beside(source.parent, out)
    print(f"{len(coded)} tensors in {len(parts)} parts, {len(blob) / 1e9:.2f} GB")


# --- the adapter, each time ----------------------------------------------------------------


def _adapter(folder: Path) -> tuple[int, dict[str, tuple[str, np.ndarray, np.ndarray]]]:
    """An adapter's rank, and per matrix its name and its two factors, scale included."""
    config = json.loads((folder / "adapter_config.json").read_text(encoding="utf-8"))
    path = folder / "adapter_model.safetensors"
    table, begins = _header(path)
    raw = np.memmap(path, np.uint8, "r")

    def get(name: str) -> np.ndarray:
        a, b = table[name]["data_offsets"]
        held = _to_float(raw[begins + a : begins + b].tobytes(), table[name]["dtype"])
        return held.reshape(table[name]["shape"])

    scale = config["lora_alpha"] / config["r"]
    return config["r"], {
        name.split("layers.", 1)[1].rsplit(".lora_A", 1)[0]: (
            name,
            get(name),
            scale * get(name.replace("lora_A", "lora_B")),
        )
        for name in table
        if ".lora_A" in name
    }


def slim(out: Path, folders: list[Path]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    taught = [_adapter(folder) for folder in folders]
    rank = sum(r for r, _ in taught)
    shapes, blobs = {}, []
    for key in sorted(set().union(*(pairs for _, pairs in taught))):
        here = [pairs[key] for _, pairs in taught if key in pairs]
        down = np.concatenate([a for _, a, _ in here])
        up = np.concatenate([b for _, _, b in here], 1)
        # Half precision loses least when the two factors are of a size.
        even = np.sqrt(
            np.maximum(np.linalg.norm(up, axis=0), 1e-12)
            / np.maximum(np.linalg.norm(down, axis=1), 1e-12)
        )
        for name, factor in (
            (here[0][0], down * even[:, None]),
            (here[0][0].replace("lora_A", "lora_B"), up / even[None]),
        ):
            shapes[name] = list(factor.shape)
            blobs.append(factor.astype(np.float16).tobytes())
    _write(out / "adapter_model.safetensors", shapes, "F16", blobs)
    config = {"r": rank, "lora_alpha": rank}
    (out / "adapter_config.json").write_text(json.dumps(config), encoding="utf-8")
    size = (out / "adapter_model.safetensors").stat().st_size
    print(f"{len(shapes) // 2} matrices of rank {rank}, {size / 1e6:.0f} MB")


def restore(parts: Path, out: Path, folder: Path | None) -> None:
    index = json.loads((parts / "index.json").read_text(encoding="utf-8"))
    whole = bytearray()
    for i, (size, digest) in enumerate(index["parts"]):
        part = (parts / f"p{i:04d}").read_bytes()
        if len(part) != size or hashlib.sha256(part).hexdigest() != digest:
            raise SystemExit(f"part {i} is damaged: send it again")
        whole += part
    blob = memoryview(bytes(whole))
    pairs = _adapter(folder)[1] if folder is not None else {}
    met: set[str] = set()
    starts, at = [], 0
    for entry in index["records"]:
        starts.append(at)
        at += sum(entry["sizes"])

    def one(entry: dict, start: int) -> bytes:
        weights = _decode(entry, blob[start : start + sum(entry["sizes"])])
        key = entry["name"].split("layers.", 1)[-1].rsplit(".weight", 1)[0]
        if key in pairs:
            _, down, up = pairs[key]
            weights = weights + up @ down
            met.add(key)
        return _to_bf16(weights)

    out.mkdir(parents=True, exist_ok=True)
    shapes = {entry["name"]: entry["shape"] for entry in index["records"]}
    with ThreadPoolExecutor(4) as pool:
        _write(out / "model.safetensors", shapes, "BF16", pool.map(one, index["records"], starts))
    if met != set(pairs):
        raise SystemExit(f"the adapter is for another model: {sorted(set(pairs) - met)[:3]}")
    _beside(parts, out)
    (out / "Modelfile").write_text("FROM .\n", encoding="utf-8")
    size = (out / "model.safetensors").stat().st_size
    print(f"{out}: {size / 1e9:.2f} GB, {len(met)} matrices taught")
    print(f"now: ollama create dc-judge:<date> -f {out / 'Modelfile'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    what = parser.add_subparsers(dest="what", required=True)
    one = what.add_parser("squeeze", help="the base, once")
    one.add_argument("source", type=Path)
    one.add_argument("out", type=Path)
    one.add_argument("--used", type=Path)
    one = what.add_parser("slim", help="adapters taught one on top of the other, as one")
    one.add_argument("out", type=Path)
    one.add_argument("adapters", type=Path, nargs="+")
    one = what.add_parser("restore", help="base and adapter, as a folder for `ollama create`")
    one.add_argument("parts", type=Path)
    one.add_argument("out", type=Path)
    one.add_argument("adapter", type=Path, nargs="?")
    args = parser.parse_args()
    if args.what == "squeeze":
        squeeze(args.source, args.out, args.used)
    elif args.what == "slim":
        slim(args.out, args.adapters)
    else:
        restore(args.parts, args.out, args.adapter)


if __name__ == "__main__":
    main()
