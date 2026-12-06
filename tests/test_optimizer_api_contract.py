"""Static safety checks, run without changing live database."""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'backend/app/api/automatic_maneuver_proposals.py'

class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = SRC.read_text(encoding='utf-8')
        cls.tree = ast.parse(cls.code)

    def test_read_only_route(self):
        node = next(n for n in self.tree.body if isinstance(n, ast.AsyncFunctionDef)
                    and n.name == 'automatic_maneuver_proposals')
        decorator = ast.unparse(node.decorator_list[0])
        self.assertIn('router.get', decorator)
        self.assertIn('automatic-maneuver-proposals', decorator)

    def test_no_intent_writes(self):
        for word in ('.add(', '.delete(', '.execute(', 'submit_intent(', 'revise_intent('):
            self.assertNotIn(word, self.code)

    def test_auth_and_version_guard(self):
        self.assertIn('coordination._authenticated_operator', self.code)
        self.assertIn('coordination._accessible_event', self.code)
        self.assertIn('latest.version != version', self.code)

    def test_secondary_and_alternate_checks(self):
        self.assertIn('build_secondary_screening(', self.code)
        self.assertIn('evaluate_piecewise_encounter(', self.code)
        self.assertIn('independent_source": False', self.code)

if __name__ == '__main__':
    unittest.main()
