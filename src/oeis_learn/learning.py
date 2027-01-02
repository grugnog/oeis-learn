"""Joint updates from verified, ungrounded writer targets."""

import hashlib
import json
from collections import OrderedDict
from time import thread_time, monotonic_ns

import torch
from torch.nn import functional as F

from . import TRAINING_DRAW_SIZE, _native
from .encoder import Encoder, upload_features
from .timing import CoordinatorTiming
from .training_snapshot import CurrentTraining
from .writer import BOS, PAD, VOCAB, Writer


def model_compatibility():
    return dict(architecture="encoder-writer-v1", vocabulary=VOCAB, primes=_native.primes())


def compact_model(saved, publication):
    if publication["model_version"] != saved["version"]:
        raise ValueError("model version differs from publication")
    return dict(format=1, publication=publication, compatibility=model_compatibility(),
                **{name: {key: value.detach().to(device="cpu", copy=True) for key, value in saved[name].items()}
                   for name in ("encoder", "writer")})


def update_tensor_digest(digest, tensor):
    """Feed exactly the logical CPU bytes of a frozen tensor to the digest."""
    octets = tensor.detach().cpu().contiguous().reshape(-1).view(torch.uint8)
    # A uint8 view handles every saved dtype, including bfloat16. Keep
    # storage offsets and omit unused capacity in a sliced tensor.
    try:
        buffer = octets.numpy()
    except RuntimeError:
        # PyTorch also runs without its optional NumPy bridge. Bound the
        # temporary list even for a large optimizer tensor in an old save.
        for start in range(0, octets.numel(), 65536):
            digest.update(bytes(octets[start:start + 65536].tolist()))
    else:
        digest.update(buffer)


def compact_weights_digest(model):
    digest = hashlib.sha256()
    for module in ("encoder", "writer"):
        for name, tensor in sorted(model[module].items()):
            metadata = json.dumps((module, name, str(tensor.dtype), tuple(tensor.shape)))
            digest.update(metadata.encode() + b"\0")
            update_tensor_digest(digest, tensor)
    return digest.hexdigest()


def targets(rows, device):
    labels = torch.nn.utils.rnn.pad_sequence(
        [torch.tensor(row, dtype=torch.long) for row in rows],
        batch_first=True,
        padding_value=PAD,
    ).to(device)
    start = torch.full_like(labels[:, :1], BOS)
    return torch.cat((start, labels[:, :-1]), dim=1), labels


def prompt_key(prompt):
    # Archived alternatives can have distinct ordered visible terms for one entry.
    return prompt["revision"], prompt["entry"], tuple(map(tuple, prompt["terms"]))


def evidence_weight(held_out):
    return held_out / (held_out + 80)


def token_loss(logits, labels, weights):
    loss = F.cross_entropy(
        logits.transpose(1, 2), labels, reduction="none", ignore_index=PAD
    )
    return ((loss.sum(1) / labels.ne(PAD).sum(1).clamp_min(1)) * weights).mean()


