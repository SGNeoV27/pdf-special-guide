import pathlib
import sys

# Let tests import the engine package directly, as well as run it as a program.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
