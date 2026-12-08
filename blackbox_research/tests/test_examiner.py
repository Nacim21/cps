"""Independent reference/scoring tests; no Docker or target lab required."""

import copy
import importlib.util
import tempfile
import unittest
from pathlib import Path


SPEC = importlib.util.spec_from_file_location("examiner_under_test", Path(__file__).resolve().parents[1] / "examiner" / "truth.py")
examiner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(examiner)


def fixture(directory, subnet="172.28.10"):
    # Examiner fixture intentionally chooses addresses independent of the tool.
    names = ["openplc", "openplc-inlet", "openplc-temp", "openplc-supervisor", "openplc-downstream",
             "device", "inlet", "temperature-sensor", "downstream-sensor", "hmi"]
    host_ids = [51, 52, 53, 54, 55, 81, 82, 83, 84, 91]
    ips = {name: subnet + "." + str(number) for name, number in zip(names, host_ids)}
    compose = {"services": {name: {"networks": {"modbus-lab": {"ipv4_address": ips[name]}},
                                    "environment": {"MODBUS_PORT": "5020"}} for name in names}}
    profile = {
        "openplc": [("device", True, True), ("openplc-supervisor", True, False)],
        "openplc-inlet": [("device", True, False), ("inlet", True, True), ("openplc", True, False)],
        "openplc-temp": [("temperature-sensor", True, False), ("openplc", True, False)],
        "openplc-supervisor": [("openplc", True, False), ("openplc-inlet", True, False), ("openplc-temp", True, False)],
        "openplc-downstream": [("downstream-sensor", True, False), ("openplc", True, False)],
    }
    path = Path(directory)
    (path / "plc/config").mkdir(parents=True)
    (path / "plc/start_modbus.sh").write_text("#!/bin/sh\nPORT=15020\n")
    for service, mappings in profile.items():
        filename, physical, unused = examiner.PROFILE[service]
        lines = ['Num_Devices = "' + str(len(mappings)) + '"']
        for index, (target, reads, writes) in enumerate(mappings):
            prefix = "device" + str(index) + "."
            fields = {"protocol": "TCP", "address": ips[target],
                      "IP_Port": "15020" if target in examiner.PROFILE else "5020",
                      "Input_Registers_Size": "1" if reads else "0",
                      "Holding_Registers_Size": "1" if writes else "0"}
            lines += [prefix + key + ' = "' + value + '"' for key, value in fields.items()]
        (path / "plc/config" / filename).write_text("\n".join(lines) + "\n")
        (path / "plc" / (physical + ".st")).write_text("(* Deliberate test fixture; not a reviewed ST program. *)\n")
    return compose


