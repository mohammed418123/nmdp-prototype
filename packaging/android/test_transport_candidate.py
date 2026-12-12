import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from transport_candidate import same_code


class CandidateTests(unittest.TestCase):
    def test_compares_payload_ignoring_manifest_and_archive_order(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = (Path(directory) / name for name in ('a.zip', 'b.zip'))

            def archive(path, entries):
                with ZipFile(path, 'w') as out:
                    for name, content in entries:
                        out.writestr(name, content)

            archive(a, [('manifest.json', '1'), ('app/a.py', 'old'), ('app/b.py', 'same')])
            archive(b, [('app/b.py', 'same'), ('manifest.json', '2'), ('app/a.py', 'old')])
            self.assertTrue(same_code(a, b))
            archive(b, [('manifest.json', '2'), ('app/a.py', 'new'), ('app/b.py', 'same')])
            self.assertFalse(same_code(a, b))
            archive(b, [('manifest.json', '2'), ('app/a.py', 'old')])
            self.assertFalse(same_code(a, b))


if __name__ == '__main__':
    unittest.main()
