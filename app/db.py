import os

import psycopg


def get_connection() -> psycopg.Connection:
    """DATABASE_URL ortam değişkeninden bağlantı açar."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL ortam değişkeni tanımlı değil")
    return psycopg.connect(url, connect_timeout=3)
