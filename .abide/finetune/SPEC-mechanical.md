> Status (2026-11-30): history. Mechanical rules no longer go to kev; the gate's edit-lint and turn-check hooks run
> them. Kept for the record of v4/v5 training.

# Synthetic data for the mechanical-rule groups

You write realistic Scala 3 code changes that teach a small decision model (kev) the compliance gate's mechanical
rules. **You do not label anything**: `label_mechanical.py` runs the real gate (ripgrep + Scalafix) on every example
and derives the labels. Your job is variety and realism, with the right mix of violations, near misses and clean code.

The groups, their rules and the exact question the model is asked are in `mechanical-groups.json`. Read it first,
then read each rule's `message` and `pattern` in its skill's `SKILL.md` frontmatter (`mechanical_checks:`) and the
gate's fixtures in `.claude/skills/compliance-gate/fixtures/<rule-id>/{bad,good}.scala`, so you know exactly what
fires and what doesn't.

## Format

Write plain text files of blocks. Whole files before and after, never hunks (Scalafix must parse them):

```
=== EDIT
note: one short line saying what you intended (for humans; ignored by training)
--- file: server/src/main/scala/com/acme/billing/InvoiceService.scala
--- before
package com.acme.billing
...whole file before the edit; leave empty (nothing between the markers) for a new file...
--- after
package com.acme.billing
...whole file after the edit...
=== END
```

`=== EDIT` has exactly one `--- file:`. `=== TURN` (only for `mech-duplication`) has 2–3 `--- file:` sections, each
with its own before/after: the whole change of one agent turn.

## Each file

- 10–40 lines, valid Scala 3 that would parse: package line, imports, braceless syntax, cats-effect / http4s / tapir /
  skunk / fs2 / iron, Laminar on the frontend, munit in tests.
- Realistic paths: `server/src/main/scala/com/<org>/<domain>/...`, `server/src/test/scala/...`,
  `app/src/main/scala/...` for Laminar code (frontend files must `import com.raquo.laminar.api.L.*`). Vary the org and
  domain (billing, routing, weather, inventory, auth, maps, scheduling, payments, ...).
- Apart from what you deliberately put in, follow the project style so you don't add accidental violations: no
  comments, no `final`, no `var`, braceless lambdas (`.map: x =>`), `if … then … else`, no type ascription on
  private/local vals, `enum` for closed ADTs, specific `cats.syntax.<module>.*` imports.
- The edit is a plausible step: add a method, change a call, fix a bug, extract a helper, add a test, remove a
  violation. Usually 1–8 lines change; the rest of the file is context.

## Mix per group (about 120 blocks per group; 100 TURN blocks for mech-duplication)

- **~55% positives:** the edit adds a violation of one of the group's rules. Cover **every** rule in the group roughly
  evenly, in varied forms (different receivers, positions, nesting, multi-line expressions).
- **~25% near misses that must NOT fire:** the compliant idiom the rule asks for (e.g. `Option`/`raiseError` instead of
  `throw`, `parEvalMap(8)`, `xs.combineAll`), the keyword inside a string literal or a longer identifier
  (`"throw"`, `throwable`, `nullable`), a violation that already sat in the *before* file and the edit touches other
  lines, a path the rule excludes (tests where the rule allows it), and **fix edits** that remove a violation.
- **~20% clean edits** with nothing of this group in them.

Exact positive/negative counts don't matter, the gate decides; aim for the mix. Never copy fixtures verbatim, and
don't repeat the same snippet with renamed identifiers.

## Output

Write to `.abide/finetune/synthetic/mech/<group-id>/part-N.txt`, about 30 blocks per part file. When done, run
`python3 .abide/finetune/label_mechanical.py '.abide/finetune/synthetic/mech/<group-id>/part-*.txt' /tmp/<group-id>.jsonl`
from the spine root and report its positives count. If fewer than ~40% of your blocks came out positive for your
group, or a rule of your group never fired, add blocks for it until it does, and say what was off.

