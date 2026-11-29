"""Unit tests for the requirement extractor."""

from backend.requirements.extractor import (
    extract_keywords,
    extract_requirements,
    is_ambiguous,
    split_sentences,
)
from backend.requirements.models import AtomicRequirement, REQUIREMENT_ID_PREFIX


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
        assert extract_requirements("") == []
        assert extract_requirements("   ") == []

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

    def test_does_not_flag_clear_requirement(self):
        reqs = extract_requirements("Validate the email address format.")
        assert reqs[0].ambiguous is False

    def test_no_invented_requirements(self):
        reqs = extract_requirements("Login. ")
        texts = [r.text for r in reqs]
        assert texts == ["Login."]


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