"""Loaded by pytest before any test file: point the app at a throwaway data folder.

pos.paths picks the data folder when pos is first imported, so this must happen before any
test imports pos. Without it, tests could read and write the real store database."""
import os
import tempfile

os.environ["RETAIL_POS_DATA_DIR"] = tempfile.mkdtemp(prefix="retailpos_tests_")