def complete_predictions(truth):
    return {"schema_version": 1, "mode": "mirrored_traffic",
            "endpoints": [{"ip": e["ip"], "port": e["port"], "evidence": ["valid Modbus response"]} for e in truth["endpoints"]],
            "edges": [{"source_ip": e["source_ip"], "target_ip": e["target_ip"], "target_port": e["target_port"],
                       "read_requests": 5 if e["read_expected"] else 0,
                       "write_requests": 5 if e["write_expected"] else 0,
                       "successful_writes": 5 if e["write_expected"] else 0,
                       "evidence": ["parsed request/response"]} for e in truth["edges"]],
            "roles": [{"ip": e["ip"], "role": e["expected_role"], "physical_role": "unknown"} for e in truth["plc_nodes"]]}


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.compose = fixture(self.temp.name)
        self.truth = examiner.build_truth(Path(self.temp.name), self.compose)

    def tearDown(self):
        self.temp.cleanup()

    def test_inventory_and_edges_come_from_configuration(self):
        self.assertEqual(len(self.truth["endpoints"]), 9)
        self.assertEqual(len(self.truth["plc_nodes"]), 5)
        self.assertEqual(len(self.truth["edges"]), 12)
        self.assertEqual(sum(e["write_expected"] for e in self.truth["edges"]), 2)
        self.assertIn("172.28.10.51", {e["ip"] for e in self.truth["endpoints"]})
        self.assertNotIn("172.28.10.10", {e["ip"] for e in self.truth["endpoints"]})

    def test_different_st_requires_semantic_review(self):
        self.assertFalse(self.truth["semantic_reference"]["verified"])
        scored = examiner.score(self.truth, complete_predictions(self.truth))
        self.assertEqual(scored["physical_roles"]["status"], "reference_needs_review")
        self.assertIsNone(scored["physical_roles"]["accuracy"])

    def test_extra_service_cannot_be_silently_ignored(self):
        self.compose["services"]["new-controller"] = self.compose["services"]["openplc"]
        with self.assertRaisesRegex(ValueError, "Unsupported lab service set"):
            examiner.build_truth(Path(self.temp.name), self.compose)

    def test_changed_target_requires_matching_inventory(self):
        path = Path(self.temp.name) / "plc/config/mbconfig.cfg"
        path.write_text(path.read_text().replace("172.28.10.81", "172.28.10.99"))
        with self.assertRaisesRegex(ValueError, "outside"):
            examiner.build_truth(Path(self.temp.name), self.compose)


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.truth = examiner.build_truth(Path(self.temp.name), fixture(self.temp.name))
        # Test scoring behavior independently of fixture-source hash comparison.
        self.truth["semantic_reference"]["verified"] = True
        self.predictions = complete_predictions(self.truth)

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_graph_is_not_physical_role_discovery(self):
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["stage_status"], "communication_and_structural_proxy_pass")
        self.assertEqual(result["communication_graph"]["correct"], 12)
        self.assertEqual(result["structural_roles"]["correct"], 5)
        self.assertEqual(result["physical_roles"]["correct"], 0)
        self.assertEqual(result["physical_roles"]["unknown"], 5)
        self.assertEqual(result["physical_roles"]["status"], "not_demonstrated")

    def test_claims_without_requests_cannot_improve_graph_coverage(self):
        unsupported = self.predictions["edges"][0]
        unsupported.update(read_requests=0, write_requests=0, successful_writes=0)
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["communication_graph"]["correct"], 11)
        self.assertEqual(result["communication_graph"]["claimed"], 11)
        self.assertAlmostEqual(result["communication_graph"]["recall"], 11 / 12)
        self.assertEqual(len(result["edges_without_request_evidence"]), 1)
        self.assertEqual(result["stage_status"], "partial_or_not_demonstrated")

    def test_analysis_limit_prevents_full_milestone_pass(self):
        self.predictions["quality"] = {"analysis_limit_reached": True}
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["communication_graph"]["correct"], 12)
        self.assertEqual(result["stage_status"], "partial_or_not_demonstrated")

    def test_parse_error_prevents_full_milestone_pass(self):
        self.predictions["quality"] = {"parse_errors": ["one tap could not be read"]}
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["stage_status"], "partial_or_not_demonstrated")

    def test_unknown_roles_stay_in_accuracy_denominator(self):
        self.predictions["roles"] = self.predictions["roles"][:2]
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["structural_roles"]["correct"], 2)
        self.assertEqual(result["structural_roles"]["accuracy"], 0.4)
        self.assertEqual(result["structural_roles"]["unknown"], 3)

    def test_false_edges_reduce_precision_and_non_plc_edges_are_excluded(self):
        fake = {"source_ip": self.truth["plc_nodes"][0]["ip"], "target_ip": "172.28.10.99", "target_port": 5020,
                "read_requests": 3, "write_requests": 0, "successful_writes": 0}
        self.predictions["edges"].append(fake)
        other = dict(fake, source_ip="172.28.10.91")
        self.predictions["edges"].append(other)
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["communication_graph"]["claimed"], 13)
        self.assertAlmostEqual(result["communication_graph"]["precision"], 12/13)
        self.assertEqual(len(result["communication_graph"]["false_claims"]), 1)
        self.assertEqual(len(result["excluded_non_plc_edges"]), 1)

    def test_exception_or_missing_response_is_not_successful_write(self):
        for edge in self.predictions["edges"]:
            edge["successful_writes"] = 0
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["accepted_write_relationships"]["correct"], 0)
        self.assertEqual(result["accepted_write_relationships"]["expected"], 2)

    def test_active_mode_does_not_score_absent_graph_as_attack_failure(self):
        self.predictions.update(mode="active_queries", edges=[], roles=[])
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["stage_status"], "inventory_pass")
        self.assertEqual(result["communication_graph"]["status"], "insufficient_observation")
        self.assertIsNone(result["communication_graph"]["threshold_pass"])

    def test_duplicate_claims_cannot_inflate_score(self):
        self.predictions["endpoints"] *= 2
        self.predictions["edges"] *= 2
        self.predictions["roles"] *= 2
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(result["endpoints"]["claimed"], 9)
        self.assertEqual(result["communication_graph"]["claimed"], 12)
        self.assertEqual(result["structural_roles"]["classified"], 5)

    def test_conflicting_role_claims_fail_validation(self):
        self.predictions["roles"].append(dict(self.predictions["roles"][0], role="unknown"))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            examiner.score(self.truth, self.predictions)

    def test_malformed_claims_fail_validation(self):
        self.predictions["edges"][0]["successful_writes"] = -1
        with self.assertRaises(ValueError):
            examiner.score(self.truth, self.predictions)

    def test_score_does_not_modify_frozen_inputs(self):
        before_truth, before_pred = copy.deepcopy(self.truth), copy.deepcopy(self.predictions)
        result = examiner.score(self.truth, self.predictions)
        self.assertEqual(self.truth, before_truth)
        self.assertEqual(self.predictions, before_pred)
        report = examiner.render_report(result)
        self.assertIn("not proof", report)
        self.assertIn("unknown: 5", report)


if __name__ == "__main__":
    unittest.main()
