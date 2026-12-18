# quiz-generator

A Claude skill that turns any content (lecture notes, textbook chapters, articles, code, docs) into quiz questions that are hard to game.

LLM-written quizzes tend to leak their answers: the correct option sits at the same letter (usually B), it is the longest and most hedged option, or a format always rewards the same strategy ("always pick True"). Telling the model to randomize doesn't fix this reliably, so this skill splits the work:

- **Claude writes the content**: questions, plausible distractors and explanations.
- **`scripts/build_quiz.py` enforces the structure**: it shuffles answer positions to a balanced distribution, checks option lengths and runs a fairness check for each format, then renders the quiz.

## Formats

The core format is 4-option single-best-answer. Other formats are opt-in: true/false, multiple-select, assertion-reason, two-tier, matching, ordering, cloze, negative-stem and more. See [`references/question-types.md`](references/question-types.md).

## Layout

```
SKILL.md                     # skill instructions loaded by Claude
scripts/build_quiz.py        # bias enforcement + HTML/Markdown rendering
references/question-types.md # spec for each question format
```

## Usage

To use it as a skill, add this folder to Claude (claude.ai or Claude Code). Claude loads it when you ask it to make a quiz, write MCQs, or quiz you on some material.

To run the script directly:

```bash
python scripts/build_quiz.py --input questions.json --output quiz.html   # interactive, offline HTML
python scripts/build_quiz.py --input questions.json --format md          # Markdown + answer key
python scripts/build_quiz.py --input questions.json --seed 42            # reproducible shuffle
```

The bias report is printed to the terminal and is never written into the quiz file. The JSON input format is documented in `SKILL.md`.
