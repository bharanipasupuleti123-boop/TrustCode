"""Unit tests for the AST mapper and test-case mapper."""

import json

from backend.mapping.ast_mapper import (
    analyze_python_source,
    extract_code_locations,
    map_requirements_to_code,
    map_requirements_to_code_result,
    split_identifier,
)
from backend.mapping.test_mapper import (
    load_test_cases,
    map_tests_to_requirements,
    map_tests_to_requirements_result,
)
from backend.requirements.extractor import extract_requirements
from backend.requirements.models import (
    ASTAnalysisResult,
    Requirement,
    RequirementCodeMappingResult,
    TestRequirementMappingResult,
)

SAMPLE_SOURCE = '''
import math
from decimal import Decimal

CART_TAX_RATE = 0.08

class Order:
    def __init__(self, items):
        self.items = items

async def checkout(order):
    total = calculate_total(order)

def calculate_total(order):
    total = 0
    for item in order.items:
        total += item.price
    discount = apply_discount(total)
    return total

def apply_discount(total, rate=CART_TAX_RATE):
    return total * (1 - rate)
'''


class TestAstMapperLocations:
    def test_finds_functions_classes_imports(self):
        parsed, error, locations = extract_code_locations(SAMPLE_SOURCE)
        assert parsed is True
        assert error is None

        by_name = {loc.name: loc for loc in locations}
        assert "calculate_total" in by_name
        assert by_name["calculate_total"].node_type == "function"
        assert by_name["calculate_total"].line == 14
        assert by_name["checkout"].node_type == "async_function"
        assert by_name["Order"].node_type == "class"
        assert any(loc.node_type == "import" for loc in locations)
        assert any(loc.node_type == "variable" for loc in locations)

    def test_structured_analysis_retains_file_and_line_ranges(self):
        result = analyze_python_source(
            'def calculate_total(items):\n    """Calculate item totals."""\n    return sum(items)\n',
            file_path="src/pricing.py",
        )

        assert isinstance(result, ASTAnalysisResult)
        function = next(loc for loc in result.locations if loc.name == "calculate_total")
        assert function.file_path == "src/pricing.py"
        assert function.line == 1
        assert function.end_line == 3
        assert function.docstring == "Calculate item totals."
        assert "items" in function.identifiers

    def test_empty_source_parses(self):
        parsed, error, locations = extract_code_locations("")
        assert parsed is True
        assert locations == []

    def test_invalid_syntax(self):
        parsed, error, locations = extract_code_locations("def foo(:")
        assert parsed is False
        assert error is not None
        assert locations == []

    def test_nested_functions_and_methods_are_found(self):
        result = analyze_python_source(
            "class Cart:\n"
            "    def checkout(self):\n"
            "        def validate_input(value):\n"
            "            return bool(value)\n"
            "        return validate_input(self)\n"
        )
        names = {location.qualified_name for location in result.locations}

        assert "Cart" in names
        assert "Cart.checkout" in names
        assert "Cart.checkout.validate_input" in names
        assert next(loc for loc in result.locations if loc.name == "checkout").node_type == "method"


