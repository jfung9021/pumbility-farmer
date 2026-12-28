"""Find superseded tier artifacts after the caller verifies a completed publication.

This module has no storage writes. Reads must use the caller's locked inventory.
Follow publication and computation identities separately: a new refresh can reuse
a prior numerical producer or publish fresh detail shards over its checkpoints.
"""
from __future__ import annotations

from collections.abc import Callable
import hashlib
import re

from production_tiers import (
    PREFIX, _preparation_ordinal, _preparation_total, digest, public_digest,
    validate_current_tier_publication,
)
from pumbility_contract import (
    combined_tier_blob_path, official_scoring_manifest_path, require_current_tiers,
)
from tier_computation_cache import PREFIX as COMPUTATIONS, index_path
from tier_pipeline_checkpoints import PREFIX as CHECKPOINTS
from tier_public import DETAIL_PREFIX, tier_detail_generated_at


_RELEASES = "analysis/private/tier-releases/"
_AUDIT = _RELEASES + "latest.json"
_OFFICIAL = official_scoring_manifest_path().rsplit("/", 1)[0] + "/"
# Mutable score-profile shards have a fixed key space and are not snapshots.
_MANAGED = (
    DETAIL_PREFIX, _OFFICIAL + "captures/", _OFFICIAL + "refreshes/", _RELEASES + "baselines/",
    CHECKPOINTS, COMPUTATIONS,
    *(PREFIX + part + "/" for part in (
        "generations", "fits", "fit-components", "training-general", "general",
        "goal-artifacts", "goal-jobs",
    )),
)
_HASH = re.compile("[0-9a-f]{64}")


def _check(condition, reason):
    if not condition:
        raise ValueError("Cannot retire tier artifacts: " + reason)


def _hash(value):
    _check(isinstance(value, str) and _HASH.fullmatch(value), "invalid content identity")
    return value


def _details_prefix(generation):
    return DETAIL_PREFIX + hashlib.sha256(generation.encode()).hexdigest() + "/"


