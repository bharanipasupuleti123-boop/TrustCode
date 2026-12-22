"""Unit tests for the requirement extractor."""

import pytest
from pydantic import ValidationError

from backend.requirements.extractor import (
    extract_keywords,
    extract_requirements,
    is_ambiguous,
    split_sentences,
)
from backend.requirements.models import (
    AtomicRequirement,
    REQUIREMENT_ID_PREFIX,
    Requirement,
    RequirementExtractionResult,
    RequirementPriority,
)


class TestSplitSentences:
    def test_empty_input(self):
        assert split_sentences("") == []
        assert split_sentences(None) == []

    def test_only_whitespace(self):
        assert split_sentences("   \n  ") == []

    def test_splits_on_period_and_newline(self):
        text = "Compute total. Verify discount\nValidate stock levels;"
        result = split_sentences(text)
        assert result == [
            "Compute total.",
            "Verify discount",
            "Validate stock levels;",
        ]

    def test_preserves_terminal_punctuation(self):
        assert split_sentences("Login exists?") == ["Login exists?"]
        assert split_sentences("Deploy quickly!") == ["Deploy quickly!"]

    def test_does_not_split_decimal_values_or_dotted_filenames(self):
        assert split_sentences(
            "Use 3.14 as the threshold. Load config.json. Verify results."
        ) == [
            "Use 3.14 as the threshold.",
            "Load config.json.",
            "Verify results.",
        ]


class TestExtractRequirements:
    def test_empty_input(self):
        assert extract_requirements("").requirements == []
        assert extract_requirements("   ").requirements == []
        assert extract_requirements("").total_requirements == 0

    def test_compound_action_is_split_and_original_input_is_preserved(self):
        original = (
            "The application must validate user input and hash passwords "
            "before storing them."
        )
        result = extract_requirements(original)

        assert [requirement.atomic_text for requirement in result] == [
            "The application must validate user input.",
            "The application must hash passwords before storing them.",
        ]
        assert [requirement.requirement_id for requirement in result] == [
            "REQ-001",
            "REQ-002",
        ]
        assert all(requirement.original_text == original for requirement in result)
        assert result.total_requirements == 2

    def test_single_requirement(self):
        reqs = extract_requirements("The system shall compute the total.")
        assert len(reqs) == 1
        assert reqs[0].id == "REQ-001"
        assert reqs[0].text == "The system shall compute the total."

    def test_multiple_requirements_unique_sequential_ids(self):
        text = "Compute total. Apply discount. Validate email address."
        reqs = extract_requirements(text)
        assert [r.id for r in reqs] == ["REQ-001", "REQ-002", "REQ-003"]
        assert len({r.id for r in reqs}) == 3

    def test_preserves_original_wording(self):
        text = "The checkout must finalize the order"
        reqs = extract_requirements(text)
        assert reqs[0].text == "The checkout must finalize the order"

    def test_custom_prefix_and_start_index(self):
        reqs = extract_requirements("Count items. Total price.", prefix="RR", start_index=5)
        assert [r.id for r in reqs] == ["RR-005", "RR-006"]

    def test_marks_ambiguous_requirement(self):
        reqs = extract_requirements("Make it faster and so on.")
        assert reqs[0].ambiguous is True
        assert reqs[0].ambiguity_reason

    @pytest.mark.parametrize(
        "text",
        [
            "The system must be fast.",
            "The system must be secure.",
            "Use appropriate defaults.",
            "The interface should be user-friendly.",
        ],
    )
    def test_marks_requested_vague_terms(self, text):
        result = extract_requirements(text)
        assert result[0].is_ambiguous is True
        assert result[0].ambiguity_reason

    def test_does_not_flag_clear_requirement(self):
        reqs = extract_requirements("Validate the email address format.")
        assert reqs[0].ambiguous is False

    def test_no_invented_requirements(self):
        reqs = extract_requirements("Login. ")
        texts = [r.text for r in reqs]
        assert texts == ["Login."]

    def test_invalid_input_returns_result_error(self):
        result = extract_requirements(None)  # type: ignore[arg-type]

        assert result.requirements == []
        assert result.error == "requirements input must be a string."


class TestAmbiguity:
    def test_approx(self):
        assert is_ambiguous("handle approximately 100 users") is True

    def test_support_phrase(self):
        assert is_ambiguous("The system should support various formats") is True

    def test_not_ambiguous(self):
        assert is_ambiguous("Compute the total from the items table.") is False


