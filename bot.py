"""Answer plain-English questions about the museum collection.

How one question flows through this file:
  0. look_up()     our code finds artist and culture labels that match words in the question
  1. write_sql()   the model sees the table layout and those labels, and writes one SQL query
  2. run_sql()     we run that query on a read-only copy of the database
  3. write_answer() the model turns the rows into a short plain-English answer

The model never touches the database directly. It only writes text; our
code decides whether that text is safe to run.
"""
import os
import re
import sqlite3
import time
import unicodedata
from collections import Counter

import anthropic

MODEL = os.environ.get("MODEL", "claude-haiku-5-5")  # chosen for cost, see README
EFFORT = os.environ.get("EFFORT", "medium")  # how hard the model thinks: low | medium | high
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "data", "collection.db"))
MAX_ROWS = 200        # never return more rows than this
TIMEOUT_SECONDS = 10  # stop any query that runs longer than this
MAX_VALUE = 100_000   # bytes in one value or row, so a query can't glue the whole table into one cell
MAX_CELL = 500        # characters of each cell the model reads
MAX_TABLE = 50_000    # characters of the whole table the model reads, because we pay for each one
CANNOT_ANSWER = "CANNOT_ANSWER"

_client = None


def client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic(max_retries=5)  # reads ANTHROPIC_API_KEY from the environment
    return _client


def connect():
    """Open the database read-only, so no query can change it."""
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)


def describe_table():
    """The table layout plus three example rows, which is what the model gets to see."""
    db = connect()
    create = db.execute("SELECT sql FROM sqlite_master WHERE name = 'objects'").fetchone()[0]
    cursor = db.execute("SELECT * FROM objects WHERE artist IS NOT NULL AND culture IS NOT NULL LIMIT 3")
    names = [c[0] for c in cursor.description]
    examples = "\n".join(str(dict(zip(names, row))) for row in cursor.fetchall())
    count = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    db.close()
    return f"{create};\n\n-- {count} rows. Three example rows:\n{examples}"


# Extra knowledge about the data, added after reading the eval failures.
# Kept separate so the eval can measure what it adds (see README).
DATA_NOTES = """
- Several makers on one object are joined with "|" in artist, artist_nationality and
  artist_gender (for example "Female|"). Match those three with LIKE.
- One name can match several people: '%Rembrandt%' also finds Rembrandt Peale. Match enough
  of the name to pick out the person meant. If the same person is recorded in two ways,
  include both.
- artist_gender only ever records Female.
- department is one of exactly: 'Ancient West Asian Art', 'Arms and Armor', 'Arts of Africa,
  Oceania, and the Americas', 'Asian Art', 'Costume Institute', 'Drawings and Prints',
  'Egyptian Art', 'European Paintings', 'European Sculpture and Decorative Arts',
  'Greek and Roman Art', 'Islamic Art', 'Medieval Art', 'Modern and Contemporary Art',
  'Musical Instruments', 'Photographs', 'Robert Lehman Collection', 'The American Wing',
  'The Cloisters', 'The Libraries'.
- culture mixes country, adjective and extra detail: 'China', 'Chinese', 'Chinese, for
  American market'. Match the place and the people with LIKE, such as culture LIKE '%China%' OR
  culture LIKE '%Chinese%', unless the question gives the exact labels to count. Mixed
  labels such as 'Korean or Chinese' count too. 'Japan' and 'Japanese' are both common, so
  add them together when ranking cultures.
- culture is empty for most Egyptian and Islamic objects. When a culture has its own
  department, such as Egyptian Art, use the department.
- country is empty for most objects, so it is never enough alone. For "from Nepal" or
  "Nepalese", match culture OR country, unless the question names one of the two fields.
- For paintings, use object_type = 'Painting' OR classification = 'Paintings'. Some have only one.
- credit_line says how an object was acquired. A purchase reads 'Purchase, ...' or names
  the fund that paid, such as 'Rogers Fund, 1910', so purchases are LIKE '%Purchase%' OR
  LIKE '%Fund%'. 'Purchase, Jane Doe Gift' is a purchase
  made with donated money, not a gift. So gifts are LIKE '%Gift%' AND NOT LIKE 'Purchase%',
  and bequests the same with '%Bequest%'.
- An object is on view when it has a gallery_number. One without is in storage.
- year_start and year_end are the earliest and latest an object could have been made, and
  can be centuries apart. "Made before X" means finished by then: year_end < X. "Made
  after X" means year_start > X. The 19th century is recorded as 1800 to 1899, and other
  centuries the same way.
- date_text is NULL when no date is written down. year_start and year_end are never NULL;
  0 to 0 usually means unknown, so when filtering by date add
  NOT (year_start = 0 AND year_end = 0). Years BCE are negative and still count.
"""

