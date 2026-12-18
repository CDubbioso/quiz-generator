---
name: quiz-generator
description: >-
  Generate high-quality, hard-to-game quiz questions from any provided content
  (lecture notes, textbook chapters, articles, code, documentation, pasted text).
  The backbone is 4-option single-best-answer with a balanced correct-answer
  position distribution and no length-based giveaways, plus opt-in support for
  many other formats (true/false, multiple-select, assertion-reason, two-tier,
  matching, ordering, cloze, negative-stem, and more) — each with its own
  mechanical fairness check. Use this skill whenever the user asks to make a quiz,
  write multiple-choice questions or MCQs, create practice/exam/test questions, or
  be quizzed on material. Especially use it to avoid the common failure modes
  where the correct answer is always option B or always the longest option.
---

# Quiz generator

## Why this skill exists

Models writing quiz questions fall into traps that make quizzes trivially
gameable even when the questions sound fine:

1. **Position bias** — the correct answer lands on the same letter (usually B)
   far more often than chance.
2. **Length bias** — the correct answer is the longest, most-qualified option, so
   someone who knows nothing can still pick it.
3. **Format monotony / strategy bias** — "always pick True", "mark everything
   True", a constant number of correct boxes in select-all, or one
   assertion-reason verdict used over and over.

Telling a model "randomize the position" or "match the lengths" does not reliably
work — models are poor at randomizing and at judging their own option lengths. So
this skill **mechanically** enforces fairness with a script. Your job is to write
good *content*; the script guarantees the *structure* is fair, per format.

## Spine-plus-extensions: how formats work

Single-best-answer is the **default backbone of every quiz**, and the
position-balancing + length-audit apply to it unchanged. Other formats are
**opt-in tools, not the new default**.

Each question may carry an optional `format` field. **If it is absent, the
question is treated as single_best_answer**, so existing inputs keep working
(fully backward compatible).

**Default behaviour.** By default, generate single-best-answer items with a
*deliberate spread of Bloom levels*: some recall, more application and analysis,
some evaluation. A quiz that is all recall hides gaps; one that is all application
hides shaky foundations.

**When to reach for a non-default format** — only when the user asks for it OR the
material clearly calls for it:

- algorithm / derivation steps → ordering / sequencing
- sibling concepts that are easy to confuse → comparative items, or matching
- code → code-tracing or debugging / error-spotting (write as single_best_answer
  or negative_stem)
- proofs / derivations → error-spotting
- risk of "right answer, wrong reasoning" → two_tier or assertion_reason

Do **not** scatter exotic formats for their own sake. They are tools, not
decoration. When you need a format beyond the single-best-answer default, **read
`references/question-types.md`** — it holds the full taxonomy (formats, cognitive
depths, content angles, distractor design, phrasing mechanics) with, for each
format, its JSON shape and the fairness check the script applies.

## Workflow

Always follow these steps. Do not skip the script — it is the part that fixes the bias.

1. **Read the source material** and identify the testable ideas.
2. **Choose formats.** Default to single-best-answer; add other formats only with
   cause (see above). Consult `references/question-types.md` when you do.
3. **Write the questions into an intermediate JSON file** (schema below). Store
   the correct answer(s) separately from distractors. Do **not** pre-assign
   A/B/C/D, pre-shuffle options, or pre-order steps — the script does that.
4. **Run the script.** The default output is a single self-contained, self-grading
   interactive HTML file:
   ```bash
   python scripts/build_quiz.py --input questions.json --output quiz.html
   ```
   Add `--format md` (or an `.md` `--output`) for a Markdown quiz + answer key instead.
5. **Read the bias report** the script prints **to the terminal**. Act on any WARNING
   (lengthen distractors, rebalance True/False, vary the select-all count or the
   assertion-reason verdict, etc.), then re-run until clean. The report is a
   build-time check and is **never written into the deliverable file**.
6. **Present the finished quiz** — the `.html` (or `.md`). Nothing to strip: the file
   already contains only the quiz (and, for HTML, its embedded self-grading key).

## Intermediate JSON format

Top level: `{ "title": "...", "questions": [ ... ] }`. Each question's `format`
selects its shape. `explanation` is optional everywhere but becomes the answer key.

**single_best_answer** (default — omit `format` entirely, or set it):
```json
{
  "question": "A complete, self-contained stem.",
  "correct": "The single correct answer.",
  "distractors": ["plausible misconception", "near-miss", "true but irrelevant"],
  "explanation": "Why correct is right and the distractors fail."
}
```
At least 2 distractors (3 → the classic 4 options). Fairness: balanced position + length audit.

**negative_stem** / **which_is_incorrect** (NOT / EXCEPT / LEAST): identical shape,
just set `"format": "negative_stem"`. The `correct` field holds the one option the
stem is asking for (e.g. the false one). Fairness: same as single_best_answer.

**cloze_with_options** (fill the blank): identical shape with the blank in the
`question`. Fairness: same as single_best_answer.

**true_false**:
```json
{ "format": "true_false", "statement": "...", "answer": false, "explanation": "..." }
```
Fairness: audits the True/False balance of correct verdicts across the quiz.

