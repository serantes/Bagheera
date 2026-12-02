"""Shared SQLite schema for embedding cache versioning."""


def ensure_generation_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_generations (
            path TEXT PRIMARY KEY,
            generation INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_file_states (
            path TEXT PRIMARY KEY,
            stamp TEXT NOT NULL
        )
    """)
