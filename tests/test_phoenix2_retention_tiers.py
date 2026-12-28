"""Tier reachability is evaluated against a single, read-only inventory."""
from copy import deepcopy
import hashlib
import unittest

from phoenix2_retention_tiers import tier_retirements
from production_tiers import (
    APPROVED_SCHEMA, APPROVED_VERSION, PHASE_INPUT_NAMES, PREFIX, RETAINED_PRODUCER,
    digest, public_digest,
)
from pumbility_contract import (
    TIER_CONTRACT, TIER_MIX, combined_tier_blob_path, official_scoring_manifest_path,
)
from tier_computation_cache import index_path
from tier_pipeline_checkpoints import PREFIX as CHECKPOINTS
from tier_public import DETAIL_PREFIX


HEAD = combined_tier_blob_path()
MANIFEST = official_scoring_manifest_path()
OFFICIAL = MANIFEST.rsplit("/", 1)[0] + "/"
RELEASE = "analysis/private/tier-releases/"
STALE = "7" * 64


class TierRetentionTests(unittest.TestCase):
    def checkpoint(self, name, identity, predecessor=None):
        blob = digest({"stage": name, "identity": identity})
        path = CHECKPOINTS + blob + ".json.gz"
        self.keys.add(path)
        return {"stage": name, "identity": identity, "blobSha256": blob, "path": path,
                "payloadSha256": digest(blob), "predecessorSha256": predecessor,
                "validation": "transition-validated-v1"}

    def setUp(self):
        capture = {"path": "captures/Phoenix2-" + "1" * 64 + ".json", "sha256": "1" * 64}
        self.capture = OFFICIAL + capture["path"]
        self.files = {MANIFEST: {"captures": {"Phoenix2": capture}}}
        self.keys = {self.capture}
        inputs = {"officialManifest": digest(self.files[MANIFEST]), "producer": RETAINED_PRODUCER,
                  "modelCode": "2" * 64, "generationTimestamp": "2026-12-27T12:30:00Z"}
        gen = digest(inputs)
        self.general_id = {"generalCode": "code", "inputs": "current"}
        general = self.checkpoint("general", digest(self.general_id))
        final = self.checkpoint("centered-maximum", digest("stage"), general["payloadSha256"])
        state = {"version": 1, "identity": inputs, "generation": gen, "stages": [final],
                 "general": general, "archive": final, "createdAtUtc": inputs["generationTimestamp"],
                 "phaseInputs": {name: self.checkpoint("phase-inputs-" + name,
                     digest({"generation": gen, "kind": name})) for name in PHASE_INPUT_NAMES},
                 "preparedFitInputs": [], "fitsReady": True, "fitReferences": [],
                 "computationIdentity": {"recipe": 1}, "numericIdentity": {"numeric": 1},
                 "preparationDescriptor": {"producer": RETAINED_PRODUCER}}
        for source in ("official", "submitted"):
            for mode in ("Single", "Double"):
                identity = {"mix": "Phoenix2", "boards": digest([source, mode])}
                item = {"goal": "sssplus", "source": source, "mode": mode, "identity": identity}
                fit_hash = digest({"inputs": identity, "code": inputs["modelCode"]})
                path = PREFIX + "fits/product-only/" + fit_hash + ".json"
                cohort = self.checkpoint("cohort-inputs", digest({"generation": gen, **item}))
                state["preparedFitInputs"].append({**item, "inputs": cohort})
                state["fitReferences"].append({**item, "path": path})
                self.keys.add(path)
        self.producer = state
        self.publish(state, new_details=True)

    def publish(self, state, *, new_details):
        gen = state["generation"]
        archive = self.producer["archive"]
        if new_details:
            self.prefix = DETAIL_PREFIX + hashlib.sha256(gen.encode()).hexdigest() + "/"
            self.keys.update(f"{self.prefix}{i:02x}.json" for i in range(32))
            self.detail_date = state["createdAtUtc"]
        pub = {"method": APPROVED_VERSION, "inputs": state["identity"],
               "fullArtifactSha256": archive["payloadSha256"], "fullArtifactPath": archive["path"],
               "computedInputs": self.producer["identity"], "computedGeneration": self.producer["generation"],
               "computationIdentity": digest(state["computationIdentity"]),
               "reusedComputation": self.producer["generation"] != gen}
        public = {"schemaVersion": APPROVED_SCHEMA, "tierContract": TIER_CONTRACT,
                  "mix": TIER_MIX, "generatedAtUtc": state["createdAtUtc"],
                  "tierListView": {"kind": "list", "detailsAvailable": True, "detailsPrefix": self.prefix,
                                   "detailsGeneratedAtUtc": self.detail_date},
                  "summary": {"method": {"productionTierPublication": pub,
                                         "retainedGoalProducer": {"producer": RETAINED_PRODUCER}}}}
        pub["publicPayloadSha256"] = public_digest(public)
        root = PREFIX + "generations/" + gen + "/"
        state["ready"] = {"path": root + "public.json", "payloadSha256": digest(public),
                          "archivePath": archive["path"], "archiveSha256": archive["payloadSha256"]}
        self.files[root + "state.json"] = state
        self.files[root + "public.json"] = public
        self.files[HEAD] = deepcopy(public)
        self.keys.update(self.files)

    def borrow(self, state, *, numeric):
        stamp = "2026-12-28T12:30:00Z" if numeric else "2026-12-29T12:30:00Z"
        inputs = {**state["identity"], "generationTimestamp": stamp}
        next_state = {"version": 1, "generation": digest(inputs), "identity": inputs,
                      "createdAtUtc": stamp, "computationGeneration": state["generation"],
                      "computationCreatedAtUtc": state["createdAtUtc"],
                      "computationIdentity": state["computationIdentity"]}
        if numeric:
            next_state.update(completedNumericReuse=True, numericIdentity=state["numericIdentity"],
                              stages=state["stages"], archive=state["archive"])
        self.publish(next_state, new_details=numeric)
        return next_state

    def retirements(self):
        return tier_retirements(self.keys | self.files.keys(), self.files.get)

    def test_retains_active_and_shared_dependencies_only(self):
        active = self.producer
        for kind, key in (("pipeline", "computationIdentity"), ("preparation", "preparationDescriptor"),
                          ("numeric-pipeline", "numericIdentity")):
            identity = active[key]
            self.files[index_path(kind, identity)] = {
                "version": 1, "generation": active["generation"], "identity": identity,
                "computationIdentity": active["computationIdentity"], "reference": active["archive"]}
        self.files[index_path("general", self.general_id)] = {
            "version": 1, "identity": self.general_id, "reference": active["general"]}
        self.files[RELEASE + "latest.json"] = {"tierSha256": digest(self.files[HEAD]),
                                                "candidatePath": active["ready"]["path"]}
        self.keys.add(RELEASE + "baselines/" + digest(self.files[HEAD]) + ".json")
        self.keys.update({"analysis/private/computation-cache/score-profiles/v2/00.json",
                          "analysis/private/official/phoenix2.json", "analysis/private/other.json",
                          "analysis/recommendations/models/previous.json"})
        stale = {OFFICIAL + "captures/Phoenix2-" + STALE + ".json", OFFICIAL + "refreshes/" + STALE + ".json",
                 PREFIX + "generations/" + STALE + "/state.json", PREFIX + "generations/" + STALE + "/public.json",
                 CHECKPOINTS + STALE + ".json.gz", DETAIL_PREFIX + STALE + "/00.json",
                 PREFIX + "fit-components/bootstrap/" + STALE + ".json",
                 PREFIX + "fits/product-only/" + STALE + ".json", index_path("pipeline", {"old": True}),
                 RELEASE + "baselines/" + STALE + ".json"}
        self.keys.update(stale)
        before = deepcopy(self.files)
        self.assertEqual(self.retirements(), stale)
        self.assertEqual(self.files, before)
        self.keys -= stale
        self.assertEqual(self.retirements(), set())

    def test_direct_reuse_preserves_prior_producer_and_its_detail_generation(self):
        self.borrow(self.producer, numeric=False)
        self.files[RELEASE + "latest.json"] = {"tierSha256": self.producer["ready"]["payloadSha256"]}
        self.assertEqual(self.retirements(), {RELEASE + "latest.json"})

    def test_numeric_reuse_publishes_new_details_then_allows_further_reuse(self):
        old = {k for k in self.keys if k.startswith(DETAIL_PREFIX)}
        numeric = self.borrow(self.producer, numeric=True)
        self.assertEqual(self.retirements(), old)
        self.keys -= old
        self.borrow(numeric, numeric=False)
        self.assertEqual(self.retirements(), set())

    def test_missing_active_dependencies_abort_retirement(self):
        state = self.producer
        for path in (HEAD, MANIFEST, self.capture, state["ready"]["path"],
                     PREFIX + "generations/" + state["generation"] + "/state.json",
                     self.prefix + "1f.json", state["general"]["path"], state["archive"]["path"],
                     state["phaseInputs"]["official"]["path"], state["fitReferences"][0]["path"],
                     state["preparedFitInputs"][1]["inputs"]["path"]):
            with self.subTest(path=path), self.assertRaises(ValueError):
                tier_retirements(self.keys - {path}, self.files.get)

    def test_inconsistent_active_pointers_abort_retirement(self):
        for change in (
            lambda s: s["ready"].update(archiveSha256=STALE),
            lambda s: s["ready"].update(path=HEAD),
            lambda s: s["archive"].update(blobSha256=STALE),
            lambda s: s["stages"][0].update(predecessorSha256=STALE),
            lambda s: s["fitReferences"][0].update(path=s["fitReferences"][1]["path"]),
            lambda s: s["phaseInputs"].pop("model"),
            lambda s: s.update(computationGeneration=s["generation"]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                files = deepcopy(self.files)
                change(files[PREFIX + "generations/" + self.producer["generation"] + "/state.json"])
                tier_retirements(self.keys, files.get)
        self.files[MANIFEST]["captures"]["Phoenix2"]["sha256"] = STALE
        with self.assertRaises(ValueError):
            self.retirements()