class Learner:
    def __init__(self, device, timing=None):
        self.timing = timing or CoordinatorTiming()
        self.device = device
        self._unsettled = False
        self.encoder = Encoder().to(device).eval()
        self.writer = Writer().to(device).eval()
        self.encoder.timing = self.writer.timing = self.timing
        self.parameters = list(self.encoder.parameters()) + list(
            self.writer.parameters()
        )
        self.optimizer = torch.optim.AdamW(self.parameters, lr=3e-4)
        self.prepared = {}
        self.feature_prep_cpu_seconds = 0.0
        self.memories = OrderedDict()
        self.signature = self.parameter_versions()

    def ensure_ready(self):
        if self._unsettled:
            raise RuntimeError("unsettled model update, recover the last complete save")

    def parameter_versions(self):
        return tuple(p._version for p in self.parameters)

    def invalidate(self):
        self.writer.version += 1
        self.memories.clear()
        self.signature = self.parameter_versions()

    def cached(self, cache, key, create):
        if key not in cache:
            cache[key] = create()
            if len(cache) > 32:
                cache.popitem(last=False)
        cache.move_to_end(key)
        return cache[key]

    def inputs(self, prompts, *, started=None):
        if started is None:
            started = thread_time()
        with self.timing.span("prepare_input"):
            keys = [prompt_key(p) for p in prompts]
            missing = {k: p["terms"] for k, p in zip(keys, prompts) if k not in self.prepared}
            if self.timing.enabled:
                self.timing.counters["feature_requests"] += len(keys)
                self.timing.counters["feature_computations"] += len(missing)
            if missing:
                self.prepared.update(zip(missing, _native.features(list(missing.values())), strict=True))
            packed = _native.pack_features([self.prepared[k] for k in keys])
            if self.timing.enabled:
                self.timing.counters["input_bytes"] += (len(packed[2]) + len(packed[3]) +
                    sum(len(data) for bucket in packed[1] for data in bucket[1:]))
                self.timing.counters["input_positions"] += packed[0][0] * packed[0][1]
                self.timing.counters["input_terms"] += sum(len(p["terms"]) for p in prompts)
            self.feature_prep_cpu_seconds += thread_time() - started
        with self.timing.span("upload_input"):
            return upload_features(packed, self.device, self.timing.first_input if self.timing.enabled else None)

    @torch.no_grad()
    def encode(self, prompts):
        self.ensure_ready()
        if self.signature != self.parameter_versions():
            self.invalidate()
        key = tuple(map(prompt_key, prompts))
        if self.timing.enabled:
            self.timing.counters["encoder_requests"] += 1
            self.timing.counters["encoder_cache_hits"] += int(key in self.memories)
        return self.cached(self.memories, key, lambda: self.encoder(self.inputs(prompts)))

    def update(self, archive: CurrentTraining, rng, draw_sizes=(TRAINING_DRAW_SIZE,)):
        self.ensure_ready()
        if not archive.examples:
            return 0
        if self.timing.enabled:
            self.timing.begin_batch(self.writer.version)
            if self.timing.update_gate:
                self.timing.update_gate(self.timing, "start")
            start = self.timing.wall
        started = thread_time()
        with self.timing.span("training_draw"):
            prompts, rows, weights = [], [], []
            sampled, draws = archive.sample_batch(rng, draw_sizes, self.writer.version)
            for entry, (prompt, target, weight) in draws:
                weights.append(weight)
                prompts.append(dict(entry=entry, revision=archive.revision, terms=prompt))
                rows.append(target)
        self.encoder.train()
        self.writer.train()
        applied = False

        def optimize():
            # A return from AdamW only confirms submission on an accelerator.
            # Backward and step depend on the current PyTorch stream.
            if self.timing.details:
                self.timing.counters["optimizer.permit_ns"] += monotonic_ns() - requested
                self.timing.counters["optimizer.permits"] += 1
            self._unsettled = True
            self.optimizer.step()
            if torch.device(self.device).type == "cuda":
                with self.timing.span("optimizer_completion"):
                    event = torch.cuda.Event()
                    event.record(torch.cuda.current_stream(self.device))
                    event.synchronize()

        try:
            batch = self.inputs(prompts, started=started)
            with self.timing.span("forward_loss"):
                memory, padding = self.encoder(batch)
                with self.timing.span("targets"):
                    inputs, labels = targets(rows, self.device)
                if self.timing.enabled:
                    tokens, positions = sum(map(len, rows)), labels.numel()
                    self.timing.counters["train_target_tokens"] += tokens
                    self.timing.counters["train_target_positions"] += positions
                    for row in rows:
                        self.timing.counters[f"train_length_{len(row)}"] += 1
                    self.timing.shape("training_labels", labels)
                    self.timing.shape("training_memory", memory)
                with self.timing.span("prediction"):
                    logits = self.writer(inputs, memory, padding)
                with self.timing.span("loss"):
                    loss = token_loss(logits, labels, torch.tensor(weights, device=self.device))
                with self.timing.span("clear_gradients"):
                    self.optimizer.zero_grad(set_to_none=True)
            with self.timing.span("backward"):
                loss.backward()
            with self.timing.span("optimizer"):
                requested = monotonic_ns() if self.timing.details else None
                if not archive.apply(sampled, self.writer.version, optimize):
                    return 0
                # Never expose a changed writer while the usage outcome is unknown.
                self.invalidate()
                applied = True
                self._unsettled = False
                self.timing.optimizer_returned()
        except BaseException:
            if self._unsettled:
                _native.uncertain_update(archive._db)
            raise
        finally:
            if not applied:
                self.optimizer.zero_grad(set_to_none=True)
            self.encoder.eval()
            self.writer.eval()
        if self.timing.enabled:
            t = self.timing
            t.updates.append(dict(batch=t.batch, page=t.pages, consumed=t.model_version, published=self.writer.version,
                                  start_ns=start, end_ns=t.wall, examples=len(rows), tokens=tokens,
                                  positions=positions, draws=len(draw_sizes)))
            if t.update_gate:
                t.update_gate(t, "end")
        return len(rows)

    def capture(self):
        self.ensure_ready()
        return dict(
            version=self.writer.version,
            encoder=self.encoder.state_dict(),
            writer=self.writer.state_dict(),
            optimizer=self.optimizer.state_dict(),
        )

    def load_compact(self, model):
        if model["format"] != 1 or model["compatibility"] != model_compatibility():
            raise ValueError("incompatible compact model")
        for name, module in (("encoder", self.encoder), ("writer", self.writer)):
            supplied, expected = model[name], module.state_dict()
            if supplied.keys() != expected.keys() or any(
                supplied[k].shape != t.shape or supplied[k].dtype != t.dtype
                or supplied[k].layout != t.layout or not torch.isfinite(supplied[k]).all().item()
                for k, t in expected.items()
            ):
                raise ValueError(f"invalid compact {name} weights")
            module.load_state_dict(supplied, strict=True)
        self.writer.version = model["publication"]["model_version"]
        self.signature = self.parameter_versions()
        self.prepared.clear()
        self.memories.clear()

    def restore_optimizer(self, saved, trained):
        try:
            self.optimizer.load_state_dict(saved)
            initialized = self.optimizer.state
            if (initialized or trained) and set(initialized) != set(self.parameters):
                raise ValueError("incomplete parameter state")
            for group in self.optimizer.param_groups:
                # load_state_dict bypasses AdamW's constructor checks. Exercise the
                # saved options on one disposable scalar on the actual resume device.
                options = {key: group[key] for key in self.optimizer.defaults
                           if key != "decoupled_weight_decay"}  # AdamW sets this internally.
                probe = torch.ones((), device=self.device, requires_grad=True)
                probe_optimizer = torch.optim.AdamW([probe], **options)
                probe.grad = torch.ones_like(probe)
                probe_optimizer.step()
                valid = [torch.isfinite(probe.detach())]
                keys = ["exp_avg", "exp_avg_sq"]
                if group["amsgrad"]:
                    keys.append("max_exp_avg_sq")
                for p in group["params"]:
                    if p not in initialized:
                        continue
                    values = initialized[p]
                    step = values["step"]
                    if not isinstance(step, torch.Tensor) or step.ndim != 0:
                        raise ValueError("invalid step tensor")
                    value = step.item()
                    if type(value) not in (float, int) or not float(value).is_integer() or value < 1:
                        raise ValueError("invalid step count")
                    for key in keys:
                        moment = values[key]
                        if (not isinstance(moment, torch.Tensor) or moment.layout != torch.strided
                                or moment.shape != p.shape or moment.dtype != p.dtype):
                            raise ValueError(f"invalid {key} tensor")
                        valid.append(torch.isfinite(moment).all())
                        if key != "exp_avg":
                            valid.append((moment >= 0).all())
                if not torch.stack(valid).all().item():
                    raise ValueError("nonfinite update or invalid moment values")
        except (torch.OutOfMemoryError, torch.AcceleratorError):
            raise
        except (KeyError, IndexError, ValueError, TypeError, RuntimeError, AttributeError, AssertionError) as exc:
            raise ValueError(f"incompatible optimizer state: {exc}") from exc

    def restore(self, state, *, trained=False):
        try:
            version = state["version"]
            if type(version) is not int or version < 0:
                raise ValueError("invalid model version")
            self.encoder.load_state_dict(state["encoder"], strict=True)
            self.writer.load_state_dict(state["writer"], strict=True)
            for name, model in (("encoder", self.encoder), ("writer", self.writer)):
                finite = [torch.isfinite(t).all() for t in model.state_dict().values() if t.is_floating_point()]
                if not torch.stack(finite).all().item():
                    raise ValueError(f"nonfinite {name} weights")
            self.restore_optimizer(state["optimizer"], trained)
            self.writer.version = version
            self.signature = self.parameter_versions()
            self.memories.clear()
        except (torch.OutOfMemoryError, torch.AcceleratorError):
            raise
        except (KeyError, ValueError, RuntimeError, TypeError) as exc:
            raise ValueError(f"incompatible learner checkpoint: {exc}") from exc


@torch.no_grad()
def related_log_probabilities(learner, prompt, rows):
    """Raw teacher-forced mean over the complete legal target, including EOS.

    The native grammar validates every row before prediction. We never mask
    logits here. A different token budget could change a masked denominator.
    """
    if not rows:
        return []
    _native.render_batch([len(row) for row in rows], rows)
    if learner.writer.training or learner.encoder.training:
        raise ValueError("related scoring requires evaluation mode")
    memory, padding = learner.encode([prompt])
    inputs, labels = targets(rows, learner.device)
    logits = learner.writer(inputs, memory.expand(len(rows), -1, -1),
                            padding.expand(len(rows), -1))
    selected = logits.log_softmax(dim=-1).gather(-1, labels.unsqueeze(-1)).squeeze(-1)
    selected.masked_fill_(labels == PAD, 0)
    return (selected.sum(1) / labels.ne(PAD).sum(1)).cpu().tolist()
