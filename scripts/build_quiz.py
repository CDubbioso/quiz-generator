#!/usr/bin/env python3
"""
build_quiz.py — turn an intermediate question list into a balanced, formatted quiz.

The model writes questions in a simple JSON format where the correct answer is
stored separately from the distractors (so it can't accidentally leak position).
This script then does the parts a language model is bad at: enforcing structural
fairness so the quiz can't be gamed without knowing the material.

SPINE-PLUS-EXTENSIONS
---------------------
Single-best-answer is the default backbone. Every question may carry an optional
`format` field; when it is absent the question is treated as single_best_answer,
so old inputs keep working unchanged. Each format dispatches to its own handler
and its own fairness check:

  - single_best_answer (default), negative_stem / which_is_incorrect,
    cloze_with_options
        -> balanced A/B/C/D position assignment + length audit
  - two_tier
        -> tier-1 balanced position + length audit; tier-2 justification position
           balanced independently
  - true_false
        -> audit the True/False balance of the correct verdicts across the quiz
  - multiple_true_false
        -> shuffle statement order; audit the overall proportion of True
           statements across the whole quiz
  - multiple_select (k-of-n)
        -> shuffle options; audit that the number of correct options VARIES;
           per-option length audit
  - assertion_reason (canonical 5-way)
        -> audit which canonical verdict is correct across the quiz
  - matching
        -> shuffle both columns; verify no item sits in a trivial identity slot
  - ordering / sequencing
        -> shuffle items; verify the presented order is neither already correct
           nor the exact reverse

The unifying rule: any format with a single correct LETTER reuses the position
balancer + length audit; formats without one get a fairness check suited to them.
The script cannot rewrite text, so where balance is content-determined (truth
values, verdicts) it AUDITS and flags, and you fix the content and re-run.

Output
------
The DEFAULT output is a single self-contained, self-grading interactive HTML file
(no CDNs, no network). Use --format md for a Markdown quiz + answer key instead.
The bias report is a build-time check: it prints to the terminal ONLY and is
never written into the deliverable file.

Usage:
    python build_quiz.py --input questions.json [--output quiz.html]
                         [--format html|md] [--seed 42]

See SKILL.md and references/question-types.md for the full JSON schema of each
format and when to reach for it.
"""
import argparse
import json
import random
import string
import sys
from collections import Counter

# ----------------------------------------------------------------------------
# Tunable thresholds
# ----------------------------------------------------------------------------
# If the correct answer is the sole longest option in more than this fraction of
# single-correct-letter questions, the quiz is gameable on length and is flagged.
LENGTH_GIVEAWAY_THRESHOLD = 0.40
# For multiple_select, flag if the correct options are systematically longer than
# the distractors in more than this fraction of questions.
MS_LENGTH_THRESHOLD = 0.40
# Position / verdict / truth distributions are flagged when one value claims more
# than this share (only meaningful once there are at least MIN_N_FOR_SKEW items).
SKEW_SHARE = 0.50
TF_MINORITY_FLOOR = 0.30  # True/False is flagged if the minority dips below this.
MIN_N_FOR_SKEW = 4

# Formats that resolve to a single correct LETTER and therefore reuse the
# position balancer + length audit. (negative_stem / which_is_incorrect /
# cloze_with_options differ from single_best_answer only in stem phrasing.)
SINGLE_LETTER_FORMATS = {
    "single_best_answer",
    "negative_stem",
    "which_is_incorrect",
    "cloze_with_options",
}

# Canonical Assertion-Reason options, fixed order A-E.
AR_OPTIONS = [
    "Both the assertion and the reason are true, and the reason correctly explains the assertion.",
    "Both the assertion and the reason are true, but the reason does not correctly explain the assertion.",
    "The assertion is true, but the reason is false.",
    "The assertion is false, but the reason is true.",
    "Both the assertion and the reason are false.",
]
AR_VERDICTS = {
    "both_true_reason_explains": 0,
    "both_true_reason_not_explains": 1,
    "assertion_true_reason_false": 2,
    "assertion_false_reason_true": 3,
    "both_false": 4,
}


def letters_for(n):
    return list(string.ascii_uppercase[:n])


# ----------------------------------------------------------------------------
# Position balancer (shared by every single-correct-letter format)
# ----------------------------------------------------------------------------
class LetterBalancer:
    """Hands out a 0-based option index per question so that, across all the
    questions it serves, the correct answer lands on each position as evenly as
    possible. Ties are broken randomly so the sequence isn't a predictable cycle.
    Works even when questions have different option counts."""

    def __init__(self, rng):
        self.counts = Counter()
        self.rng = rng

    def assign(self, n_options):
        candidates = list(range(n_options))
        least = min(self.counts.get(i, 0) for i in candidates)
        best = [i for i in candidates if self.counts.get(i, 0) == least]
        choice = self.rng.choice(best)
        self.counts[choice] += 1
        return choice


# ----------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------
def _err(i, msg):
    sys.exit(f"ERROR: question {i}: {msg}")


def _require(cond, i, msg):
    if not cond:
        _err(i, msg)


def normalize_format(q, i):
    fmt = q.get("format", "single_best_answer")
    if not isinstance(fmt, str):
        _err(i, "'format' must be a string if present.")
    fmt = fmt.strip().lower()
    aliases = {
        "sba": "single_best_answer",
        "single": "single_best_answer",
        "sequencing": "ordering",
        "order": "ordering",
        "cloze": "cloze_with_options",
        "negative": "negative_stem",
        "ar": "assertion_reason",
        "mtf": "multiple_true_false",
        "ms": "multiple_select",
        "tf": "true_false",
    }
    fmt = aliases.get(fmt, fmt)
    known = (
        SINGLE_LETTER_FORMATS
        | {"true_false", "multiple_true_false", "multiple_select",
           "assertion_reason", "two_tier", "matching", "ordering"}
    )
    if fmt not in known:
        _err(i, f"unknown format '{fmt}'. Known formats: {sorted(known)}.")
    return fmt


