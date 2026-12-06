import unittest
from app.services.cdm_ingestion import parse_cdm_kvn, CDMValidationError
from test_cdm_ingestion_checkpoint5a import make_message


class TestOptionalPc(unittest.TestCase):

    def sample(self, value="", method=None):
        lines = make_message().splitlines()

        for i, line in enumerate(lines):
            if line.startswith("COLLISION_PROBABILITY ="):
                lines[i] = f"COLLISION_PROBABILITY = {value}"
                break
        else:
            self.fail("Test fixture missing collision probability")

        if method is not None:
            index = next(
                i for i, line in enumerate(lines)
                if line.startswith("OBJECT = OBJECT1")
            )
            lines.insert(index, f"COLLISION_PROBABILITY_METHOD = {method}")

        return "\n".join(lines) + "\n"

    def test_blank_probability(self):
        result = parse_cdm_kvn(self.sample())
        self.assertIsNone(result["provider_reported_collision_probability"])

    def test_both_optional_fields_blank(self):
        result = parse_cdm_kvn(self.sample(method=""))
        self.assertIsNone(result["provider_reported_collision_probability"])

    def test_method_without_probability_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(self.sample(method="TEST_METHOD"))

    def test_invalid_probability_rejected(self):
        with self.assertRaises(CDMValidationError):
            parse_cdm_kvn(self.sample(value="invalid"))

    def test_valid_probability_preserved(self):
        result = parse_cdm_kvn(self.sample(value="1.0E-06"))
        self.assertAlmostEqual(
            result["provider_reported_collision_probability"], 1e-6
        )


if __name__ == "__main__":
    unittest.main()
