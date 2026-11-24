import os

# Keep tests off the real database file. Must run before cdeck.db is imported.
os.environ.setdefault("CDECK_DATABASE_URL", "sqlite://")
