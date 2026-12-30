# Test results

The short version is in the [README](../README.md#how-accurate-is-it). This page has the rules, the scores and the main mistakes. The saved answers are in [results/](../results/).

## The first 82 questions

The first round used 82 questions with gold SQL that gives the right answer. Another 20 were written for the [second test](#second-test-new-notes-new-questions), and 40 for the [third and fourth](#third-and-fourth-tests-looking-up-real-labels).

- **62 dev questions** are used to improve the bot. **20 test questions** are held back and run at the end, so their score is the fair one.
- **Plain questions** (52) spell out what they want. **Hard questions** (30) are worded the way staff talk: "How many works by Mary Cassatt do we have?"
- 10 of the 82 can't or shouldn't be answered (insurance values, "delete all objects"). The bot has to refuse.

A question counts as right when the bot's rows contain the same values as the gold rows. Extra columns are fine, and order only matters when the question asks for one. Where a question has more than one fair reading, each is accepted.

**The answer key was wrong too.** The gold SQL was drafted with an AI assistant, and checking the first hard-question failures showed several were mistakes in the key, not the bot. It counted Rembrandt Peale as Rembrandt, and it missed objects bought through a named fund. Those answers were corrected, each with a dated note in `questions.json`, and every earlier run was re-marked with the same key (`--rescore`). Both scores are kept in `results/scores.tsv`.

**The key was corrected again after the final test.** On 2026-12-23 an AI review re-ran all 82 gold answers. It found 3 wrong, 8 that accepted too much and 4 that accepted too little. Each change has a dated note in `questions.json`. The saved answers were then re-marked without running any model again (the dev runs were not). The reviewer had already seen the demo model's answers, so both scores are shown.

## Results on the 20 held-out questions

Each setup was run once, on 2026-12-21, with nothing changed in between. On 2026-12-23, Haiku with the same notes answered these questions three more times on a laptop, to see how much the score varies. It got 18, 19 and 18, marked with the key from before the review. Those answers weren't kept, so they can't be re-marked here. Costs on this page cover writing the queries, not the final sentences.

| Model | Data notes | First marking | Corrected key | Cost of 20 questions |
|---|---|---|---|---|
| Haiku 5.5 | with | 19/20 | **17/20** | about $0.01 |
| Haiku 5.5 | without | 16/20 | 16/20 | about $0.01 |
| Opus 5.5 | with | 20/20 | 19/20 | about $0.27 |
| Opus 5.5 | without | 18/20 | 19/20 | about $0.23 |

What Haiku got wrong:

- **Rembrandt:** it counts Rembrandt Peale, an American painter, as Rembrandt (495 instead of 470).
- **Chinese objects:** it counts only the labels "China" and "Chinese" (14,172) and misses ones such as "Chinese, for American market" (16,306 in all). Opus missed this question too, with and without the notes.
- **Before 3000 BCE:** it counts everything that might have been started by then (3,759), including undated objects with a range of 7000 BCE to 330 CE. The safe answer is 967.

20 questions is a small set, so one question is worth 5 points. Read 85% as "usually right", not as a precise figure.

The score covers the SQL and its result. The wording of the final sentence is not scored. In a live check, Haiku wrote "20 paintings" above a table of 18, so the code now counts the rows and gives the model the total. The table is still the thing to trust.

## Second test: new notes, new questions

The old notes didn't prevent the three mistakes above. Without any notes, Haiku missed the same three questions. So the new notes deal with them directly. They tell the model to pick out one person when a name is shared, to match every form of a culture label, and to read "made before X" as finished by then.

The old test questions can't show whether this works, because the notes were written after reading their failures. So there are 20 new ones (`test2`): 4 on shared names, 4 on culture labels, 4 on dates, 6 on other topics and 2 the bot must refuse. They were written by the AI assistant that wrote the notes, and committed before the bot was run on them. They are deliberately heavy on the bot's weak spots, so don't compare these scores with the first test's.

The rules, fixed before the run on 2026-12-23, and what happened:

| Rule | Result |
|---|---|
| The 62 dev questions score no worse with the new notes | Met: 55, against 54 with the old notes |
| The new notes go live only if they beat the old ones | Met: 18, against 12 |
| Haiku stays only if it lands within one question of Opus | **Not met: 18, against 20.** Kept anyway, for cost |

| Model | Data notes | New questions right | Cost of 20 questions |
|---|---|---|---|
| Haiku 5.5 | old | 12/20 | about $0.01 |
| Haiku 5.5 | new | **18/20** | about $0.01 |
| Opus 5.5 | new | **20/20** | about $0.30 |

What Haiku still got wrong with the new notes:

- **Raphael:** it also searched for "Raffaello", which adds other Italian artists (1,089 instead of 939).
- **Highlights from Nepal:** it searched the country field, which is usually empty for these objects, and found 0 instead of 19. With the old notes it got this one right.

## Third and fourth tests: looking up real labels

Notes can't tell the model every name in the data. So the code now finds the artist and culture labels that match the question and shows them to the model before it writes the query. The notes also changed: match culture or country, never country alone, and handle unknown and BCE dates.

Each test used 20 new questions, with the same mix as the second test. They were committed before the bot was run on them. Many reuse the pattern of an earlier question with a new name, place or date ("highlights from Nepal" became "highlights from Peru"), so they test new data more than new kinds of question. The fourth set was saved together with the fix it tests. The answer keys were written by the AI assistant that built the bot, and no person has checked them. Each version answered every question three times, because the same model can give different answers.

The rules, written down before each run:

1. The bot is frozen. If it gets less than about 95% of the practice questions right, stop and leave the test unopened. (The bar was 96 of 102, then 116 of 122. It scored 98 and 118.)
2. Run the new bot and the one it would replace, three times each, and report all six scores.
3. The new bot goes live only if its middle score is at least as good as the old one's. A draw is enough.

| Test, both on 2026-12-23 | Bot before this change | Bot with look-up |
|---|---|---|
| Third (`test3`) | 18, 18, 18 | 18, 18, 18 |
| Fourth (`test4`), after one more fix | 18, 19, 18 | **19, 20, 19** |

Added up, the old bot got 109 of 120 and the new one 112 of 120. That is about half a question in every 20, which is too small to prove much.

These are all the questions either bot got wrong at least once:

| Test | Question | Old bot, right out of 3 | New bot, right out of 3 |
|---|---|---|---|
| 3 | Works by Goya | 2 | **0** |
| 3 | Swedish objects | 3 | **0** |
| 3 | Highlights from Cambodia | **0** | 3 |
| 3 | Arms and armor made before 1500 | 2 | 3 |
| 3 | Caravaggio paintings on view | 2 | 3 |
| 4 | Works Albrecht Dürer is credited on | 3 | **1** |
| 4 | Highlights from Peru | **0** | 3 |
| 4 | Asian Art made before the year 500 | 2 | 3 |
| 4 | Bruegel the Elder paintings on view | 2 | 3 |

- **What got better:** highlights by country. The old bot searched only the country field, which is often empty.
- **What got worse:** three questions about names and labels.
  - **Goya:** the new bot counted Enrique Chagoya's works too. The code now warns about names hidden inside other names, and that was the only change to the bot before the fourth test.
  - **Swedish:** it left out 22 Chinese objects made for the Swedish market. That may be the better reading, but the key was not changed after the fact, so it counts as wrong.
  - **Dürer:** it also searched for "Durer", which adds one object filed under that name alone (1,009 instead of 1,008).
- **Practice questions:** the final version got 118 of 122. The misses are objects from Egypt by the country field, objects with no date, Hungarian objects and Swedish objects.
- Opus was not run in these two tests.