class TestAstMapperMapping:
    def test_requirement_maps_to_multiple_locations(self):
        reqs = extract_requirements(
            "Apply a final discount to the checkout total."
        )
        result = map_requirements_to_code(SAMPLE_SOURCE, reqs)
        assert result["parsed"] is True
        assert len(result["mappings"]) == 1
        mapping = result["mappings"][0]
        assert mapping["requirement_id"] == reqs[0].id
        assert mapping["has_evidence"] is True
        assert mapping["score"] >= 2
        assert mapping["locations"]
        assert reqs[0].id not in result["unmapped_requirement_ids"]
        assert result["mappings"][0]["mapping_type"] == "candidate"
        assert 0 <= result["mappings"][0]["confidence"] <= 1

    def test_typed_mapping_uses_docstrings_and_requirement_keywords(self):
        requirements = extract_requirements("Validate a password before storage.")
        source = (
            'def prepare_account(value):\n'
            '    """Validate the password and store its secure hash."""\n'
            '    return value\n'
        )

        result = map_requirements_to_code_result(source, requirements)

        assert isinstance(result, RequirementCodeMappingResult)
        assert result.mappings
        assert result.mappings[0].mapping_type == "candidate"
        assert "prepare_account" == result.mappings[0].locations[0].name
        assert "password" in result.mappings[0].matched_keywords
        assert requirements[0].requirement_id not in result.unmapped_requirement_ids

    def test_manually_created_requirement_uses_text_keyword_fallback(self):
        requirement = Requirement(
            requirement_id="REQ-900",
            original_text="Calculate total price.",
            atomic_text="Calculate total price.",
        )

        result = map_requirements_to_code_result(
            "def calculate_total_price(items):\n    return sum(items)\n",
            [requirement],
        )

        assert result.mappings[0].requirement_id == "REQ-900"

    def test_unmapped_requirement_reported(self):
        reqs = extract_requirements(
            "Send a confirmation email after purchase."
        )
        result = map_requirements_to_code(SAMPLE_SOURCE, reqs)
        assert result["mappings"] == []
        assert reqs[0].id in result["unmapped_requirement_ids"]

    def test_multiple_requirements_some_unmapped(self):
        reqs = extract_requirements(
            "Calculate the total price. Send an SMS notification."
        )
        result = map_requirements_to_code(SAMPLE_SOURCE, reqs)
        mapped_ids = {m["requirement_id"] for m in result["mappings"]}
        assert len(mapped_ids) == 1
        assert reqs[0].id in mapped_ids
        assert reqs[1].id in result["unmapped_requirement_ids"]

    def test_invalid_syntax_unmaps_everything(self):
        reqs = extract_requirements("Calculate the total price.")
        result = map_requirements_to_code("def broken(", reqs)
        assert result["parsed"] is False
        assert result["mappings"] == []
        assert result["unmapped_requirement_ids"] == [reqs[0].id]

    def test_empty_source_unmaps_everything(self):
        reqs = extract_requirements("Calculate the total price.")
        result = map_requirements_to_code("", reqs)
        assert result["parsed"] is True
        assert result["unmapped_requirement_ids"] == [reqs[0].id]

    def test_empty_requirements(self):
        result = map_requirements_to_code(SAMPLE_SOURCE, [])
        assert result["mappings"] == []
        assert result["unmapped_requirement_ids"] == []

    def test_requirements_can_be_supplied_as_a_generator(self):
        requirements = extract_requirements("Calculate the total price.")
        result = map_requirements_to_code(
            SAMPLE_SOURCE,
            (requirement for requirement in requirements),
        )

        assert result["mappings"][0]["requirement_id"] == requirements[0].id

    def test_identifier_splitter_handles_camel_case(self):
        assert split_identifier("finalCheckout") == {"final", "checkout"}


class TestTestMapperLoading:
    def test_load_bare_list(self):
        cases = load_test_cases(
            '[{"id":"T1","name":"total","requirement_ids":["REQ-001"]}]'
        )
        assert len(cases) == 1
        assert cases[0].id == "T1"
        assert cases[0].requirement_ids == ["REQ-001"]

    def test_load_wrapper_object(self):
        payload = json.dumps(
            {"test_cases": [{"id": "T1", "name": "discount"}]}
        )
        cases = load_test_cases(payload)
        assert len(cases) == 1
        assert cases[0].requirement_ids == []
        assert cases[0].requirement_ids_declared is False

    def test_load_person1_json_fields_and_preserve_payload(self):
        cases = load_test_cases(
            json.dumps(
                {
                    "test_cases": [
                        {
                            "test_id": "TEST-001",
                            "requirement_ids": ["REQ-001"],
                            "description": "Check user input validation",
                            "input": {"value": "x"},
                            "expected_output": {"valid": True},
                        }
                    ]
                }
            )
        )

        assert cases[0].id == "TEST-001"
        assert cases[0].name == "Check user input validation"
        assert cases[0].requirement_ids_declared is True
        assert cases[0].payload["input"] == {"value": "x"}
        assert cases[0].payload["expected_output"] == {"valid": True}

    def test_load_accepts_single_requirement_id(self):
        payload = '[{"id":"T1","name":"x","requirement_id":"REQ-003"}]'
        cases = load_test_cases(payload)
        assert cases[0].requirement_ids == ["REQ-003"]

    def test_empty_json_text(self):
        assert load_test_cases("") == []
        assert load_test_cases("   ") == []

    def test_invalid_json_raises(self):
        import pytest

        with pytest.raises(json.JSONDecodeError):
            load_test_cases("not json {")

    def test_malformed_test_case_shapes_raise_clear_errors(self):
        import pytest

        with pytest.raises(ValueError, match="must be an array"):
            load_test_cases('{"test_cases":"not-an-array"}')
        with pytest.raises(ValueError, match="Every JSON test case must be an object"):
            load_test_cases('[{"id":"T1"}, "not-an-object"]')


