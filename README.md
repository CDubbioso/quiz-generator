# quiz-generator

A Claude skill that turns any content (lecture notes, textbook chapters, articles, code, docs) into quiz questions that are hard to game.

LLM-written quizzes tend to leak their answers: the correct option sits at the same letter (usually B), it is the longest and most hedged option, or a format always rewards the same strategy ("always pick True"). Telling the model to randomize doesn't fix this reliably, so this skill splits the work:

- **Claude writes the content**: questions, plausible distractors and explanations.
- **`scripts/build_quiz.py` enforces the structure**: it shuffles answer positions to a balanced distribution, checks option lengths and runs a fairness check for each format, then renders the quiz.

## Install

**Easiest:** paste this repo's link into your AI coding agent (Claude Code, Cursor, Codex, etc.) and say *"install this skill"*. The agent follows the steps below.

### Instructions for AI agents

To install this skill for the user:

1. Ask the user where to install it, unless they already said:
   - **Personal**: every project on this machine. For Claude Code, `~/.claude/skills/quiz-generator`.
   - **Project**: only the current repo. For Claude Code, `.claude/skills/quiz-generator` in the project root.
   - For agents other than Claude Code, use that agent's own skills folder. If it doesn't have one, ask the user.
2. Clone the repo into that folder. The folder must be named `quiz-generator` and must have `SKILL.md` at its top level:

   ```bash
   # macOS / Linux, personal install
   git clone --depth 1 https://github.com/CDubbioso/quiz-generator ~/.claude/skills/quiz-generator
   rm -rf ~/.claude/skills/quiz-generator/.git
   ```

   ```powershell
   # Windows PowerShell, personal install
   git clone --depth 1 https://github.com/CDubbioso/quiz-generator "$HOME\.claude\skills\quiz-generator"
   Remove-Item -Recurse -Force "$HOME\.claude\skills\quiz-generator\.git"
   ```

   For a project install, swap the target for `.claude/skills/quiz-generator`. Removing `.git` is optional. Keep it if the user wants to `git pull` updates later.
3. Check that `<target>/SKILL.md` and `<target>/scripts/build_quiz.py` both exist, and that Python 3 is on the PATH. The script uses only the standard library, so nothing else needs installing.
4. Tell the user it's installed and that they may need to restart the agent before the skill shows up. To try it: *"Make me a 10-question quiz on <topic/file>"*.

### Manual install

- **Claude Code:** clone or download the repo into `~/.claude/skills/quiz-generator` (all projects) or `.claude/skills/quiz-generator` (one project).
- **Claude apps (claude.ai / desktop):** download the repo as a ZIP (**Code → Download ZIP**), then upload it as a custom skill in Claude's settings. The ZIP must contain the `quiz-generator` folder with `SKILL.md` inside it.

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