**multiple_true_false** (each statement judged independently):
```json
{ "format": "multiple_true_false", "question": "Judge each statement:",
  "statements": [ {"text": "...", "answer": true}, {"text": "...", "answer": false} ] }
```
Fairness: shuffles statement order; audits overall proportion of True statements.

**multiple_select** (k-of-n, choose all that apply):
```json
{ "format": "multiple_select", "question": "...",
  "correct": ["right A", "right B"], "distractors": ["wrong A"], "explanation": "..." }
```
Needs ≥1 correct and ≥1 distractor. **Vary the number of correct across questions.**
Fairness: shuffles options; audits that the correct-count varies; per-option length audit.

**assertion_reason** (canonical 5-way):
```json
{ "format": "assertion_reason", "assertion": "...", "reason": "...",
  "verdict": "both_true_reason_explains", "explanation": "..." }
```
`verdict` ∈ `both_true_reason_explains`, `both_true_reason_not_explains`,
`assertion_true_reason_false`, `assertion_false_reason_true`, `both_false`. The
five options are fixed (A–E). Fairness: audits which verdict is correct across the quiz.

**two_tier** (answer + justification):
```json
{ "format": "two_tier", "question": "...",
  "correct": "...", "distractors": ["...", "...", "..."],
  "tier2_question": "Which statement best justifies your answer?",
  "justification_correct": "...",
  "justification_distractors": ["...", "...", "..."], "explanation": "..." }
```
Fairness: tier 1 = balanced position + length audit; tier 2 justification position
balanced independently.

**matching**:
```json
{ "format": "matching", "question": "Match each item:",
  "pairs": [ {"left": "Precision", "right": "TP/(TP+FP)"}, {"left": "...", "right": "..."} ] }
```
Fairness: shuffles both columns; verifies no item sits in a trivial identity slot.

**ordering** / **sequencing** (list `items` in *correct* order; the script shuffles):
```json
{ "format": "ordering", "question": "Order the steps:",
  "items": ["first", "second", "third"], "explanation": "..." }
```
Needs ≥3 items. Fairness: presents shuffled; verifies the order is neither already
correct nor the exact reverse.

## How the fairness checks map to formats (summary)

- **Single correct letter** (single_best_answer, negative_stem, which_is_incorrect,
  cloze_with_options, and tier 1 of two_tier): balanced A/B/C/D position + length
  audit. This is the original guarantee, unchanged.
- **two_tier**: above on tier 1; tier-2 justification position balanced separately.
- **true_false**: True/False balance audit.
- **multiple_true_false**: overall True-proportion audit; option order shuffled.
- **multiple_select**: correct-count-varies audit + per-option length audit; options shuffled.
- **assertion_reason**: verdict-distribution audit.
- **matching**: identity-slot check; both columns shuffled.
- **ordering**: not-already-correct / not-reverse check; items shuffled.

The script cannot rewrite text, so where balance is content-determined (truth
values, verdicts, lengths) it **audits and flags** — you fix the content and
re-run. The bias report only shows the sections relevant to the formats present.

## Writing good questions (the content half)

The script makes the structure fair; it can't make a question *good*.

- **Target real understanding, not trivia.** Favour items a student who memorised
  the text but didn't understand it would still get wrong.
- **Write distractors from plausible misconceptions, not noise.** Each wrong option
  should be something a confused but earnest student might believe — a common
  error, a near-miss, a true-but-irrelevant fact, a correct-sounding claim with one
  wrong detail. See the distractor catalogue in `references/question-types.md`.
- **Keep options parallel and comparable** — same grammatical form, same
  specificity, similar length. This is the biggest thing you control to defeat the
  length bias before the script even runs.
- **Avoid stem giveaways** — no "an ___" grammatical tells, no reliable
  always/never patterns, no keyword echoed only in the correct option.
- **Make the stem self-contained** and ensure **exactly one defensibly-correct
  answer** (per tier, for two_tier; per option, for multiple_select / MTF).

## Running the script

```bash
python scripts/build_quiz.py --input questions.json --output quiz.html
```

- `--format {html,md}` — output format. **Defaults to `html`** (interactive,
  self-grading, fully offline). Use `--format md` for Markdown + answer key. An
  explicit `--format` always wins; otherwise the format is inferred from the
  `--output` extension (`.md`/`.html`).
- `--output PATH` — write the quiz to a file. If omitted, the script still writes
  a file (`quiz.html`, or `quiz.md` under `--format md`) — it does not print the
  quiz to stdout.
- `--seed N` — fix the random seed for reproducible shuffling (useful to get the
  same quiz twice, or to re-roll a flagged matching/ordering layout).

Output: the quiz file (HTML or Markdown). The per-format **bias report prints to
the terminal only** and is never written into the file.

## Honouring the user's request

- **Count** — make as many as asked; default to ~5–10 if unspecified.
- **Difficulty** — "hard"/"exam-level" → lean into application, analysis,
  evaluation and tighter distractors; "quick review" → more recall is fine.
- **Format** — default output is a single self-contained, self-grading
  **interactive HTML** file (radios/checkboxes/dropdowns per format, hidden
  answers, one "Check answers" button that scores and reveals the key, a "Reset"
  button; no network calls). Use `--format md` for a Markdown quiz + an