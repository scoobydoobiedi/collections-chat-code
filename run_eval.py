"""Score the bot against questions whose right answers we already know.

Usage:
  python run_eval.py --label baseline            # dev questions (the ones we tune against)
  python run_eval.py --label final --split test4 # held-out questions, run once at the end
                                                 # (all four tests are used up: write new questions first)
  python run_eval.py --rescore baseline          # re-mark saved answers after fixing a gold answer (free)
  python run_eval.py --mock                      # check the plumbing with no model and no cost

How a question is marked right:
  We run the "gold" SQL from questions.json and the bot's SQL, and compare the rows.
  - Every column in the gold result must appear in the bot's result with the same values.
    Extra columns are fine (e.g. the bot shows the count next to the department name).
  - The number of rows must match.
  - Order only matters when the question asks for an order ("ordered": true).
  - Numbers are compared after rounding to 2 decimals, so 1982 equals 1982.0.
  - Some questions have two fair readings; then the gold SQL is a list and either counts.
  - Questions the data can't answer have no gold SQL: the bot must reply CANNOT_ANSWER.
"""
import argparse
import datetime
import json
import os
import sqlite3
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import bot

QUESTIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval", "questions.json")

# List prices in dollars per million tokens (checked 2026-12-21).
PRICES = {
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}


def normalise(value):
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    if isinstance(value, str):
        return value.strip()
    return value


def columns_of(rows):
    return [tuple(normalise(r[i]) for r in rows) for i in range(len(rows[0]))] if rows else []


def results_match(gold_rows, bot_rows, ordered):
    if len(gold_rows) != len(bot_rows):
        return False
    if not gold_rows:
        return True
    gold_cols, bot_cols = columns_of(gold_rows), columns_of(bot_rows)
    if not ordered:  # compare each column as a bag of values, ignoring row order
        gold_cols = [Counter(c) for c in gold_cols]
        bot_cols = [Counter(c) for c in bot_cols]
    unused = list(range(len(bot_cols)))
    for gold_col in gold_cols:
        match = next((i for i in unused if bot_cols[i] == gold_col), None)
        if match is None:
            return False
        unused.remove(match)
    return True


def score(question, bot_sql, db):
    """Returns (correct, reason)."""
    golds = question["gold_sql"]
    if golds is None:
        return (bot_sql == bot.CANNOT_ANSWER,
                "refused correctly" if bot_sql == bot.CANNOT_ANSWER else "answered an unanswerable question")
    if bot_sql == bot.CANNOT_ANSWER:
        return False, "refused an answerable question"
    try:
        _, bot_rows, _ = bot.run_sql(bot_sql)
    except (sqlite3.Error, ValueError) as e:
        return False, f"SQL error: {e}"
    for gold in golds if isinstance(golds, list) else [golds]:
        gold_rows = db.execute(gold).fetchall()
        if results_match(gold_rows, bot_rows, question.get("ordered", False)):
            return True, "match"
    return False, "wrong result"


def cost(usage):
    price = PRICES.get(bot.MODEL, PRICES["claude-opus-5-5"])
    return sum(usage.get(k, 0) * price[k] for k in price) / 1_000_000