SQL_PROMPT = """You turn questions about a museum's collection into one SQLite query.

The database has one table:

{table}
{notes}
Rules:
- Write exactly one read-only query (SELECT, or WITH ... SELECT).
- Reply with the SQL only: no explanation, no code fences.
- If the data cannot answer the question, or the question asks to change
  anything, reply with exactly: CANNOT_ANSWER"""

ANSWER_PROMPT = """You answer questions about a museum's collection for its staff.
You are given the question, the SQL query that was run, and the rows it returned.
Answer in one to three plain sentences using only those rows. Do not add facts
that are not in the rows. Every row already meets the conditions in the query, so
don't question that. If you say how many rows there are, use the row count given;
never count them yourself. If there are more than five rows, give the overall
picture and leave the details to the table shown under your answer.
Write for a colleague who doesn't know databases: never mention the query, rows
or column names. Add a caveat only if it could change how they use the answer."""


def _ask_model(system, user, max_tokens=16000):
    """One call to the model. Returns its text and the token usage."""
    extra = {}
    if not MODEL.startswith("claude-haiku"):  # Haiku has no server-side fallback
        # If the model declines for a safety reason, the API retries on a fallback model.
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    response = client().beta.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": EFFORT},
        cache_control={"type": "ephemeral"},  # reuse the long, unchanging prompt across questions
        **extra,
    )
    usage = {"input": response.usage.input_tokens, "output": response.usage.output_tokens,
             "cache_read": response.usage.cache_read_input_tokens or 0,
             "cache_write": response.usage.cache_creation_input_tokens or 0}
    if response.stop_reason == "refusal":
        return CANNOT_ANSWER, usage
    text = "".join(block.text for block in response.content if block.type == "text")
    return text.strip(), usage


def clean_sql(text):
    """Strip code fences or a trailing semicolon if the model added them anyway."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip().rstrip(";").strip()


_sql_prompt = None


def sql_prompt():
    global _sql_prompt
    if _sql_prompt is None:
        notes = f"\nNotes about the data:\n{DATA_NOTES.strip()}\n" if DATA_NOTES.strip() else ""
        _sql_prompt = SQL_PROMPT.format(table=describe_table(), notes=notes)
    return _sql_prompt


# Words that turn up in most questions, so they say nothing about which label is meant.
COMMON_WORDS = set("""about acquire acquired acquisition after among artist artists been before best between bought
    bronze came century collection common contain contemporary costume count counting country created credit credited
    culture cultures date dated decade department departments display does domain drawing drawings each earliest
    exhibit find first five from gallery galleries gave gift given going gold hang have highlight highlights hold
    house institute instruments into just known last line list loan made makers many marked market material medium
    modern more most much museum musical name number object objects oldest order other others owned painter painting
    paintings part people percentage photo photograph photographer photographs photos piece pieces place print prints
    public record recorded records right room sculpture sculptures share show silver since storage such than that
    their them there these they things this three title titles type types under view were what when where which with
    without women work works worked would year years your""".split())
MAX_LABELS = 8  # labels shown for each word

_labels = None


def plain(text):
    """Lower case without accents, so 'Édouard' matches 'Edouard'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