def validate(q, fmt, i):
    if fmt in SINGLE_LETTER_FORMATS:
        _require("question" in q, i, "missing 'question'.")
        _require("correct" in q, i, "missing 'correct'.")
        _require(isinstance(q.get("distractors"), list) and len(q["distractors"]) >= 2,
                 i, "needs a 'distractors' list with at least 2 entries.")
    elif fmt == "true_false":
        _require("statement" in q, i, "true_false needs a 'statement'.")
        _require(isinstance(q.get("answer"), bool), i,
                 "true_false needs a boolean 'answer' (true if the statement is true).")
    elif fmt == "multiple_true_false":
        st = q.get("statements")
        _require(isinstance(st, list) and len(st) >= 2, i,
                 "multiple_true_false needs a 'statements' list of at least 2 items.")
        for j, s in enumerate(st, 1):
            _require(isinstance(s, dict) and "text" in s and isinstance(s.get("answer"), bool),
                     i, f"statement {j} needs 'text' and a boolean 'answer'.")
    elif fmt == "multiple_select":
        _require(isinstance(q.get("correct"), list) and len(q["correct"]) >= 1, i,
                 "multiple_select needs a 'correct' list with at least 1 entry.")
        _require(isinstance(q.get("distractors"), list) and len(q["distractors"]) >= 1, i,
                 "multiple_select needs a 'distractors' list with at least 1 entry.")
    elif fmt == "assertion_reason":
        _require("assertion" in q, i, "assertion_reason needs an 'assertion'.")
        _require("reason" in q, i, "assertion_reason needs a 'reason'.")
        _require(q.get("verdict") in AR_VERDICTS, i,
                 f"assertion_reason needs a 'verdict' in {sorted(AR_VERDICTS)}.")
    elif fmt == "two_tier":
        _require("question" in q, i, "two_tier needs a tier-1 'question'.")
        _require("correct" in q and isinstance(q.get("distractors"), list)
                 and len(q["distractors"]) >= 2, i,
                 "two_tier tier-1 needs 'correct' and >=2 'distractors'.")
        _require("justification_correct" in q
                 and isinstance(q.get("justification_distractors"), list)
                 and len(q["justification_distractors"]) >= 2, i,
                 "two_tier needs 'justification_correct' and >=2 'justification_distractors'.")
    elif fmt == "matching":
        pairs = q.get("pairs")
        _require(isinstance(pairs, list) and len(pairs) >= 2, i,
                 "matching needs a 'pairs' list of at least 2 {left, right} items.")
        for j, p in enumerate(pairs, 1):
            _require(isinstance(p, dict) and "left" in p and "right" in p, i,
                     f"pair {j} needs both 'left' and 'right'.")
    elif fmt == "ordering":
        items = q.get("items")
        _require(isinstance(items, list) and len(items) >= 3, i,
                 "ordering needs an 'items' list of at least 3 steps in correct order.")


# ----------------------------------------------------------------------------
# Per-format builders -> each returns a 'built' dict consumed by render/report
# ----------------------------------------------------------------------------
def build_single_letter(q, fmt, balancer, rng):
    distractors = list(q["distractors"])
    rng.shuffle(distractors)
    n = len(distractors) + 1
    idx = balancer.assign(n)
    options = distractors[:]
    options.insert(idx, q["correct"])
    letters = letters_for(n)
    slots = {letters[k]: options[k] for k in range(n)}
    correct_letter = letters[idx]
    # length audit: is the correct option the sole longest?
    lengths = {L: len(t) for L, t in slots.items()}
    cmax = max(lengths.values())
    sole_longest = lengths[correct_letter] == cmax and list(lengths.values()).count(cmax) == 1
    return {
        "format": fmt, "question": q["question"], "slots": slots,
        "correct_letter": correct_letter, "explanation": q.get("explanation"),
        "length_flag": sole_longest,
    }


def build_true_false(q, rng):
    return {
        "format": "true_false", "statement": q["statement"],
        "answer": bool(q["answer"]), "explanation": q.get("explanation"),
    }


def build_multiple_true_false(q, rng):
    statements = list(q["statements"])
    rng.shuffle(statements)
    return {
        "format": "multiple_true_false",
        "question": q.get("question", "Judge each statement as True or False:"),
        "statements": statements, "explanation": q.get("explanation"),
    }


def build_multiple_select(q, rng):
    opts = [(t, True) for t in q["correct"]] + [(t, False) for t in q["distractors"]]
    rng.shuffle(opts)
    letters = letters_for(len(opts))
    slots, correct_letters, correct_lens, distractor_lens = {}, [], [], []
    for k, (t, is_correct) in enumerate(opts):
        L = letters[k]
        slots[L] = t
        if is_correct:
            correct_letters.append(L)
            correct_lens.append(len(t))
        else:
            distractor_lens.append(len(t))
    # systematically longer = every correct option longer than every distractor
    length_flag = bool(correct_lens) and bool(distractor_lens) and min(correct_lens) > max(distractor_lens)
    return {
        "format": "multiple_select", "question": q["question"], "slots": slots,
        "correct_letters": correct_letters, "explanation": q.get("explanation"),
        "n_correct": len(q["correct"]), "length_flag": length_flag,
    }


def build_assertion_reason(q, rng):
    idx = AR_VERDICTS[q["verdict"]]
    letters = letters_for(len(AR_OPTIONS))
    return {
        "format": "assertion_reason", "assertion": q["assertion"], "reason": q["reason"],
        "verdict": q["verdict"], "correct_letter": letters[idx],
        "explanation": q.get("explanation"),
    }


