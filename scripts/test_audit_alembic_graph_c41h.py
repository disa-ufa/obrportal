import tempfile
import unittest
from pathlib import Path
from audit_alembic_graph_c41h import audit


class GraphTests(unittest.TestCase):
    def graph(self, sources):
        with tempfile.TemporaryDirectory() as folder:
            for index, source in enumerate(sources):
                Path(folder, str(index)+'.py').write_text(source, encoding='utf-8')
            return audit(folder)

    def test_annotations_and_dependency(self):
        result = self.graph([
            "revision: str='a'\ndown_revision=None",
            "revision='b'\ndown_revision='a'\ndepends_on='a'"])
        self.assertEqual(result['heads'], ['b'])
        self.assertEqual(result['topological_order'], ['a', 'b'])

    def test_missing(self):
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.graph(["revision='a'\ndown_revision='absent'"])

    def test_cycle(self):
        with self.assertRaisesRegex(ValueError, 'cycle'):
            self.graph(["revision='a'\ndown_revision='a'"])

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.graph(["revision='a'\ndown_revision=None"]*2)

    def test_merge(self):
        result = self.graph(["revision='a'\ndown_revision=None",
            "revision='b'\ndown_revision=None",
            "revision='c'\ndown_revision=('a','b')"])
        self.assertEqual(result['roots'], ['a', 'b'])
        self.assertEqual(result['heads'], ['c'])


if __name__ == '__main__':
    unittest.main()