class _TierRoots:
    def __init__(self, keys, read_json):
        self.keys = keys
        self.read_json = read_json
        self.keep = set()
        self.states = {}

    def require(self, path):
        _check(path in self.keys, "missing referenced artifact " + path)
        self.keep.add(path)

    def pointer(self, path):
        self.require(path)
        value = self.read_json(path)
        _check(isinstance(value, dict), "missing JSON pointer " + path)
        return value

    def official(self, inputs):
        manifest = self.pointer(official_scoring_manifest_path())
        _check(digest(manifest) == inputs["officialManifest"]
               and set(manifest["captures"]) == {"Phoenix2"}, "inconsistent official manifest")
        capture = manifest["captures"]["Phoenix2"]
        relative = "captures/Phoenix2-" + _hash(capture["sha256"]) + ".json"
        _check(capture["path"] == relative, "inconsistent official capture identity")
        self.require(_OFFICIAL + relative)

    def references(self, value):
        # Includes all fitted cohorts, compressed phase inputs, stages and any
        # publication overlays. Never require a read of a large gzip object here.
        if isinstance(value, dict):
            if "blobSha256" in value or "validation" in value and "stage" in value:
                _check(value["path"] == CHECKPOINTS + _hash(value["blobSha256"]) + ".json.gz"
                       and value["validation"] == "transition-validated-v1",
                       "inconsistent checkpoint pointer")
                _hash(value["payloadSha256"])
            for child in value.values():
                self.references(child)
        elif isinstance(value, list):
            for child in value:
                self.references(child)
        elif isinstance(value, str) and value.startswith(PREFIX):
            self.require(value)

    def generation(self, generation, payload):
        _check(generation not in self.states, "cyclic computation reference")
        root = PREFIX + "generations/" + _hash(generation) + "/"
        state = self.pointer(root + "state.json")
        self.states[generation] = state
        ready = state["ready"]
        _check(state["version"] == 1 and state["generation"] == generation
               and digest(state["identity"]) == generation
               and ready["path"] == root + "public.json", "inconsistent tier generation")
        published = self.pointer(ready["path"])
        require_current_tiers(published)
        pub = validate_current_tier_publication(published)
        _check((payload is None or payload == published)
               and ready["payloadSha256"] == digest(published)
               and pub["publicPayloadSha256"] == public_digest(published)
               and pub["inputs"] == state["identity"]
               and pub["computationIdentity"] == digest(state["computationIdentity"])
               and published["generatedAtUtc"] == state["createdAtUtc"],
               "publication differs from the verified ready pointer")
        self.references(state)
        borrowed = state.get("computationGeneration")
        _check(pub.get("reusedComputation") is bool(borrowed), "inconsistent computation reuse")
        if borrowed:
            producer, previous_view = self.generation(borrowed, None)
            parent = self.states[borrowed]
            _check(state["computationCreatedAtUtc"] == parent["createdAtUtc"],
                   "inconsistent computation timestamp")
            if state.get("completedNumericReuse"):
                _check(state["numericIdentity"] == parent["numericIdentity"]
                       and state["stages"] == parent["stages"], "inconsistent numerical reuse")
            else:
                _check(state["computationIdentity"] == parent["computationIdentity"]
                       and ready["archivePath"] == parent["ready"]["archivePath"]
                       and ready["archiveSha256"] == parent["ready"]["archiveSha256"],
                       "inconsistent borrowed computation")
        else:
            producer = generation
            _check(state["fitsReady"] and state["stages"]
                   and _preparation_ordinal(state) == _preparation_total(state)
                   and len(state["fitReferences"]) == len(state["preparedFitInputs"]),
                   "incomplete tier inputs")
            predecessor = state["general"]
            for stage in state["stages"]:
                _check(stage["predecessorSha256"] == predecessor["payloadSha256"],
                       "broken stage checkpoint chain")
                predecessor = stage
            for item, ref in zip(state["preparedFitInputs"], state["fitReferences"]):
                fit_id = digest({"inputs": ref["identity"], "code": state["identity"]["modelCode"]})
                _check(all(ref[k] == item[k] for k in ("goal", "mode", "source", "identity"))
                       and ref["path"] == PREFIX + "fits/product-only/" + fit_id + ".json",
                       "inconsistent tier fit pointer")

        _check(pub["computedGeneration"] == producer
               and pub["computedInputs"] == self.states[producer]["identity"]
               and pub["fullArtifactPath"] == ready["archivePath"]
               and pub["fullArtifactSha256"] == ready["archiveSha256"],
               "inconsistent archive provenance")
        if not borrowed or state.get("completedNumericReuse"):
            archive = state["archive"]
            latest = (state.get("widthOverlay") or state.get("tailOverlay") or state.get("goalOverlay")
                      or state["stages"][-1])
            _check(archive == latest and archive["path"] == ready["archivePath"]
                   and archive["payloadSha256"] == ready["archiveSha256"],
                   "final checkpoint differs from the publication archive")
            expected_view = (_details_prefix(generation), state["createdAtUtc"])
        else:
            expected_view = previous_view
        view = published["tierListView"]
        _check(view["kind"] == "list" and view["detailsAvailable"] is True
               and (view["detailsPrefix"], tier_detail_generated_at(published)) == expected_view,
               "inconsistent chart detail generation")
        return producer, expected_view

    def cache_indexes(self):
        # Cache indexes are optional. Only indexes resolving to live producers
        # or the exact General checkpoint can accelerate this generation again.
        for state in self.states.values():
            for kind, field in (("preparation", "preparationDescriptor"),
                                ("pipeline", "computationIdentity"),
                                ("numeric-pipeline", "numericIdentity")):
                identity = state.get(field)
                if not identity:
                    continue
                key = index_path(kind, identity)
                if key not in self.keys or key in self.keep:
                    continue
                entry = self.read_json(key)
                if not entry or entry.get("generation") not in self.states:
                    continue
                target = self.states[entry["generation"]]
                _check(entry["version"] == 1 and entry["identity"] == identity == target[field],
                       "inconsistent active computation cache identity")
                if kind == "preparation":
                    _check(entry["computationIdentity"] == target["computationIdentity"],
                           "inconsistent preparation index")
                if kind == "numeric-pipeline":
                    _check(entry["reference"] == target["stages"][-1],
                           "inconsistent numerical checkpoint index")
                self.keep.add(key)
            if general := state.get("general"):
                key = COMPUTATIONS + "general/" + _hash(general["identity"]) + ".json"
                if key in self.keys:
                    entry = self.pointer(key)
                    _check(entry["version"] == 1 and digest(entry["identity"]) == general["identity"]
                           and entry["reference"] == general, "inconsistent General cache identity")

    def release(self, current):
        # Keep a restore copy and the release audit only for the selected publication.
        current_hash = current["payloadSha256"]
        self.keep.add(_RELEASES + "baselines/" + current_hash + ".json")
        if _AUDIT in self.keys:
            audit = self.read_json(_AUDIT)
            _check(isinstance(audit, dict), "invalid tier release audit")
            if _hash(audit["tierSha256"]) == current_hash:
                _check(audit.get("candidatePath", current["path"]) == current["path"],
                       "inconsistent release candidate path")
                self.keep.add(_AUDIT)


def tier_retirements(keys: set[str], read_json: Callable[[str], dict | None]) -> set[str]:
    """Return only obsolete tier and scoring objects, or raise before any deletion."""
    roots = _TierRoots(keys, read_json)
    try:
        head = roots.pointer(combined_tier_blob_path())
        require_current_tiers(head)
        publication = validate_current_tier_publication(head)
        inputs = publication["inputs"]
        roots.official(inputs)
        generation = digest(inputs)
        _, (prefix, _) = roots.generation(generation, head)
        for bucket in range(32):
            roots.require(f"{prefix}{bucket:02x}.json")
        roots.cache_indexes()
        roots.release(roots.states[generation]["ready"])
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError("Cannot retire tier artifacts: incomplete tier references") from exc
    return {key for key in keys - roots.keep if key == _AUDIT or key.startswith(_MANAGED)}
