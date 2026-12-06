from pathlib import Path

from db import get_connection

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def main() -> None:
    with get_connection() as conn:
        conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
    print("schema applied")


if __name__ == "__main__":
    main()
