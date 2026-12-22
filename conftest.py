import pathlib
import sys

# Put the repo root on sys.path so `from hooks import ...` resolves in tests.
root = pathlib.Path(__file__).parent
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / "tests"))