def build_two_tier(q, balancer1, balancer2, rng):
    t1 = build_single_letter(
        {"question": q["question"], "correct": q["correct"], "distractors": q["distractors"]},
        "single_best_answer", balancer1, rng)
    t2 = build_single_letter(
        {"question": q.get("tier2_question", "Which statement best justifies your answer?"),
         "correct": q["justification_correct"], "distractors": q["justification_distractors"]},
        "single_best_answer", balancer2, rng)
    return {
        "format": "two_tier", "question": q["question"],
        "tier1": t1, "tier2": t2, "explanation": q.get("explanation"),
    }


def _derangement_perm(n, rng, forbid_reverse=False):
    """Return a permutation of range(n) with no fixed point (perm[i] != i),
    and optionally not the exact reverse."""
    identity = list(range(n))
    reverse = identity[::-1]
    for _ in range(200):
        perm = identity[:]
        rng.shuffle(perm)
        if any(perm[i] == i for i in range(n)):
            continue
        if forbid_reverse and perm == reverse:
            continue
        return perm
    # deterministic fallback: rotate by one (always a derangement for n>=2)
    perm = identity[1:] + identity[:1]
    return perm


def build_matching(q, rng):
    pairs = q["pairs"]
    n = len(pairs)
    # shuffle the order lefts are presented in
    left_order = list(range(n))
    rng.shuffle(left_order)
    # place rights so that the correct match for presented-left slot i is NOT at
    # the same positional index i (no trivial 1->A, 2->B ... diagonal).
    perm = _derangement_perm(n, rng)  # perm[i] = which presented-left gets right slot i
    right_slot_pairidx = [left_order[perm[i]] for i in range(n)]
    lefts = [pairs[left_order[i]]["left"] for i in range(n)]
    rights = [pairs[idx]["right"] for idx in right_slot_pairidx]
    letters = letters_for(n)
    # correct answer for left slot i (1-based) -> the right letter holding its match
    answer = {}
    for i in range(n):
        pair_idx = left_order[i]
        right_slot = right_slot_pairidx.index(pair_idx)
        answer[i + 1] = letters[right_slot]
    identity_ok = all(answer[i + 1] != letters[i] for i in range(n))
    return {
        "format": "matching",
        "question": q.get("question", "Match each item on the left to the right:"),
        "lefts": lefts, "rights": rights, "answer": answer,
        "explanation": q.get("explanation"), "identity_ok": identity_ok,
    }


def build_ordering(q, rng):
    items = list(q["items"])  # correct order
    n = len(items)
    perm = _derangement_perm(n, rng, forbid_reverse=True)
    presented = [items[perm[i]] for i in range(n)]
    letters = letters_for(n)
    # correct sequence expressed as the presented letters in correct order
    pos_of = {perm[i]: i for i in range(n)}
    correct_sequence = [letters[pos_of[k]] for k in range(n)]
    trivial = presented == items or presented == items[::-1]
    return {
        "format": "ordering",
        "question": q.get("question", "Put the following steps in the correct order:"),
        "presented": presented, "correct_sequence": correct_sequence,
        "correct_items": items, "explanation": q.get("explanation"), "trivial": trivial,
    }