class TestTestMapperCoverage:
    def test_multiple_tests_per_requirement(self):
        requirements = extract_requirements(
            "Calculate the total price. Apply a discount. Validate the email."
        )
        payload = json.dumps(
            [
                {"id": "T1", "name": "total a", "requirement_ids": ["REQ-001"]},
                {"id": "T2", "name": "total b", "requirement_ids": ["REQ-001", "REQ-002"]},
            ]
        )
        cases = load_test_cases(payload)
        report = map_tests_to_requirements(cases, requirements)
        assert report["requirements_to_tests"]["REQ-001"] == ["T1", "T2"]
        assert report["requirements_to_tests"]["REQ-002"] == ["T2"]

    def test_uncovered_requirements_identified(self):
        requirements = extract_requirements(
            "Calculate total. Apply discount. Validate email."
        )
        payload = json.dumps(
            [
                {"id": "T1", "name": "total", "requirement_ids": ["REQ-001"]},
                {"id": "T2", "name": "discount", "requirement_ids": ["REQ-002"]},
            ]
        )
        report = map_tests_to_requirements(load_test_cases(payload), requirements)
        assert report["total_requirements"] == 3
        assert report["covered_requirement_ids"] == ["REQ-001", "REQ-002"]
        assert report["uncovered_requirement_ids"] == ["REQ-003"]
        assert report["coverage_ratio"] == 2 / 3
        assert report["coverage_percent"] == 66.67

    def test_full_coverage(self):
        requirements = extract_requirements("Calculate total.")
        payload = json.dumps(
            [{"id": "T1", "name": "total", "requirement_ids": ["REQ-001"]}]
        )
        report = map_tests_to_requirements(load_test_cases(payload), requirements)
        assert report["coverage_percent"] == 100.0
        assert report["uncovered_requirement_ids"] == []

    def test_no_requirements(self):
        report = map_tests_to_requirements([], [])
        assert report["total_requirements"] == 0
        assert report["coverage_percent"] == 0.0

    def test_free_form_matching_without_declared_mapping(self):
        requirements = extract_requirements(
            "The system shall calculate the total price."
        )
        payload = json.dumps([{"id": "T1", "name": "Calculate the total price"}])
        report = map_tests_to_requirements(load_test_cases(payload), requirements)
        assert report["covered_requirement_ids"] == ["REQ-001"]
        assert report["candidate_only_requirement_ids"] == ["REQ-001"]
        assert report["coverage"][0]["mapping_status"] == "candidate_only"

    def test_typed_report_distinguishes_explicit_from_inferred_candidates(self):
        requirements = extract_requirements("Validate the user input. Hash the password.")
        cases = load_test_cases(
            json.dumps(
                [
                    {
                        "test_id": "TEST-001",
                        "requirement_ids": ["REQ-001"],
                        "description": "Check input handling",
                    },
                    {
                        "test_id": "TEST-002",
                        "description": "Hash the password value",
                    },
                ]
            )
        )

        result = map_tests_to_requirements_result(cases, requirements)

        assert isinstance(result, TestRequirementMappingResult)
        assert result.mappings[0].mapping_type == "explicit"
        assert result.mappings[1].mapping_type == "inferred"
        assert result.explicitly_referenced_requirement_ids == ["REQ-001"]
        assert result.candidate_only_requirement_ids == ["REQ-002"]
        assert result.coverage[0].mapping_status == "explicit_reference"
        assert result.coverage[1].mapping_status == "candidate_only"

    def test_invalid_explicit_mapping_does_not_fall_back_to_free_form(self):
        requirements = extract_requirements(
            "Calculate the total price. Apply the final discount."
        )
        payload = json.dumps(
            [
                {
                    "id": "T1",
                    "name": "Apply the final discount",
                    "requirement_ids": ["REQ-999"],
                }
            ]
        )

        report = map_tests_to_requirements(load_test_cases(payload), requirements)

        assert report["tests_to_requirements"]["T1"] == []
        assert report["covered_requirement_ids"] == []
        assert report["uncovered_requirement_ids"] == ["REQ-001", "REQ-002"]

    def test_empty_explicit_mapping_does_not_fall_back_to_free_form(self):
        requirements = extract_requirements("Apply the final discount.")
        cases = load_test_cases(
            json.dumps(
                [
                    {
                        "id": "T1",
                        "name": "Apply the final discount",
                        "requirement_ids": [],
                    }
                ]
            )
        )

        report = map_tests_to_requirements(cases, requirements)

        assert report["tests_to_requirements"]["T1"] == []
        assert report["uncovered_requirement_ids"] == ["REQ-001"]
