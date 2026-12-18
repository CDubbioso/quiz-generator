# Question-type taxonomy (reference)

Read this when you need question formats beyond the single-best-answer default,
or want ideas for cognitive depth, content angle, distractor design, or phrasing.
SKILL.md holds the workflow, the JSON schema, and the brief selection logic; this
file holds the full menu.

The script in `scripts/build_quiz.py` only enforces fairness for the formats in
section 1 (it has a handler per format). Sections 2–6 are *content* guidance —
they shape what you write inside those formats; the script does not parse them.

## Table of contents

1. [Question formats](#1-question-formats) — the structural shapes the script
   builds, with JSON and the fairness check applied.
2. [Cognitive depth (Bloom levels)](#2-cognitive-depth-bloom-levels) — vary deliberately.
3. [Content angles](#3-content-angles) — what the question attacks.
4. [Visual & code discrimination](#4-visual--code-discrimination).
5. [Distractor design](#5-distractor-design).
6. [Phrasing / trickiness mechanics](#6-phrasing--trickiness-mechanics).

---

## 1. Question formats

Each entry lists: what it is, when to use it, its JSON shape, and the fairness
check `build_quiz.py` applies. "Single correct letter" formats all reuse the
original balanced-position assignment + length audit.

### Single best answer (default)

- **What:** one clearly best option among plausible ones.
- **When:** the backbone of every quiz; use unless something else fits better.
- **JSON:** omit `format` (or set `"single_best_answer"`); `question`, `correct`,
  `distractors` (≥2), optional `explanation`.
- **Fairness:** balanced A/B/C/D position assignment + length audit.

### True / False

- **What:** judge a single statement true or false.
- **When:** weak alone; strong when the false statements encode real
  misconceptions rather than trivia.
- **JSON:** `"format": "true_false"`, `statement`, boolean `answer`.
- **Fairness:** audits the True/False balance of correct verdicts across the quiz
  (so "always pick True" fails).

### Multiple True / False

- **What:** several statements under one stem, each judged T/F independently.
- **When:** catches *partial* knowledge — a student must get every statement right.
- **JSON:** `"format": "multiple_true_false"`, `question`, `statements` (each
  `{text, answer:bool}`).
- **Fairness:** shuffles statement order; audits the overall proportion of True
  statements across the quiz (so "mark everything True/False" fails).

### Multiple-select / choose-all-that-apply (k-of-n)

- **What:** pick every correct option; no partial credit for spotting one.
- **When:** harder than single-best; good when several things are simultaneously
  true and you want to test completeness.
- **JSON:** `"format": "multiple_select"`, `question`, `correct` (≥1 list),
  `distractors` (≥1 list).
- **Fairness:** shuffles options; audits that the number of correct options
  **varies** across questions (a constant-count guess must fail); per-option length
  audit (flags if correct options are systematically longer than distractors).

### Which statement is correct / incorrect

- **What:** the "find the one false among true" inverse is harder than finding the
  one true.
- **When:** to force validation of every option.
- **JSON:** `"format": "which_is_incorrect"`; otherwise single-best-answer shape,
  with `correct` holding the option the stem asks for.
- **Fairness:** same as single_best_answer.

### Negative stem (NOT / EXCEPT / LEAST)

- **What:** the stem asks for the option that does *not* fit.
- **When:** forces validating every option; pairs well with closely-related sets.
- **JSON:** `"format": "negative_stem"`; single-best-answer shape, `correct` = the
  exception. Phrase the negation in caps in the stem (NOT / EXCEPT / LEAST).
- **Fairness:** same as single_best_answer.

### Assertion-Reason

- **What:** a claim plus a reason; judge each, and whether the reason explains the
  claim. Five canonical verdicts.
- **When:** to catch right-claim/wrong-reasoning and to test causal understanding.
- **JSON:** `"format": "assertion_reason"`, `assertion`, `reason`, `verdict` ∈
  {`both_true_reason_explains`, `both_true_reason_not_explains`,
  `assertion_true_reason_false`, `assertion_false_reason_true`, `both_false`}. The
  five options (A–E) are fixed by the script.
- **Fairness:** audits which canonical verdict is correct across the quiz.

### Two-tier (answer + why)

- **What:** pick the answer, then pick the justification.
- **When:** catches "right answer, wrong reasoning."
- **JSON:** `"format": "two_tier"`, tier-1 `question` / `correct` / `distractors`,
  plus `justification_correct` / `justification_distractors` and optional
  `tier2_question`.
- **Fairness:** tier 1 gets balanced position + length audit; tier-2 justification
  position is balanced independently.

### Matching

- **What:** concept ↔ definition / example (e.g. metric ↔ formula).
- **When:** a set of siblings each with a crisp counterpart.
- **JSON:** `"format": "matching"`, `question`, `pairs` (each `{left, right}`, ≥2).
- **Fairness:** shuffles both columns; verifies no item is left in a trivial
  identity position (no 1→A, 2→B diagonal). Letter-position balance is N/A.

### Ordering / sequencing

- **What:** put the steps of an algorithm or derivation in order.
- **When:** procedures, pipelines, proofs, lifecycles.
- **JSON:** `"format": "ordering"`, `question`, `items` in the *correct* order (≥3).
- **Fairness:** presents items shuffled; verifies the presented order is neither
  already correct nor the exact reverse. Letter-position balance is N/A.

### Cloze / fill-in-with-options

- **What:** completes a definition or equation by filling a blank.
- **When:** precise terminology or formula components.
- **JSON:** `"format": "cloze_with_options"`; single-best-answer shape with the
  blank in `question`.
- **Fairness:** same as single_best_answer.

### Analogy completion

- **What:** "X is to Y as A is to ___."
- **When:** to test structural/relational understanding.
- **JSON:** no dedicated handler — write it as `single_best_answer` (the analogy
  goes in the stem). Fairness: single-best-answer balancer + length audit.

---

## 2. Cognitive depth (Bloom levels — vary deliberately)

A good quiz spreads across levels. All-recall hides gaps; all-application hides
shaky foundations.

- **Recall:** definitions, terminology.
- **Comprehension:** explain or interpret in your own framing.
- **Application:** apply a method or formula to a new case.
- **Analysis:** compare, decompose, find the flaw.
- **Evaluation:** judge which approach is best, and why.

---

## 3. Content angles (what the question attacks)

- **Definitional / conceptual.**
- **Computational / numerical:** work out a value, with traps baked in.
- **Technical / precise:** exact conditions, assumptions, when a theorem or method
  fails.
- **Scenario / vignette / case-based.**
- **Example → category:** "this is an instance of which concept?"
- **Counterexample:** "which of these violates the assumption?"
- **Comparative / discrimination:** X vs Y, especially easily-confused siblings.
- **Prediction / what-if.**
- **Cause-effect & reversed causality:** with distractors that flip the direction.
- **Debugging / error-spotting:** find the bug in code, the flaw in a proof, the
  mistake in a derivation.
- **Interpretation of results / output:** given this output or metric, what does it
  mean?

---

## 4. Visual & code discrimination

- **Plot reading.**
- **Match plot ↔ scenario / model:** e.g. which loss curve matches which setup.
- **Spot the error in a diagram / plot.**
- **Confusion matrix / decision boundary interpretation.**
- **Code tracing:** "what does this snippet output?"
- **Equation identification:** "which formula represents X?"
- **Table interpretation.**

(For image-based items, embed the figure in the stem or as a linked asset and write
the options as single_best_answer or multiple_select.)

---

## 5. Distractor design

The quality of a multiple-choice item lives in its distractors.

- **Common misconceptions:** what a confused student actually believes.
- **Systematic swaps:** swap paired terms (precision ↔ recall, Type I ↔ Type II).
- **Plausible-but-wrong:** superficially right, fails on a detail.
- **Partially correct:** a true statement that doesn't answer *this* question.
- **Right answer to the wrong question:** correct for an adjacent concept.
- **Computational traps:** the number you'd get from a specific predictable mistake
  (sign error, off-by-one, forgotten factor, wrong unit).
- **Numerically close:** so estimation or guessing fails.
- **Overgeneralization:** absolutes (always / never / all) that are almost true.
- **Adjacent-topic distractors:** test separating neighbouring concepts.
- **"All of the above" / "None of the above":** use sparingly and only when genuine.
- **Combination answers:** "A and C", "B and D".

---

## 6. Phrasing / trickiness mechanics

Use deliberately, not to be cruel — each should reward close reading of real
understanding, not punish carelessness alone.

- **Negative and double-negative stems** (pair with the `negative_stem` format).
- **Qualifier words that change everything:** only, always, generally, sometimes,
  if and only if.
- **Conditional / assumption-laden stems:** "assuming i.i.d. data…".
- **Options that differ by one word:** forces close reading.
- **Multi-step stems:** you must compute or reason before evaluating the options.
- **"Best" answer when several are partially true:** degrees of correctness.
