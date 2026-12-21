"""Apply the backward-compatible S04 schema and seed V1 once."""
from store import PostgreSQL

if __name__ == "__main__":
    PostgreSQL().migrate()
    print("S04 PostgreSQL schema ready")
