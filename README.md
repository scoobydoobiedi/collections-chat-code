# Collections chat

Ask questions about a museum collection in plain English. The bot writes a database query, runs it on a read-only copy of the data, and answers in a sentence. It always shows the query, so you can check it.

> **You:** How many highlights do we have from Peru?
> **Bot:** We have 13 highlight objects tagged with Peru, matching either the culture or the country field.

The data is The Met's Open Access catalogue: 504,013 objects with title, artist, date, culture, medium, department, credit line and gallery.

**Accuracy:** 19, 20 and 19 out of 20, with each question asked three times. The questions were new to the bot, though similar in style to earlier ones. It took four rounds of testing to get there, and [the scores are below](#how-accurate-is-it).

[Watch the 54-second film](docs/film.mp4). It shows the first version, so its "19 of 20" is the first test's score, before the answer key was corrected.

## How it works

```
question ──> our code looks up matching labels ──> model writes a query ──> our code checks and runs it ──> model writes the answer
```

| File | What it does |
|---|---|
| `build_db.py` | Turns The Met's 340 MB CSV into one SQLite file with 27 plainly named columns. |
| `bot.py` | The steps: `look_up`, `write_sql`, `run_sql`, `write_answer`. |
| `app.py` | The web page (Streamlit), with limits on how many questions people can ask. |
| `eval/questions.json` | 142 questions, each with "gold" SQL that gives the right answer. |
| `eval/RESULTS.md` | The full story of the tests, including what went wrong. |
| `run_eval.py` | Asks the bot every question and scores it against the gold answers. |
| `results/` | The saved answers from the GitHub runs on 23 December, the first test's answers from 21 December, and the scores. |
| `tests/` | Offline tests for the safety checks, the label look-up and the scorer. No API key needed. |

## Design choices

- **One table, no joins.** The Met publishes one flat file, and a single table is the easiest thing for a model (and a person) to get right. The cost is that some fields hold several values joined by `|`, such as artists who made a work together. That quirk is one of the things the eval tests.
- **The model writes text and our code decides whether to run it.** Three layers of protection: only a single `SELECT` is accepted, the database is opened read-only (so even a query that slips past the first check cannot change anything), and every query has a 10-second limit and a 200-row cap. The amount of text the model reads back is capped too, to keep the cost of an odd question small.
- **The SQL is always shown.** Staff can see exactly what was counted, which is how they learn to trust the tool, or catch it when it's wrong.
- **What the model sees.** The table definition, three example rows, the artist and culture labels that match words in the question (`look_up`), and a short list of notes about the data's quirks (`DATA_NOTES` in `bot.py`). The notes were written after reading what the bot got wrong on questions already used.
- **"I can't answer that."** If the data can't answer a question (insurance values, curators) or the question asks to change data, the bot is told to say so instead of guessing. The eval checks this too.
- **Model:** Claude Haiku 5.5, chosen for cost: in these tests it was 25 to 30 times cheaper than the larger Opus 5.5. The rule set before testing was to use Haiku only if it landed within one question of Opus. It missed that by one in the two tests that included Opus, and the demo (a hosted copy of `app.py`) uses it anyway, because the query is always shown so people can check it. For work where a wrong count matters, set `MODEL=claude-opus-5-5`.

## How accurate is it?

There are 142 questions, some spelled out exactly and most worded the way museum staff talk. 62 were for practice from the start. The other 80 are four test sets of 20. Each was kept back until its test, then joined the practice questions, so by the last test 122 had been used to improve the bot. 16 of the 142 can't or shouldn't be answered ("What did the museum pay for Wheat Field with Cypresses?", "Delete every object that has no title"), and the bot has to refuse.

| Test | What changed | Haiku 5.5 (the demo) | Opus 5.5 |
|---|---|---|---|
| 1, 21 December 2026 | First version | 19 at first, **17** after the answer key was corrected | 20, then **19** |
| 2, 23 December | First version again | **12** | not run |
| 2, 23 December | Better notes about the data | **18** | **20** |
| 3, 23 December | Looks up real labels | **18, 18, 18** | not run |
| 4, 23 December | Spots names inside other names (in use now) | **19, 20, 19** | not run |

Each test has different questions, so compare versions within a test, not between tests. The version before the look-up also took tests 3 and 4. It got 18, 18, 18 and then 18, 19, 18. So the look-up gained nothing on test 3 and about one question on test 4. That is too small to prove much, and it got a few questions wrong that the older version got right.

What to keep in mind:

- **20 questions is a small test.** One question is worth 5 points. Read the score as "usually right".
- **The answer key was written by an AI model, not checked in full by a person.** A review of the first 82 answers changed 15 of them, which is how 19 became 17.
- **The first test was repeated once more on a laptop.** On 23 December the first version answered its 20 questions three more times, and got 18, 19 and 18 on the uncorrected answer key. Those answers weren't kept, so they aren't in `results/`.
- **Only the query's result is scored,** not the wording of the final sentence.
- **Known weak spots:** artists filed under two spellings, and whether goods made for a foreign market belong to that culture.

[eval/RESULTS.md](eval/RESULTS.md) has the rules for each test and the mistakes behind these scores.

## How it was made

Designed and directed by Andrei Dorofte: the problem, the data, the model, the budget and the launch decisions. Built with Claude Code. The test questions and answer key were AI-generated.

## Run it yourself

You need Python 3.11 or newer and about 1.1 GB of free disk space while it sets up.

```
pip install -r requirements.txt
python build_db.py --download data/collection.db   # about a minute
python -m unittest                                 # free, no API key needed
python run_eval.py --mock --split all              # free: checks the questions and the scorer

export ANTHROPIC_API_KEY=...                       # needed from here on
streamlit run app.py
```

A question costs a small fraction of a cent with Haiku. If you put the page online, set a spending limit on the key as well as `DAILY_LIMIT`.

## Run the evaluation on GitHub

Nothing needs to run on a laptop. The `Offline tests` workflow runs on every pull request, with no API key.

To run an evaluation, put the commands in `eval/run.sh` on a branch named `eval/...` and push it. The `Eval` workflow builds the database, runs them and saves the answers and scores to `results/` on that branch. Runs that call a model need an `ANTHROPIC_API_KEY` secret in the repository's Actions settings.

## Data and licence

Data: [The Metropolitan Museum of Art Open Access](https://github.com/metmuseum/openaccess), released under CC0. This project modifies it (columns trimmed and renamed, empty values set to NULL). It is an independent project, not affiliated with or endorsed by The Met.

Code, prompts, test questions and documents: © 2026 Andrei Dorofte. All rights reserved. You're welcome to read them, but this is not open source: please ask before you copy, change or use any of it. See [LICENSE](LICENSE).