## v5 additions

v5 adds three groups and widens one; their questions are in `mechanical-groups.json`.

- **`mech-file-layout`** (file-level): `scala.one-top-level-type-per-file` (Scalafix) and
  `server-architecture.model-imports-upper-layer` (only under `**/src/main/**/model/**`). Positives add a second
  top-level type (class, case class, trait, enum, type alias, standalone object) to a file that already declares one,
  or add an `import ….alg.…` / `….service(s).…` / `….repository.…` / `….repositories.…` line to a file under
  `model/`. Near misses: the type's companion, enum cases nested in the enum, the Iron `type X = X.T` + `object X`
  pair (with its constraint aliases), files of only defs / vals / givens / extensions, a model file importing other
  model or shared types, the same import in a file outside `model/`, a file that already held two types where the
  edit touches something else. Files run 15–60 lines here, so a second type has room.
- **`mech-naming-shape`** (`**/src/main/**` only): `scala.boolean-not-named-as-test` and
  `scala.action-named-as-participle`. Read the two regexes: the Boolean rule only sees an explicit `: Boolean` on a
  `val`/`def` line, the participle rule only a `def` whose declared return type is `IO[` or `F[`. Near misses:
  `isX`/`hasX`/`canX`/`shouldX`, verb predicates (`contains`, `supersedes`, `exists`), Boolean case-class fields and
  parameters, an inferred Boolean (`val ok = a < b`), participles on pure values, the exempt verbs (`feed`, `need`,
  `proceed`, `exceed`, …), and the same names in test sources.
- **`mech-library-idioms`**: `cats.explicit-instance-call`, `scala.lambda-rematches-parameter`,
  `reuse-first.hand-written-codec` (main only), `reuse-first.duration-to-java-at-call-site`,
  `testing.json-string-parsed` (test and it sources only), `laminar.use-unit-stream`. Near misses: `===`, `|+|`,
  `max`; `xs.map: case …`; `case x => x match` inside a match; `derives Codec`; `ConfiguredCodec`; `now + timeout`;
  `json"""…"""`; `EventStream.unit()`; a codec instance in a test; a JSON string in main code.
- **`mech-iron-invariants`** gains `iron.pure-primitive-id`: `object X extends RefinedSubtype[Long | Int | String,
  Pure]` in main code. Near misses: `RefinedSubtype[UUID, Pure]`, `RefinedSubtype[Long, Positive]`, test sources.

### Hard negatives for the v4 groups

Real use of v4 showed false blocks on code the gate allows. A `v5-hardneg` generator writes blocks that look like a
violation of a v4 group and are not, mixed with genuine positives so the boundary is learnt from both sides:

- `mech-scala-imperative`: the word `while` in a test name or string (`test("drops a request while one is in flight")`),
  `returnParam`, `variant`, `variance`; plain enums, parameterised enums (`enum Kind(val label: String)`), enums with
  methods; large new files that are clean; a `var` that sat in the file before while the edit changes other lines.
- `mech-iron-invariants`: `.assume` on a computed value (`Latitude.assume(rounded(lat))`, `Pos0Int.assume(index)`),
  `.assume` of a named constant in a test.
- `mech-scala-ascriptions`: return types on public, `override` and `given` members, `def apply(...): Either[...]`,
  case-class fields, expression ascriptions inside interpolations (`${n: Int}`), and a private ascription that was
  already in the before file.
- `mech-scala-syntax`: string interpolation braces, `s"${…}"` in tests, Scaladoc on fields of a `*Config` case class
  (allowed), and Scaladoc on a method (still a violation).
- `mech-effects`: `now: Instant` passed as a parameter, `clock.now` on an injected clock, a variable named `session`.

The labeller is still the gate. Write the block and let `label_mechanical.py` decide; a block you meant as a near
miss that the gate flags is still a good example, labelled as the gate says.