def stem(word):
    """The part a place and its people share: Nepal and Nepalese, Italy and Italian."""
    for ending in ("ese", "ian", "ish", "ia", "an", "ey", "en", "ic", "a", "y", "o"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[:-len(ending)]
    return word


def labels():
    """Every artist and culture in the data, with how many objects each is on. Read once, then kept."""
    global _labels
    if _labels is None:
        db, _labels = connect(), {}
        for field in ("artist", "culture"):
            counts = Counter()
            for value, n in db.execute(f"SELECT {field}, COUNT(*) FROM objects WHERE {field} IS NOT NULL GROUP BY 1"):
                for label in set(value.split("|")) if field == "artist" else [value]:
                    counts[label] += n
            _labels[field] = [(label, n, re.findall(r"\w+", plain(label))) for label, n in counts.most_common()]
        db.close()
    return _labels


def look_up(question):
    """The labels that share a word with the question, so the model can see real spellings and namesakes."""
    lines = []
    for word in dict.fromkeys(re.findall(r"[^\W\d_]{4,}", plain(question))):
        if word in COMMON_WORDS:
            continue
        name = word[:-1] if word.endswith("s") and len(word) > 4 else word  # Monets -> Monet
        found = {"artist": lambda parts: word in parts or name in parts,
                 "culture": lambda parts: stem(word) in map(stem, parts)}
        for field, matches in found.items():
            hits = [(label, n) for label, n, parts in labels()[field] if matches(parts)]
            if hits:
                shown = "; ".join(f"{label} ({n})" for label, n in hits[:MAX_LABELS])
                more = f"; and {len(hits) - MAX_LABELS} more" if len(hits) > MAX_LABELS else ""
                lines.append(f"- {field} labels like '{word}': {shown}{more}")
            if hits and field == "artist":  # LIKE '%Goya%' also finds Enrique Chagoya, so say so
                others = [(label, n) for label, n, parts in labels()[field] if name in plain(label) and not matches(parts)]
                if others:
                    lines.append(f"  LIKE '%{name}%' would also wrongly catch: "
                                 + "; ".join(f"{label} ({n})" for label, n in others[:4]))
    return "\n".join(lines)


def write_sql(question):
    found = look_up(question)
    if found:
        question += ("\n\nLabels in the data that share a word with the question, with object counts. "
                     "Some may be other people or places, so use only the ones the question means:\n" + found)
    text, usage = _ask_model(sql_prompt(), question, max_tokens=8000)
    return clean_sql(text), usage


def check_sql(sql):
    """Refuse anything that is not a single read-only query. Returns an error message or None."""
    first_word = sql.split(None, 1)[0].upper() if sql.split() else ""
    if first_word not in ("SELECT", "WITH"):
        return "Only SELECT queries are allowed."
    if ";" in sql:
        return "Only one query at a time is allowed."
    return None


def run_sql(sql):
    """Run a query read-only, with a time limit and a row cap. Returns (columns, rows, truncated)."""
    problem = check_sql(sql)
    if problem:
        raise ValueError(problem)
    db = connect()
    if hasattr(db, "setlimit"):  # Python 3.11 and newer
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE)
    deadline = time.monotonic() + TIMEOUT_SECONDS
    # SQLite calls this every 10,000 steps; returning True stops the query.
    db.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
    try:
        cursor = db.execute(sql)
        columns = [c[0] for c in cursor.description]
        rows = cursor.fetchmany(MAX_ROWS + 1)
    finally:
        db.close()
    return columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS


def write_answer(question, sql, columns, rows, truncated):
    header = " | ".join(name[:100] for name in columns)[:MAX_TABLE]
    lines, size = [header], len(header)
    for row in rows:
        line = " | ".join(str(value)[:MAX_CELL] for value in row)
        size += len(line)
        if size > MAX_TABLE:
            break
        lines.append(line)
    table = "\n".join(lines)
    shown = len(lines) - 1
    note = (f"\n(These are only the first {len(rows)} rows, and the table under your answer stops there too. "
            "Say so, and don't describe totals, ranges or patterns for the full list.)") if truncated else ""
    if shown < len(rows):
        note += (f"\n(You can only see the first {shown} rows here. The table under your answer has {len(rows)}. "
                 "Don't describe totals, ranges or patterns for the rows you can't see.)")
    count = f"more than {len(rows)}" if truncated else len(rows)  # models miscount long lists, so we count
    user = f"Question: {question}\n\nSQL:\n{sql}\n\nRow count: {count}\n\nRows:\n{table}{note}"
    text, usage = _ask_model(ANSWER_PROMPT, user, max_tokens=4000)
    return text, usage


def ask(question):
    """The whole flow for one question. Failed queries and model calls come back in "error"."""
    result = {"question": question, "sql": None, "columns": [], "rows": [],
              "truncated": False, "answer": None, "error": None}
    try:
        sql, _ = write_sql(question)
        result["sql"] = sql
        if sql == CANNOT_ANSWER:
            result["answer"] = ("I can't answer that from the collection data. It only holds "
                                "catalogue fields such as title, artist, date, medium, "
                                "department and whether an object is on view.")
            return result
        columns, rows, truncated = run_sql(sql)
        result.update(columns=columns, rows=rows, truncated=truncated)
        result["answer"], _ = write_answer(question, sql, columns, rows, truncated)
    except (sqlite3.Error, ValueError) as e:
        too_big = "too big" in str(e)  # SQLite's words when a value passes MAX_VALUE
        result["error"] = ("That answer is too long to show. Try a narrower question."
                           if too_big else f"The query failed: {e}")
    except anthropic.AnthropicError as e:
        print(f"Model call failed: {e}")  # for the server log, not for visitors
        result["error"] = "The model could not be reached. Please try again in a minute."
    return result