class TestKeywordExtraction:
    def test_excludes_stopwords_and_short_words(self):
        words = extract_keywords("The system shall compute the total amount now")
        assert "system" in words
        assert "compute" in words
        assert "the" not in words
        assert "now" not in words

    def test_empty(self):
        assert extract_keywords("") == []


class TestModelSerialization:
    def test_make_id(self):
        assert AtomicRequirement.make_id(7) == "REQ-007"
        assert AtomicRequirement.make_id(15, prefix="RR") == "RR-015"
        assert REQUIREMENT_ID_PREFIX == "REQ"

    def test_to_dict_and_roundtrip(self):
        req = AtomicRequirement(
            id="REQ-002", text="Apply discount", index=2, ambiguous=True
        )
        data = req.to_dict()
        assert data == {
            "id": "REQ-002",
            "text": "Apply discount",
            "index": 2,
            "ambiguous": True,
        }
        restored = AtomicRequirement.from_dict(data)
        assert restored == req


class TestRequirementDataModels:
    def test_valid_requirement_creation(self):
        requirement = Requirement(
            requirement_id="REQ-001",
            original_text="The application must validate user input and hash passwords.",
            atomic_text="The application must validate user input.",
            priority=RequirementPriority.HIGH,
            keywords=["validate", "input"],
        )

        assert requirement.requirement_id == "REQ-001"
        assert requirement.atomic_text == "The application must validate user input."
        assert requirement.priority is RequirementPriority.HIGH

    def test_default_priority_is_medium(self):
        requirement = Requirement(
            requirement_id="REQ-001",
            original_text="Validate the submitted email address.",
            atomic_text="Validate the submitted email address.",
        )

        assert requirement.priority is RequirementPriority.MEDIUM
        assert requirement.is_ambiguous is False
        assert requirement.ambiguity_reason is None
        assert requirement.keywords == []

    def test_ambiguity_fields(self):
        requirement = Requirement(
            requirement_id="REQ-001",
            original_text="The app should respond quickly.",
            atomic_text="The app should respond quickly.",
            is_ambiguous=True,
            ambiguity_reason="The expected response time is not specified.",
        )

        assert requirement.is_ambiguous is True
        assert requirement.ambiguity_reason == "The expected response time is not specified."

    def test_extraction_result_preserves_input_and_calculates_counts(self):
        original_input = (
            "The application must validate user input and hash passwords "
            "before storing them."
        )
        result = RequirementExtractionResult(
            original_input=original_input,
            requirements=[
                Requirement(
                    requirement_id="REQ-001",
                    original_text=original_input,
                    atomic_text="The application must validate user input.",
                ),
                Requirement(
                    requirement_id="REQ-002",
                    original_text=original_input,
                    atomic_text="The application must hash passwords before storing them.",
                    is_ambiguous=True,
                    ambiguity_reason="The hashing method is unspecified.",
                ),
            ],
        )

        assert result.original_input == original_input
        assert [item.original_text for item in result.requirements] == [
            original_input,
            original_input,
        ]
        assert result.total_requirements == 2
        assert result.ambiguous_count == 1
        assert result.calculate_counts() == (2, 1)

    def test_supplied_summary_counts_are_recalculated(self):
        result = RequirementExtractionResult(
            original_input="Validate input.",
            requirements=[
                Requirement(
                    requirement_id="REQ-001",
                    original_text="Validate input.",
                    atomic_text="Validate input.",
                )
            ],
            total_requirements=99,
            ambiguous_count=99,
        )

        assert result.total_requirements == 1
        assert result.ambiguous_count == 0

    def test_invalid_requirement_data_is_rejected(self):
        with pytest.raises(ValidationError):
            Requirement(
                requirement_id="REQ-001",
                original_text="Validate the input.",
            )

        with pytest.raises(ValidationError):
            Requirement(
                requirement_id="REQ-001",
                original_text="Validate the input.",
                atomic_text="   ",
                priority="URGENT",
            )

        with pytest.raises(ValidationError):
            Requirement(
                requirement_id="REQ-002",
                original_text="Validate the input.",
                atomic_text="Validate the input.",
                is_ambiguous="yes",
            )

    def test_duplicate_requirement_ids_are_rejected(self):
        first = Requirement(
            requirement_id="REQ-001",
            original_text="Validate input.",
            atomic_text="Validate input.",
        )
        duplicate = Requirement(
            requirement_id="REQ-001",
            original_text="Hash passwords.",
            atomic_text="Hash passwords.",
        )

        with pytest.raises(ValidationError, match="must be unique"):
            RequirementExtractionResult(
                original_input="Validate input. Hash passwords.",
                requirements=[first, duplicate],
            )
