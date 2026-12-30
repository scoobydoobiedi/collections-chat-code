"""Turn The Met's Open Access CSV into one SQLite file the bot can query.

Usage: python build_db.py MetObjects.csv data/collection.db
       python build_db.py --download data/collection.db   (fetches the CSV first)

We keep the columns a collections team actually asks about, give them
plain names, turn empty strings into NULL, and add a few indexes.
"""
import csv
import os
import re
import sqlite3
import sys
import tempfile
import urllib.request

CSV_URL = "https://media.githubusercontent.com/media/metmuseum/openaccess/master/MetObjects.csv"

# (our column name, SQL type, CSV column it comes from)
COLUMNS = [
    ("object_id", "INTEGER PRIMARY KEY", "Object ID"),
    ("object_number", "TEXT", "Object Number"),
    ("title", "TEXT", "Title"),
    ("object_type", "TEXT", "Object Name"),
    ("classification", "TEXT", "Classification"),
    ("department", "TEXT", "Department"),
    ("culture", "TEXT", "Culture"),
    ("period", "TEXT", "Period"),
    ("dynasty", "TEXT", "Dynasty"),
    ("artist", "TEXT", "Artist Display Name"),
    ("artist_nationality", "TEXT", "Artist Nationality"),
    ("artist_gender", "TEXT", "Artist Gender"),
    ("date_text", "TEXT", "Object Date"),
    ("year_start", "INTEGER", "Object Begin Date"),
    ("year_end", "INTEGER", "Object End Date"),
    ("medium", "TEXT", "Medium"),
    ("dimensions", "TEXT", "Dimensions"),
    ("credit_line", "TEXT", "Credit Line"),
    ("accession_year", "INTEGER", "AccessionYear"),
    ("country", "TEXT", "Country"),
    ("region", "TEXT", "Region"),
    ("city", "TEXT", "City"),
    ("is_public_domain", "INTEGER", "Is Public Domain"),
    ("is_highlight", "INTEGER", "Is Highlight"),
    ("gallery_number", "TEXT", "Gallery Number"),
    ("tags", "TEXT", "Tags"),
    ("url", "TEXT", "Link Resource"),
]
INDEXED = ["department", "object_type", "culture", "artist", "year_start", "classification"]


def clean(value, sql_type):
    value = value.strip()
    if value.replace("|", "") == "":  # empty, or only separators like "||"
        return None
    if value in ("True", "False"):
        return 1 if value == "True" else 0
    if sql_type.startswith("INTEGER"):
        match = re.match(r"-?\d+", value)  # "1979" or "2005-02-15" -> first number
        return int(match.group()) if match else None
    return value


def build(csv_path, db_path):
    db = sqlite3.connect(db_path)
    db.execute("DROP TABLE IF EXISTS objects")
    db.execute("CREATE TABLE objects (" + ", ".join(f"{n} {t}" for n, t, _ in COLUMNS) + ")")
    placeholders = ", ".join("?" for _ in COLUMNS)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = (
            [clean(row[src], t) for _, t, src in COLUMNS]
            for row in csv.DictReader(f)
        )
        db.executemany(f"INSERT INTO objects VALUES ({placeholders})", rows)
    for col in INDEXED:
        db.execute(f"CREATE INDEX idx_{col} ON objects({col})")
    db.commit()
    count = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    db.execute("VACUUM")
    db.close()
    print(f"{count} objects written to {db_path}")


def download_and_build(db_path):
    """Fetch The Met's CSV (about 340 MB), build the database, then delete the CSV."""
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = os.path.join(tmp, "MetObjects.csv")
        print(f"Downloading {CSV_URL} ...")
        urllib.request.urlretrieve(CSV_URL, csv_path)
        build(csv_path, db_path + ".tmp")
    os.replace(db_path + ".tmp", db_path)  # only appears once it is complete


if __name__ == "__main__":
    if sys.argv[1] == "--download":
        download_and_build(sys.argv[2])
    else:
        build(sys.argv[1], sys.argv[2])