# ----------------------------------------------------------------------------
# Build orchestration
# ----------------------------------------------------------------------------
def load_questions(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    questions = data.get("questions", [])
    if not questions:
        sys.exit("ERROR: no 'questions' found in the input JSON.")
    return data.get("title", "Quiz"), questions


def build_all(questions, rng):
    sba_balancer = LetterBalancer(rng)      # single-correct-letter formats + two_tier tier1
    just_balancer = LetterBalancer(rng)     # two_tier tier-2 justification
    built = []
    for i, q in enumerate(questions, 1):
        fmt = normalize_format(q, i)
        validate(q, fmt, i)
        if fmt in SINGLE_LETTER_FORMATS:
            built.append(build_single_letter(q, fmt, sba_balancer, rng))
        elif fmt == "true_false":
            built.append(build_true_false(q, rng))
        elif fmt == "multiple_true_false":
            built.append(build_multiple_true_false(q, rng))
        elif fmt == "multiple_select":
            built.append(build_multiple_select(q, rng))
        elif fmt == "assertion_reason":
            built.append(build_assertion_reason(q, rng))
        elif fmt == "two_tier":
            built.append(build_two_tier(q, sba_balancer, just_balancer, rng))
        elif fmt == "matching":
            built.append(build_matching(q, rng))
        elif fmt == "ordering":
            built.append(build_ordering(q, rng))
    return built


# ----------------------------------------------------------------------------
# Markdown rendering
# ----------------------------------------------------------------------------
def _render_lettered(slots):
    return [f"- {L}) {slots[L]}" for L in sorted(slots)]


def render(title, built):
    out = [f"# {title}", ""]
    key = ["## Answer key", ""]
    for i, b in enumerate(built, 1):
        fmt = b["format"]
        if fmt in SINGLE_LETTER_FORMATS:
            out.append(f"**{i}.** {b['question']}")
            out += _render_lettered(b["slots"])
            out.append("")
            key.append(_key_line(i, b["correct_letter"], b.get("explanation")))
        elif fmt == "true_false":
            out.append(f"**{i}.** True or False: {b['statement']}")
            out.append("")
            key.append(_key_line(i, "True" if b["answer"] else "False", b.get("explanation")))
        elif fmt == "multiple_true_false":
            out.append(f"**{i}.** {b['question']}")
            for j, s in enumerate(b["statements"], 1):
                out.append(f"- {j}. {s['text']}  (True / False)")
            out.append("")
            verdicts = ", ".join(
                f"{j}: {'True' if s['answer'] else 'False'}" for j, s in enumerate(b["statements"], 1))
            key.append(_key_line(i, verdicts, b.get("explanation")))
        elif fmt == "multiple_select":
            out.append(f"**{i}.** {b['question']} *(select all that apply)*")
            out += _render_lettered(b["slots"])
            out.append("")
            key.append(_key_line(i, ", ".join(sorted(b["correct_letters"])), b.get("explanation")))
        elif fmt == "assertion_reason":
            out.append(f"**{i}.** Assertion: {b['assertion']}")
            out.append(f"   Reason: {b['reason']}")
            for k, opt in enumerate(AR_OPTIONS):
                out.append(f"- {string.ascii_uppercase[k]}) {opt}")
            out.append("")
            key.append(_key_line(i, b["correct_letter"], b.get("explanation")))
        elif fmt == "two_tier":
            t1, t2 = b["tier1"], b["tier2"]
            out.append(f"**{i}.** {t1['question']}")
            out += _render_lettered(t1["slots"])
            out.append(f"   *Then:* {t2['question']}")
            out += [f"  - {L}) {t2['slots'][L]}" for L in sorted(t2["slots"])]
            out.append("")
            ans = f"Tier 1: {t1['correct_letter']}; Tier 2: {t2['correct_letter']}"
            key.append(_key_line(i, ans, b.get("explanation")))
        elif fmt == "matching":
            out.append(f"**{i}.** {b['question']}")
            for j, left in enumerate(b["lefts"], 1):
                out.append(f"- {j}. {left}")
            out.append("")
            for k, right in enumerate(b["rights"]):
                out.append(f"  - {string.ascii_uppercase[k]}) {right}")
            out.append("")
            mapping = ", ".join(f"{num}->{b['answer'][num]}" for num in sorted(b["answer"]))
            key.append(_key_line(i, mapping, b.get("explanation")))
        elif fmt == "ordering":
            out.append(f"**{i}.** {b['question']}")
            for k, item in enumerate(b["presented"]):
                out.append(f"- {string.ascii_uppercase[k]}) {item}")
            out.append("")
            seq = " -> ".join(b["correct_sequence"])
            key.append(_key_line(i, seq, b.get("explanation")))
    out.append("---")
    out.append("")
    out += key
    out.append("")
    return "\n".join(out)


def _key_line(i, answer, explanation):
    line = f"**{i}.** {answer}"
    if explanation:
        line += f" — {explanation}"
    return line + "\n"


# ----------------------------------------------------------------------------
# Adaptive bias report (printed to the terminal only — never written to a file)
# ----------------------------------------------------------------------------
def bias_report(built):
    lines = ["", "## Bias report (terminal only — never written into the quiz file)", ""]

    # --- single-correct-letter position + length (incl. two_tier tiers) ---
    pos = Counter()
    length_flags = []
    n_letter = 0
    for i, b in enumerate(built, 1):
        if b["format"] in SINGLE_LETTER_FORMATS:
            pos[b["correct_letter"]] += 1
            n_letter += 1
            if b["length_flag"]:
                length_flags.append(i)
        elif b["format"] == "two_tier":
            pos[b["tier1"]["correct_letter"]] += 1
            n_letter += 1
            if b["tier1"]["length_flag"]:
                length_flags.append(i)
    if n_letter:
        dist = ", ".join(f"{L}: {pos.get(L, 0)}" for L in sorted(pos))
        lines.append(f"- Single-best-answer position distribution (n={n_letter}): {dist}")
        lines += _skew_note(pos, n_letter, "position")
        lines += _length_note(length_flags, n_letter, LENGTH_GIVEAWAY_THRESHOLD)

    # --- two_tier justification (tier-2) position ---
    t2pos = Counter()
    n_t2 = 0
    for b in built:
        if b["format"] == "two_tier":
            t2pos[b["tier2"]["correct_letter"]] += 1
            n_t2 += 1
    if n_t2:
        dist = ", ".join(f"{L}: {t2pos.get(L, 0)}" for L in sorted(t2pos))
        lines.append(f"- Two-tier justification (tier-2) position distribution (n={n_t2}): {dist}")
        lines += _skew_note(t2pos, n_t2, "tier-2 position")

    # --- true_false verdict balance ---
    tf = [b for b in built if b["format"] == "true_false"]
    if tf:
        c = Counter("True" if b["answer"] else "False" for b in tf)
        lines.append(f"- True/False balance (n={len(tf)}): True: {c.get('True',0)}, False: {c.get('False',0)}")
        lines += _tf_note(c, len(tf))

    # --- multiple_true_false overall truth proportion ---
    mtf = [b for b in built if b["format"] == "multiple_true_false"]
    if mtf:
        all_ans = [s["answer"] for b in mtf for s in b["statements"]]
        c = Counter("True" if a else "False" for a in all_ans)
        total = len(all_ans)
        lines.append(
            f"- Multiple-True/False statement balance ({total} statements across "
            f"{len(mtf)} questions): True: {c.get('True',0)}, False: {c.get('False',0)}")
        lines += _tf_note(c, total)

    # --- multiple_select correct-count distribution + per-option length ---
    ms = [(i, b) for i, b in enumerate(built, 1) if b["format"] == "multiple_select"]
    if ms:
        counts = Counter(b["n_correct"] for _, b in ms)
        dist = ", ".join(f"{k}: {counts[k]}" for k in sorted(counts))
        lines.append(f"- Multiple-select correct-count distribution (n={len(ms)}): {{{dist}}}")
        if len(ms) >= 2 and len(counts) == 1:
            lines.append(
                "  -> WARNING: every multiple-select question has the same number of "
                "correct options. A constant-count guess works; vary the count.")
        ms_len_flags = [i for i, b in ms if b["length_flag"]]
        if ms_len_flags:
            rate = len(ms_len_flags) / len(ms)
            lines.append(
                f"  -> LENGTH: correct options are all longer than every distractor in "
                f"{len(ms_len_flags)}/{len(ms)} questions ({rate:.0%}): {ms_len_flags}.")
            if rate > MS_LENGTH_THRESHOLD:
                lines.append("     Above threshold — lengthen distractors on these and re-run.")
        else:
            lines.append("  -> LENGTH: no multiple-select question has correct options systematically longer.")

    # --- assertion_reason verdict distribution ---
    ar = [b for b in built if b["format"] == "assertion_reason"]
    if ar:
        c = Counter(b["verdict"] for b in ar)
        dist = ", ".join(f"{v}: {c[v]}" for v in sorted(c))
        lines.append(f"- Assertion-Reason verdict distribution (n={len(ar)}): {dist}")
        if len(ar) >= MIN_N_FOR_SKEW:
            top, top_n = c.most_common(1)[0]
            if top_n / len(ar) > SKEW_SHARE:
                lines.append(
                    f"  -> WARNING: verdict '{top}' is correct in {top_n}/{len(ar)} "
                    "questions. Spread the canonical verdicts more evenly.")
        elif len(c) == 1 and len(ar) > 1:
            lines.append("  -> WARNING: all assertion-reason items share one verdict; vary them.")

    # --- matching identity check ---
    mt = [(i, b) for i, b in enumerate(built, 1) if b["format"] == "matching"]
    if mt:
        bad = [i for i, b in mt if not b["identity_ok"]]
        if bad:
            lines.append(f"- Matching: trivial identity alignment present in questions {bad} (regenerate / reseed).")
        else:
            lines.append(f"- Matching ({len(mt)}): columns shuffled, no trivial 1->A diagonal. OK.")

    # --- ordering trivial-order check ---
    od = [(i, b) for i, b in enumerate(built, 1) if b["format"] == "ordering"]
    if od:
        bad = [i for i, b in od if b["trivial"]]
        if bad:
            lines.append(f"- Ordering: presented order is already correct or exact reverse in {bad} (regenerate / reseed).")
        else:
            lines.append(f"- Ordering ({len(od)}): presented order is neither correct nor reverse. OK.")

    if len(lines) == 3:
        lines.append("- (No fairness-checkable formats present.)")
    return "\n".join(lines)


def _skew_note(counter, n, label):
    if n < MIN_N_FOR_SKEW:
        return []
    top, top_n = counter.most_common(1)[0]
    if top_n / n > SKEW_SHARE:
        return [f"  -> WARNING: {label} '{top}' holds {top_n}/{n} correct answers; distribution is skewed."]
    return ["  -> OK: no single position dominates."]


def _length_note(flagged, n, threshold):
    if not flagged:
        return ["- LENGTH GIVEAWAY: none. The correct answer is never the sole longest option."]
    rate = len(flagged) / n
    out = [f"- LENGTH GIVEAWAY: correct answer is the sole longest option in "
           f"{len(flagged)}/{n} questions ({rate:.0%}): {flagged}."]
    if rate > threshold:
        out.append("  -> Above threshold. Lengthen the distractors on these questions, then re-run.")
    else:
        out.append("  -> Below threshold, but tighten these if you can.")
    return out


def _tf_note(counter, n):
    if n < MIN_N_FOR_SKEW:
        return []
    minority = min(counter.get("True", 0), counter.get("False", 0))
    if minority / n < TF_MINORITY_FLOOR:
        return ["  -> WARNING: True/False is skewed; an 'always pick the majority' "
                "strategy would score well. Rebalance the verdicts."]
    return ["  -> OK: True and False are reasonably balanced."]


# ----------------------------------------------------------------------------
# Interactive HTML renderer
# ----------------------------------------------------------------------------
# NOTE: The correct answers are embedded in the generated .html file (serialized
# into the <script id="quiz-data"> JSON blob, so they are visible via
# view-source). That is intentional and fine for a personal/offline study tool —
# the file must grade itself with no network calls. Do not use this output where
# the taker must not be able to see the key.
def quiz_payload(title, built):
    """Convert the already-built quiz into a JSON-serializable blob the embedded
    JS renders and grades from. Nothing is recomputed in JS — the positions,
    shuffles and keys produced by the Python builders are preserved verbatim."""
    qs = []
    for b in built:
        fmt = b["format"]
        if fmt in SINGLE_LETTER_FORMATS:
            qs.append({
                "type": "single", "stem": b["question"],
                "options": [{"letter": L, "text": b["slots"][L]} for L in sorted(b["slots"])],
                "correct": b["correct_letter"], "explanation": b.get("explanation"),
            })
        elif fmt == "true_false":
            qs.append({
                "type": "true_false", "stem": b["statement"],
                "correct": bool(b["answer"]), "explanation": b.get("explanation"),
            })
        elif fmt == "multiple_true_false":
            qs.append({
                "type": "mtf", "stem": b["question"],
                "statements": [{"text": s["text"], "answer": bool(s["answer"])} for s in b["statements"]],
                "explanation": b.get("explanation"),
            })
        elif fmt == "multiple_select":
            qs.append({
                "type": "multi", "stem": b["question"],
                "options": [{"letter": L, "text": b["slots"][L]} for L in sorted(b["slots"])],
                "correct": sorted(b["correct_letters"]), "explanation": b.get("explanation"),
            })
        elif fmt == "assertion_reason":
            qs.append({
                "type": "assertion_reason", "assertion": b["assertion"], "reason": b["reason"],
                "options": [{"letter": string.ascii_uppercase[k], "text": AR_OPTIONS[k]}
                            for k in range(len(AR_OPTIONS))],
                "correct": b["correct_letter"], "explanation": b.get("explanation"),
            })
        elif fmt == "two_tier":
            t1, t2 = b["tier1"], b["tier2"]
            qs.append({
                "type": "two_tier", "stem": b["question"],
                "tier1": {"options": [{"letter": L, "text": t1["slots"][L]} for L in sorted(t1["slots"])],
                          "correct": t1["correct_letter"]},
                "tier2": {"stem": t2["question"],
                          "options": [{"letter": L, "text": t2["slots"][L]} for L in sorted(t2["slots"])],
                          "correct": t2["correct_letter"]},
                "explanation": b.get("explanation"),
            })
        elif fmt == "matching":
            qs.append({
                "type": "matching", "stem": b["question"],
                "lefts": [{"num": i + 1, "text": b["lefts"][i]} for i in range(len(b["lefts"]))],
                "rights": [{"letter": string.ascii_uppercase[k], "text": b["rights"][k]}
                           for k in range(len(b["rights"]))],
                "answer": {str(k): v for k, v in b["answer"].items()},
                "explanation": b.get("explanation"),
            })
        elif fmt == "ordering":
            presented = b["presented"]
            items = [{"id": i, "text": presented[i]} for i in range(len(presented))]
            correct_order = [presented.index(t) for t in b["correct_items"]]
            qs.append({
                "type": "ordering", "stem": b["question"], "items": items,
                "correct_order": correct_order, "explanation": b.get("explanation"),
            })
    return {"title": title, "questions": qs}


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --ok:#1a7f37; --okbg:#e8f5ec; --bad:#cf222e; --badbg:#fbe9ea;
          --line:#d0d7de; --muted:#57606a; --accent:#0969da; }
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
         line-height: 1.5; color: #1f2328; margin: 0; padding: 1.5rem 1rem 5rem;
         background: #f6f8fa; }
  main { max-width: 760px; margin: 0 auto; }
  h1 { font-size: 1.5rem; margin: 0 0 0.25rem; }
  .sub { color: var(--muted); margin: 0 0 1.5rem; font-size: 0.95rem; }
  .q { background: #fff; border: 1px solid var(--line); border-radius: 10px;
       padding: 1rem 1.1rem; margin-bottom: 1rem; }
  .q.correct { border-color: var(--ok); background: var(--okbg); }
  .q.incorrect { border-color: var(--bad); background: var(--badbg); }
  .stem { margin: 0 0 0.75rem; font-weight: 600; }
  .ar-line { margin: 0.15rem 0; }
  fieldset { border: 0; margin: 0; padding: 0; }
  legend { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  .opt { display: flex; align-items: flex-start; gap: 0.5rem; padding: 0.3rem 0.4rem;
         border-radius: 6px; }
  .opt:hover { background: rgba(9,105,218,0.06); }
  .opt input { margin-top: 0.3rem; }
  .opt label { cursor: pointer; flex: 1; }
  .tier { margin-top: 0.75rem; padding-top: 0.5rem; border-top: 1px dashed var(--line); }
  .tier-q { font-weight: 600; margin-bottom: 0.4rem; }
  .stmt { display: flex; align-items: flex-start; gap: 0.75rem; padding: 0.4rem 0;
          border-bottom: 1px solid #f0f0f0; }
  .stmt-text { flex: 1; }
  .stmt-tf label { margin-left: 0.6rem; }
  .mark { font-weight: 700; margin-left: 0.4rem; }
  .mark.ok { color: var(--ok); }
  .mark.no { color: var(--bad); }
  table.match { width: 100%; border-collapse: collapse; }
  table.match td { padding: 0.35rem 0.4rem; vertical-align: top; }
  .right-col { color: var(--muted); font-size: 0.95rem; margin-top: 0.5rem; }
  select { padding: 0.25rem; border: 1px solid var(--line); border-radius: 6px;
           font-size: 0.95rem; background: #fff; }
  .feedback { margin-top: 0.75rem; padding: 0.6rem 0.75rem; border-radius: 8px;
              background: #fff; border: 1px solid var(--line); display: none; }
  .feedback.show { display: block; }
  .feedback .verdict { font-weight: 700; }
  .feedback .verdict.ok { color: var(--ok); }
  .feedback .verdict.no { color: var(--bad); }
  .feedback .ans { margin-top: 0.3rem; }
  .feedback .expl { margin-top: 0.3rem; color: var(--muted); }
  .bar { position: sticky; bottom: 0; background: #f6f8fa; padding: 0.75rem 0;
         display: flex; gap: 0.75rem; align-items: center; flex-wrap: wrap; }
  button { font-size: 1rem; padding: 0.5rem 1rem; border-radius: 8px; border: 1px solid var(--accent);
           background: var(--accent); color: #fff; cursor: pointer; }
  button.secondary { background: #fff; color: var(--accent); }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  #score { font-weight: 700; font-size: 1.1rem; }
  .li-pos { display: flex; align-items: center; gap: 0.5rem; padding: 0.3rem 0; }
  .li-pos .li-text { flex: 1; }
</style>
</head>
<body>
<main>
  <h1 id="title"></h1>
  <p class="sub">Answer the questions, then press <strong>Check answers</strong>. Your selections stay private until you submit.</p>
  <div id="quiz"></div>
  <div class="bar">
    <button id="check">Check answers</button>
    <button id="reset" class="secondary">Reset</button>
    <span id="score" role="status" aria-live="polite"></span>
  </div>
</main>
<script id="quiz-data" type="application/json">__DATA__</script>
<script>
"use strict";
var QUIZ = JSON.parse(document.getElementById("quiz-data").textContent);
var submitted = false;
document.getElementById("title").textContent = QUIZ.title;
document.title = QUIZ.title;

function elem(tag, attrs, kids) {
  var e = document.createElement(tag);
  if (attrs) for (var k in attrs) {
    if (k === "text") e.textContent = attrs[k];
    else if (k === "html") e.innerHTML = attrs[k];
    else e.setAttribute(k, attrs[k]);
  }
  (kids || []).forEach(function (c) { if (c) e.appendChild(c); });
  return e;
}

function radioOpt(name, value, labelText, bare) {
  var id = name + "_" + value;
  var input = elem("input", { type: "radio", name: name, value: value, id: id });
  var label = elem("label", { for: id, text: labelText });
  return elem("span", bare ? {} : { class: "opt" }, [input, label]);
}
function checkOpt(name, value, labelText) {
  var id = name + "_" + value;
  var input = elem("input", { type: "checkbox", name: name, value: value, id: id });
  var label = elem("label", { for: id, text: labelText });
  return elem("div", { class: "opt" }, [input, label]);
}

function buildQuestion(q, idx) {
  var card = elem("div", { class: "q", id: "q" + idx });
  var name = "q" + idx;
  if (q.type === "assertion_reason") {
    card.appendChild(elem("p", { class: "stem", text: (idx + 1) + "." }));
    var a = elem("p", { class: "ar-line" });
    a.appendChild(elem("strong", { text: "Assertion: " }));
    a.appendChild(document.createTextNode(q.assertion));
    card.appendChild(a);
    var r = elem("p", { class: "ar-line" });
    r.appendChild(elem("strong", { text: "Reason: " }));
    r.appendChild(document.createTextNode(q.reason));
    card.appendChild(r);
  } else {
    card.appendChild(elem("p", { class: "stem", text: (idx + 1) + ". " + (q.stem || "") }));
  }

  if (q.type === "single" || q.type === "assertion_reason") {
    var fs = elem("fieldset");
    fs.appendChild(elem("legend", { text: "Choose one answer" }));
    q.options.forEach(function (o) {
      fs.appendChild(radioOpt(name, o.letter, o.letter + ") " + o.text));
    });
    card.appendChild(fs);
  } else if (q.type === "true_false") {
    var fs2 = elem("fieldset");
    fs2.appendChild(elem("legend", { text: "True or False" }));
    fs2.appendChild(radioOpt(name, "true", "True"));
    fs2.appendChild(radioOpt(name, "false", "False"));
    card.appendChild(fs2);
  } else if (q.type === "multi") {
    card.appendChild(elem("p", { class: "right-col", text: "Select all that apply." }));
    q.options.forEach(function (o) {
      card.appendChild(checkOpt(name, o.letter, o.letter + ") " + o.text));
    });
  } else if (q.type === "mtf") {
    q.statements.forEach(function (s, j) {
      var sname = name + "_s" + j;
      var row = elem("div", { class: "stmt" });
      row.appendChild(elem("span", { class: "stmt-text", text: (j + 1) + ". " + s.text }));
      var tf = elem("span", { class: "stmt-tf" }, [
        radioOpt(sname, "true", "True", true),
        radioOpt(sname, "false", "False", true)
      ]);
      row.appendChild(tf);
      card.appendChild(row);
    });
  } else if (q.type === "two_tier") {
    var fsa = elem("fieldset");
    fsa.appendChild(elem("legend", { text: "Tier 1" }));
    q.tier1.options.forEach(function (o) {
      fsa.appendChild(radioOpt(name + "_t1", o.letter, o.letter + ") " + o.text));
    });
    card.appendChild(fsa);
    var tier = elem("div", { class: "tier" });
    tier.appendChild(elem("div", { class: "tier-q", text: q.tier2.stem }));
    var fsb = elem("fieldset");
    fsb.appendChild(elem("legend", { text: "Tier 2" }));
    q.tier2.options.forEach(function (o) {
      fsb.appendChild(radioOpt(name + "_t2", o.letter, o.letter + ") " + o.text));
    });
    tier.appendChild(fsb);
    card.appendChild(tier);
  } else if (q.type === "matching") {
    var tbl = elem("table", { class: "match" });
    q.lefts.forEach(function (l) {
      var sel = elem("select", { id: name + "_l" + l.num, "aria-label": "Match for " + l.text });
      sel.appendChild(elem("option", { value: "", text: "—" }));
      q.rights.forEach(function (rr) {
        sel.appendChild(elem("option", { value: rr.letter, text: rr.letter }));
      });
      var td1 = elem("td", { text: l.num + ". " + l.text });
      var td2 = elem("td", null, [sel]);
      tbl.appendChild(elem("tr", null, [td1, td2]));
    });
    card.appendChild(tbl);
    var rl = elem("div", { class: "right-col" }, [elem("p", { text: "Options:" })]);
    q.rights.forEach(function (rr) {
      rl.appendChild(elem("div", { text: rr.letter + ") " + rr.text }));
    });
    card.appendChild(rl);
  } else if (q.type === "ordering") {
    var n = q.items.length;
    card.appendChild(elem("p", { class: "right-col", text: "Assign each item a position (1 = first)." }));
    q.items.forEach(function (it) {
      var row = elem("div", { class: "li-pos" });
      var sel = elem("select", { id: name + "_pos" + it.id, "aria-label": "Position for " + it.text });
      sel.appendChild(elem("option", { value: "", text: "#" }));
      for (var p = 1; p <= n; p++) sel.appendChild(elem("option", { value: String(p), text: String(p) }));
      row.appendChild(sel);
      row.appendChild(elem("span", { class: "li-text", text: it.text }));
      card.appendChild(row);
    });
  }

  card.appendChild(elem("div", { class: "feedback", id: name + "_fb" }));
  return card;
}

function getRadio(name) {
  var r = document.querySelector('input[name="' + name + '"]:checked');
  return r ? r.value : null;
}

function gradeQuestion(q, idx) {
  var name = "q" + idx;
  var correct = false;
  var ansText = "";
  if (q.type === "single" || q.type === "assertion_reason") {
    correct = getRadio(name) === q.correct;
    ansText = "Correct answer: " + q.correct;
  } else if (q.type === "true_false") {
    correct = (getRadio(name) === "true") === q.correct;
    ansText = "Correct answer: " + (q.correct ? "True" : "False");
  } else if (q.type === "multi") {
    var chosen = Array.prototype.slice.call(
      document.querySelectorAll('input[name="' + name + '"]:checked'))
      .map(function (c) { return c.value; }).sort();
    var key = q.correct.slice().sort();
    correct = chosen.length === key.length && chosen.every(function (v, i) { return v === key[i]; });
    ansText = "Correct selection: " + key.join(", ");
  } else if (q.type === "mtf") {
    var all = true; var parts = [];
    q.statements.forEach(function (s, j) {
      var ok = (getRadio(name + "_s" + j) === "true") === s.answer;
      if (!ok) all = false;
      parts.push((j + 1) + ": " + (s.answer ? "True" : "False"));
      var row = document.querySelectorAll("#q" + idx + " .stmt")[j];
      if (row) row.appendChild(elem("span", { class: "mark " + (ok ? "ok" : "no"), text: ok ? "✓" : "✗" }));
    });
    correct = all;
    ansText = "Correct: " + parts.join(", ");
  } else if (q.type === "two_tier") {
    correct = getRadio(name + "_t1") === q.tier1.correct && getRadio(name + "_t2") === q.tier2.correct;
    ansText = "Correct: tier 1 = " + q.tier1.correct + ", tier 2 = " + q.tier2.correct;
  } else if (q.type === "matching") {
    var allm = true; var parts2 = [];
    q.lefts.forEach(function (l) {
      var sel = document.getElementById(name + "_l" + l.num);
      var want = q.answer[String(l.num)];
      if (!sel || sel.value !== want) allm = false;
      parts2.push(l.num + "→" + want);
    });
    correct = allm;
    ansText = "Correct matches: " + parts2.join(", ");
  } else if (q.type === "ordering") {
    var placed = [];
    q.items.forEach(function (it) {
      var sel = document.getElementById(name + "_pos" + it.id);
      placed.push({ id: it.id, pos: sel ? parseInt(sel.value, 10) : NaN });
    });
    placed.sort(function (a, b) { return a.pos - b.pos; });
    var seq = placed.map(function (p) { return p.id; });
    correct = seq.length === q.correct_order.length &&
              seq.every(function (v, i) { return v === q.correct_order[i]; });
    var byId = {}; q.items.forEach(function (it) { byId[it.id] = it.text; });
    ansText = "Correct order: " + q.correct_order.map(function (id, i) {
      return (i + 1) + ". " + byId[id]; }).join("  |  ");
  }

  var card = document.getElementById("q" + idx);
  card.classList.remove("correct", "incorrect");
  card.classList.add(correct ? "correct" : "incorrect");
  var fb = document.getElementById(name + "_fb");
  fb.innerHTML = "";
  fb.appendChild(elem("div", { class: "verdict " + (correct ? "ok" : "no"),
    text: correct ? "Correct" : "Incorrect" }));
  fb.appendChild(elem("div", { class: "ans", text: ansText }));
  if (q.explanation) fb.appendChild(elem("div", { class: "expl", text: q.explanation }));
  fb.classList.add("show");
  return correct;
}

function checkAll() {
  if (submitted) return;
  submitted = true;
  var score = 0;
  QUIZ.questions.forEach(function (q, i) { if (gradeQuestion(q, i)) score++; });
  document.getElementById("score").textContent = "Score: " + score + " / " + QUIZ.questions.length;
  document.getElementById("check").disabled = true;
}

function reset() {
  submitted = false;
  document.getElementById("check").disabled = false;
  document.getElementById("score").textContent = "";
  document.getElementById("quiz").innerHTML = "";
  buildAll();
}

function buildAll() {
  var container = document.getElementById("quiz");
  QUIZ.questions.forEach(function (q, i) { container.appendChild(buildQuestion(q, i)); });
}

document.getElementById("check").addEventListener("click", checkAll);
document.getElementById("reset").addEventListener("click", reset);
buildAll();
</script>
</body>
</html>
"""


def render_html(title, built):
    payload = quiz_payload(title, built)
    data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
    safe_title = (title or "Quiz").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return HTML_TEMPLATE.replace("__TITLE__", safe_title).replace("__DATA__", data)


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Build a balanced, multi-format quiz.")
    ap.add_argument("--input", required=True, help="Path to the questions JSON.")
    ap.add_argument("--output", help="Output path (default: quiz.html, or quiz.md for --format md).")
    ap.add_argument("--format", choices=["html", "md"], default=None,
                    help="Output format. Default: html (interactive, self-grading).")
    ap.add_argument("--seed", type=int, default=None, help="Seed for reproducible shuffling.")
    args = ap.parse_args()

    # Resolve format: an explicit --format always wins; otherwise infer from the
    # --output extension; otherwise default to html.
    fmt = args.format
    out = args.output
    if fmt is None:
        if out and out.lower().endswith(".md"):
            fmt = "md"
        elif out and out.lower().endswith(".html"):
            fmt = "html"
        else:
            fmt = "html"
    if not out:
        out = "quiz.html" if fmt == "html" else "quiz.md"

    rng = random.Random(args.seed)
    title, questions = load_questions(args.input)
    built = build_all(questions, rng)

    # The deliverable file NEVER contains the bias report — it is a build-time
    # check printed to the terminal only.
    content = render_html(title, built) if fmt == "html" else render(title, built)
    report = bias_report(built)

    if not content.endswith("\n"):
        content += "\n"
    with open(out, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Wrote quiz to {out}  (format: {fmt})")
    print(report)


if __name__ == "__main__":
    main()