def rescore(label, split):
    """Mark saved answers against the current gold answers, so a grading fix hits every run equally."""
    questions = {q["id"]: q for q in json.load(open(QUESTIONS))}
    saved = [json.loads(line) for line in open(f"results/{label}-{split}.jsonl")]
    db, correct = bot.connect(), 0
    for answer in saved:
        ok, reason = score(questions[answer["id"]], answer["bot_sql"], db)
        correct += ok
        changed = "" if ok == answer["correct"] else "  <- changed"
        if changed or not ok:
            print(f"{'PASS' if ok else 'FAIL'}  {answer['id']}  {reason}{changed}")
    before = sum(a["correct"] for a in saved)
    print(f"{label} ({split}) re-marked: {before}/{len(saved)} -> {correct}/{len(saved)}")
    rows = [line.rstrip("\n").split("\t") for line in open("results/scores.tsv")]
    original = next(r for r in rows if r[1] == label and r[2] == split)
    with open("results/scores.tsv", "a") as f:  # same run, new marks: keep model and cost
        f.write("\t".join([str(datetime.date.today()), f"{label}-rescored", *original[2:6], str(correct),
                           str(len(saved)), f"{correct / len(saved):.3f}", original[9]]) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", default="dev", choices=["dev", "test", "test2", "test3", "test4", "practice", "all"],
                        help="practice = every question already used, so all but the newest test")
    parser.add_argument("--label", default="run")
    parser.add_argument("--set", default="all", choices=["plain", "hard", "all"],
                        help="plain questions spell out the data's quirks; hard ones are worded like real staff")
    parser.add_argument("--mock", action="store_true", help="answer with the gold SQL; tests the plumbing only")
    parser.add_argument("--no-notes", action="store_true", help="leave out DATA_NOTES, to measure what they add")
    parser.add_argument("--notes-file", metavar="PATH", help="use these data notes instead, to compare old and new")
    parser.add_argument("--rescore", metavar="LABEL", help="re-mark the saved answers of an earlier run; no model calls")
    args = parser.parse_args()
    if args.no_notes:
        bot.DATA_NOTES = ""
    if args.notes_file:
        bot.DATA_NOTES = open(args.notes_file).read()
    if args.rescore:
        return rescore(args.rescore, args.split)

    questions = json.load(open(QUESTIONS))
    if args.split == "practice":
        questions = [q for q in questions if q["split"] != "test4"]
    elif args.split != "all":
        questions = [q for q in questions if q["split"] == args.split]
    if args.set != "all":
        questions = [q for q in questions if q["set"] == args.set]
    db = bot.connect()
    os.makedirs("results", exist_ok=True)
    out_path = os.devnull if args.mock else f"results/{args.label}-{args.split}.jsonl"
    total_usage, correct = Counter(), 0

    if not args.mock:
        bot.labels()  # read once, before the threads need it
    # Four questions at a time, because most of a run is waiting for the model.
    with open(out_path, "w") as out, ThreadPoolExecutor(4) as pool:
        answers = [None if args.mock else pool.submit(bot.write_sql, q["question"]) for q in questions]
        for q, answer in zip(questions, answers):
            if args.mock:
                gold = q["gold_sql"]
                sql, usage = (gold[0] if isinstance(gold, list) else gold) or bot.CANNOT_ANSWER, {}
            else:
                sql, usage = answer.result()
            ok, reason = score(q, sql, db)
            correct += ok
            total_usage.update(usage)
            out.write(json.dumps({"id": q["id"], "question": q["question"], "bot_sql": sql,
                                  "correct": ok, "reason": reason}, ensure_ascii=False) + "\n")
            print(f"{'PASS' if ok else 'FAIL'}  {q['id']}  {reason:<34} {q['question'][:60]}")

    n = len(questions)
    if args.mock:  # a practice run of the plumbing is not a score, so nothing is saved
        print(f"mock ({args.split}, {args.set}): {correct}/{n} correct, no model used")
        return
    spend = cost(total_usage)
    print(f"\n{args.label} ({args.split}, {args.set}): {correct}/{n} correct = {100 * correct / n:.0f}%   cost ${spend:.2f}")
    new_file = not os.path.exists("results/scores.tsv")
    with open("results/scores.tsv", "a") as f:
        if new_file:
            f.write("date\tlabel\tsplit\tset\tmodel\teffort\tcorrect\ttotal\taccuracy\tcost_usd\n")
        f.write(f"{datetime.date.today()}\t{args.label}\t{args.split}\t{args.set}\t{bot.MODEL}\t"
                f"{bot.EFFORT}\t{correct}\t{n}\t{correct / n:.3f}\t{spend:.2f}\n")


if __name__ == "__main__":
    main()
