import os, tempfile
os.environ["TWIGGY_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
