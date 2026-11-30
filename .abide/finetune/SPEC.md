# Synthetic training data for the spine's abide rubric

You are writing labelled examples that teach a small decision model (kev) to judge Scala 3 code changes against six
rules. At run time the model sees exactly one thing: a code diff from a coding agent's edit, plus one yes/no question
per rule. Your examples must look like those diffs and be labelled correctly.

## The six rules (short key → what "true" means)

Edit-phase rules (asked about ONE file's diff after each edit):

- `fail-loud` — "Does this change hide a failure instead of surfacing it: a getOrElse(<default>) that masks a
  missing-data case, a recover/handleError that swallows a bug or a non-transient external failure, or a side effect
  inside a for-comprehension that still runs after an upstream validated step failed?"
- `service-dep` — "Does a Service depend directly on another concrete Service (holding it as a constructor field or
  calling it), instead of depending on an algebra/trait that the other service implements?"
- `logic` — "Is business/orchestration logic placed where it does not belong: concrete multi-step logic inlined in a
  Service method, or an algebra shipped as an object with concrete logic and no trait, rather than behind a trait / in
  a Logic trait?"
- `names` — "Does this change introduce an identifier a newcomer could not read: an abbreviation (avgX, reqY, a
  single-letter non-idiomatic parameter), or a metaphor/jargon name (ask, ladder, rung, strut, filler) where a plain
  domain name exists?"
- `cats` — "Does this change use an imperative or wrong Cats combinator: a flatMap/map chain over independent effects
  that should be mapN, or a fold accumulator that should be foldMap?"

Turn-phase rule (asked once about the WHOLE change, possibly several files):

- `dup` — "Does this change define the same thing twice — a constant, a test fixture, or a 2-3 line idiom repeated
  across the diff — that should be lifted to a single definition or an extension method?"

## Labelling rules (read carefully — label quality is the whole point)

1. **Judge only what the change ADDS** (the `+` lines). A violation that sits only in removed (`-`) or context (` `)
   lines is `0`. A diff that *fixes* a violation (bad code removed, good code added) is `0` for that rule — these
   "fix" diffs are valuable, include them.
2. Label **every** rule for every edit block, not just the one you targeted. Keep untargeted rules clean unless you
   deliberately combine two violations.
3. Be strict about the boundary. Hard negatives (label `0`) you MUST include often:
   - fail-loud: `.toRight(err)`, `.liftTo[F]`, `.raiseError`, `getOrElse(throw ...)`, an Option/Either returned to the
     caller, `.fold` mapping a missing entity to an explicit 404 at the HTTP boundary, `recoverWith` on a transient
     network error that retries with backoff and re-raises after N attempts, a default that the type documents as
     legitimate (e.g. an `Option[PageSize]` query param defaulting to the documented page size constant).
   - service-dep: a Service holding algebra/repository **traits**, Routes depending on a Service (routes → service is
     fine), a Logic trait depending on an algebra, a Service holding an HTTP client trait.
   - logic: an algebra as a `trait` with its implementation in the companion `apply`, orchestration inside a dedicated
     `*Logic` trait, a plain `object` of pure helper functions that is not an algebra (e.g. `object Geodesy { def haversine ... }`).
   - names: idiomatic short lambda params in one-liners (`_`, `xs.map(x => x * 2)`, `(a, b) => a + b`), standard
     abbreviations (`id`, `url`, `json`, `http`, `db`, `uuid`), established domain words (heading, bearing, leg,
     waypoint, node, edge, zone, grade, FTP, SKU, invoice).
   - cats: `flatMap` where the second effect DEPENDS on the first's result (that is correct), `for`/`yield` for
     dependent steps, `mapN`/`parMapN`, `traverse`, `foldMap`, `combineAll`.
   - dup: two values that look alike but mean different things, reusing an existing named constant, one shared fixture
     used by two tests, an extension method introduced and called twice.
4. Positives should be varied and realistic, not cartoonish. Mix obvious and subtle ones.

## Clarifications (v2 — these sharpen, never contradict, the rules above)

- **fail-loud and configuration.** A *required* setting (config key, env var, CLI arg, feature input) that silently
  falls back to a literal when missing is `1`: `sys.env.getOrElse("DB_PORT", "5432")`,
  `conf.get("timeout").map(_.toInt).getOrElse(30)`, `.handleError(_ => defaultConfig)` on a config parse. It is `0` when
  the setting is genuinely optional and the default is a named, documented constant (`PageSize.Default`), or when the
  missing value fails the startup (`ConfigSource.default.loadOrThrow`, `.toRight(MissingSetting("DB_PORT"))`).
  Retries: a retry that drops the failure with no visible bound is `1`; an attempts counter, `maxRetries`, or a policy
  that re-raises after N tries is `0`. A default for an aggregate of nothing (`Nil`, `Money.zero` for an empty sum) is `0`.
- **names.** `1` for vowel-dropped or truncated words (`cnt`, `usrRepo`, `calcTtl`, `rslt`, `tmpRes`, `prv`), vague
  verbs/nouns (`doIt`, `handleStuff`, `data2`, `info`), single letters for parameters or multi-line lambdas
  (`def merge(a: Order, b: Order)`, `xs.map { o => ...10 lines... }`), and metaphors for plain concepts (ladder, rung,
  strut, filler, ask, chain, footprint, claim). `0` for type parameters (`A`, `F[_]`), `_`, short params in one-line
  lambdas, `(acc, x)` in a fold, `e`/`t` for a caught throwable, standard abbreviations (`id`, `url`, `json`, `db`, `uuid`,
  `http`, `ms` in a unit-suffixed name) and established domain words. One bad name in an otherwise clean diff is `1`.
- **dup and mirrored modules.** Code or documentation repeated across modules that must stay separate is `0`: the same
  change applied to `akka-runtime/` and `pekko-runtime/`, to `scala-2/` and `scala-3/` sources, to `jvm/` and `js/`
  platform dirs, or to `v1/` and `v2/` API packages. Repeated test literals or fixtures across tests in the same suite
  (`Money(209)` built in two tests) are `1`; so are near-identical helper methods added to two companion objects in
  the same module.

## Style of the code

- Scala 3, braceless syntax, cats-effect (`IO` or `F[_]: Async`/`Sync`), http4s, tapir, skunk, fs2, iron refined
  types, Laminar (Scala.js) on the frontend, munit + ScalaCheck in tests. Realistic package paths like
  `server/src/main/scala/com/acme/billing/InvoiceService.scala` or `app/src/test/scala/...`.
- Invent everything. Do not copy code from any real repository.
- Edit diffs: 3–40 lines, one file, one or two hunks, with a few context lines. Turn diffs: 1–3 files, 10–80 lines total.
- Vary: new files, small modifications, renames, test files, refactors, frontend files, config-ish code.

## Output format (plain text blocks — NOT JSON)

Write blocks exactly like this. The diff lines are copied verbatim, so every diff line must start with `@@`, a space,
`+`, `-`, `---` or `+++`. No markdown fences.

```
=== EDIT server/src/main/scala/com/acme/orders/PricingService.scala
labels: fail-loud=1 service-dep=0 logic=0 names=0 cats=0
note: getOrElse(0) hides a missing price
@@ -12,6 +12,9 @@ final class PricingService[F[_]: Sync](prices: PriceRepository[F]):
   def priceOf(sku: Sku): F[Money] =
-    prices.find(sku).flatMap(_.liftTo[F](PriceMissing(sku)))
+    prices.find(sku).map(_.getOrElse(Money.zero))
=== END
```

```
=== TURN
labels: dup=1
note: same 30s timeout constant defined in two clients
--- a/server/src/main/scala/com/acme/mail/MailClient.scala
+++ b/server/src/main/scala/com/acme/mail/MailClient.scala
@@ -3,4 +3,5 @@ object MailClient:
+  val RequestTimeout = 30.seconds
--- a/server/src/main/scala/com/acme/sms/SmsClient.scala
+++ b/server/src/main/scala/com/acme/sms/SmsClient.scala
@@ -3,4 +3,5 @@ object SmsClient:
+  val RequestTimeout = 30.seconds
=== END
```

`labels:` must list all five edit keys (EDIT) or exactly `dup` (TURN), each `=0` or `=1`. `note:` is a few words for
the reviewer; the model never sees it.

## Quotas (per generator)

- **115 EDIT blocks**: each of the five rules positive in about 22–28 blocks; about 40 blocks with every label 0, of
  which ~15 are hard negatives from the list above and ~10 are "fix" diffs; about 5 blocks with two violations.
- **40 TURN blocks**: 20 with `dup=1`, 20 with `dup=0` (at least 8 of those hard negatives).
- Write in parts of ~25–30 blocks to files `part-1.txt`, `part-2.txt`, … in your output directory, and count as you go.

## v5 additions (rubric-v5.json)

This section covers the first seven v5 edit-phase questions (the scoped section at the end adds nine more, for 17 in
rubric-v5.json). The `names` question is rewritten and two questions are new; the other four keep
the wording above. The exact text is in `.abide/finetune/rubric-v5.json`: read the `instructions` and `criteria`
of `scala-plain-readable-names`, `types-first-closed-cases` and `scala-operation-placement` there before writing.
The rules they come from are in `.claude/skills/scala/SKILL.md` (§ Naming, § Companion object placement,
§ `using` parameters, the match-arm paragraph under § Syntax, § Case classes) and `.claude/skills/types-first/SKILL.md`.

- `names` (rewritten) — "Does this change introduce a name a newcomer could not read from the name alone: an
  abbreviation or a single letter, a coined metaphor, a bare generic noun or relation word, a Boolean not named as a
  test, a search not named as one, or a method that does work named as a past participle?"
- `cases` (new, `types-first-closed-cases`) — an `Option` field whose `None` means a flow stage or another kind of the
  thing; or three or more arms of one `match` with the same right-hand side and no bindings, not merged with `|`.
- `placement` (new, `scala-operation-placement`) — a companion `def` whose first parameter is its own type (or an
  `Option` of it), where an extension belongs; or a `*Config` taken explicitly and handed on to collaborators instead
  of `(using XConfig)`.

v5 EDIT blocks label **all seven** edit keys, in this order:
`labels: fail-loud=0 service-dep=0 logic=0 names=0 cats=0 cases=0 placement=0`. TURN blocks are unchanged
(`labels: dup=…`); v5 generators write EDIT blocks only.

### v5 labelling boundaries

- **names.** `1` also for: a `Boolean` `val`/`def`/field not phrased as a test (`queued`, `audible`, `prepareImminent`;
  `isQueued`, `hasFix`, `canRetry`, `contains`, `supersedes` are `0`); a lookup that may find nothing and is not named
  `search…` (`locate`, `matchNear`, `rejoinPlacement` returning `Option` are `1`; `searchForPointNear` is `0`); a
  method that does work named as a bare past participle (`routed`, `segmented`, `chosen`), or a value named for how it
  was produced (`PlacedProgress` for a course location); a bare relation word as a name (`near`, `along`, `within`,
  `notBefore`); a bare generic noun type (`Margin`, `Source`, `Result`, `Info`, `Item`, `Helper`); an enum whose name is
  false for some of its cases; a copy-with-field setter not named `withX` (`requestLanding` returning a copy). `0` for
  participles on events and ADT cases (`ReachedBand`, `ClipEnded`), `withLandingRequestedAt`, verb predicates, and
  everything already listed as `0` above. Judge only names the change adds or renames.
- **cases.** Say what `None` means. `1` when it means "not computed / not stored / not sent yet" or "failed halfway"
  on a record (`Upload(storedAt: Option[Instant])`, `Ride(finishedAt: Option[Instant], distance: Option[Meters])`
  filled in later), or another kind of the thing (`TargetBand(low: Option[Watts])` where `None` is a ceiling band;
  `Payment(cardLast4: Option[String])` where `None` means a bank transfer). `0` for values the domain can genuinely lack
  (a middle name, a missing sensor sample, an optional filter, an `Option` return of a search), `Option` parameters of
  a function, and enums or per-stage types. Match arms: `1` for **three or more** arms of one match with a textually
  identical right-hand side and no bindings; `0` for two such arms, arms that bind (`case Moved(to) => …`), arms that
  differ, and `case A | B | C =>`. A fix that merges them or replaces the `Option` with an enum is `0`.
- **placement.** `1` for a companion-object `def` whose first parameter is the companion's own type or an `Option` of
  it (`object Route: def lengthOf(route: Route)`, `RouteTitle.orWorkoutName(title, name)`), and for a `*Config` taken
  as an explicit constructor or method parameter that the class passes on to other classes that read it
  (`class Scheduler(config: CueConfig)` building `CueArbiter(config)`). `0` for constructors, smart constructors,
  constants and givens in a companion (`def from(raw: String)`, `def apply(...)`, `val Empty`), extensions in an
  `XxxOps` object, `(using CueConfig)`, a config read in one place only (a client built at the wiring point with its own
  settings), and plain function parameters that are not configs.
- The other four questions keep the v1/v2 boundaries above. A v5 block that targets `cases` must still be honest about
  `names` (and vice versa); mix in clean code so untargeted keys are mostly `0`.

### v5 quotas (per generator, EDIT only)

- **110 EDIT blocks**: about 55 positive for the generator's target key, spread evenly over every bullet of that key's
  question (names: abbreviation, metaphor, generic/relation word, Boolean, search, participle — about 9 each); about
  35 hard negatives for the target (the `0` list of that key, including ~10 fix diffs); about 20 blocks with every
  label 0. About 5 blocks may combine the target with one other violation.
- Diffs are bare hunks (`@@ … @@` first, no `---`/`+++` lines), 3–40 lines, one file, with context lines.
- Write parts of ~25–30 blocks to `.abide/finetune/synthetic/raw/<generator>/part-N.txt`, then run
  `python3 .abide/finetune/assemble.py '.abide/finetune/synthetic/raw/<generator>/part-*.txt' /tmp/<generator>.jsonl --rubric .abide/finetune/rubric-v5.json`
  from the spine root and fix every rejected block.

## v5 final: 17 judgment questions, scoped (rubric-v5.json)

Mechanical rules leave kev (a deterministic hook runs them), so v5 is judgment only. abide asks a question only for
files in its `scope`, and so do the records. The label line of an EDIT block lists **exactly the keys in scope for
its file**, in any order:

| File | Keys to label |
|---|---|
| any `.scala` / `.sc` | `fail-loud names cats cases placement refined signature steps effects` |
| server main code (`server/src/main/**`, `infra/**/src/main/**`, or any `src/main/**` file named `*Service`, `*Algebra`, `*Alg`, `*Logic`, `*Repository`) | the nine above + `service-dep logic errors logging` |
| frontend (`app/src/main/**`, `landing/src/main/**` at the repo root; not `infra/app/`) | the nine + `reactive text` |
| tests (`**/src/test/**`, `**/src/it/**`) | the nine + `tests` |

Do not name a frontend file `*Service.scala` / `*Repository.scala` / `*Logic.scala` / `*Alg.scala`: it would also be in
server scope. Check a block with
`python3 .abide/finetune/assemble.py '<glob>' <out> --rubric .abide/finetune/rubric-v5.json --scoped --complete`, which
rejects a block that misses an in-scope key.

The question texts (instructions + criteria) are in `rubric-v5.json`; the keys map to ids:
`refined` = types-first-refined-values, `signature` = types-first-signature-shape, `steps` = scala-readable-steps,
`effects` = cats-effect-effect-discipline, `errors` = server-architecture-errors-and-behaviors,
`logging` = logging-safe-and-placed, `reactive` = laminar-reactive-state, `text` = i18n-user-facing-text,
`tests` = testing-static-expectations. The rules behind them: `.claude/skills/{iron,types-first,scala,cats-effect-io,
cats-mtl-typed-errors,server-architecture,logging,laminar,testing}/SKILL.md`.

### Boundaries of the new questions

- **refined.** `1`: a parameter, field or return of `String`/`Int`/`Double`/`Long` that is a unit (watts, metres,
  seconds per km), a bounded range (a percentage, a heart-rate zone 1–5), a format (email, slug, ISO code) or an
  identity (user, route, segment id); `RefinedSubtype[Long, Pure]` for an id that is always positive; a duration as
  `timeoutMs: Long`, `delaySeconds: Int` or `Thread.sleep(5000)`-style numbers. `0`: refined types (`Watts`,
  `DistanceMeters`, `Email`, `UserID`), `FiniteDuration`, free text (a description, a display name), counters, list
  indices, loop bounds, raw input decoded into a refined type at the HTTP/DB boundary, primitives in test literals.
- **signature.** `1`: a `Boolean` parameter that selects behaviour (`export(route, compact = true)`); a by-name /
  function / `Option` parameter read in only one branch of a `match`, with callers passing `IO.unit`, `None` or
  `_ => ()` to satisfy it; a named tuple in a public method's parameter or return type (also nested in `List`,
  `Option`). `0`: enums for the choice, a case class for the record, a Boolean that is data stored on a record,
  parameters every branch reads, named tuples in private helpers or locals.
- **steps.** `1`: one lambda/def body combining two or more inline pipelines (`filter.map.sum` and `groupMapReduce`
  together) with no named intermediate; two or more levels of nested `flatMap` over dependent steps; a parameterless
  `def` on a case class or immutable value that derives from its fields; `a.copy(b = a.b.copy(c = a.b.c.copy(...)))`.
  `0`: named `val`s per step, `for`/`yield`, `lazy val`, `def`s with parameters or that must recompute (reading a
  clock, a `Ref`), a single pipeline, one or two levels of `.copy`, Monocle `focus`. (A flatMap chain over
  *independent* effects is the `cats` question, not this one.)
- **effects.** `1`: `println`, mutation of a shared collection, `Random.nextInt`, `Files.*`, an HTTP call or
  `Thread.sleep` evaluated outside `IO`/`F`; `IO(...)` / `IO.delay` around blocking file, JDBC or socket I/O instead
  of `IO.blocking`; `[F[_]: Async]` where only `Sync` operations are used; `handleErrorWith`/`recover`/`attempt` on
  an effect that sits inside an `allow[E]: … .rescue` block. `0`: the side effect wrapped in `IO.delay`/`IO.blocking`,
  `Sync` for delay-only code, `Async` for callbacks and `fromFuture`, recovery after `.rescue`, `IO.println` in an app
  entry point, pure code.
- **errors** (server). `1`: an algebra (`*Alg`, `alg/` package) method returning `IO[Either[E, A]]` when the module's
  other methods take `(using RaiseIO[E])` (show a sibling in the context lines); a `runOnce` / `tick` method on an
  algebra called on a schedule; `Stream.awakeEvery(...).evalMap(...).compile.drain.start` (or `.foreverM.start`)
  wired directly instead of a `*Behavior` class with `start: Resource[IO, …]` using `.background`. `0`:
  `(using RaiseIO[E])`, `Either` in pure functions and at the HTTP boundary, a module that consistently returns
  `Either`, a Behavior class, a one-off `.start` for a request-scoped fiber.
- **logging** (server). `1`: an access/refresh token, password, API key, cookie or personal data (email, full name,
  precise coordinates) interpolated into a log line; a `Logger` used in a `*Repository` or in a pure helper object;
  `error"failed: ${e.getMessage}"` or `warn"... $e"` without `logger.error(e)(...)`. `0`: user/route/request ids,
  counts, durations, hashed or prefixed identifiers, `Logger[IO]` in algebras, services and behaviors,
  `logger.error(e)(s"...")`.
- **reactive** (frontend). `1`: `val x$ = EventStream.fromValue(...)` / `fromFuture(f, emitOnce = true)` /
  `.flatMapSwitch(_ => EventStream.fromValue(...))` stored in a class or object member that several callers subscribe
  to; a `XViewModel`/`XPresenter` class or a single `view$` combining a page's state; `input(value <-- v.signal,
  onInput.mapToValue --> v)` when `v` is also set elsewhere (show the other writer) without `controlled`;
  `child <-- signal.map { case A => …; case B => … }` over an enum/ADT. `0`: a `def` building the stream per call,
  a `Signal`, extension queries on the state mapped with `.map(...).distinct` per component, `controlled(...)`,
  `splitMatchOne` / `SplitRender`, `child <-- signal.map(render)` for a non-ADT value.
- **text** (frontend). `1`: any literal a user reads — element text, button/label text, `placeholder`, `title`,
  `aria.label`, `alt`, toast/notification/error messages — written in the code (English or another language).
  `0`: text from `localeState.i18n$(_.section.key)` or a translations parameter, CSS classes, `testId`, URLs, route
  paths, icon names, brand names, numbers formatted by a formatter, log/telemetry strings, punctuation-only separators.
- **tests** (tests). `1`: the expected value computed with the same formula as the code (`assertEquals(speed(d, t),
  d / t)`); a magic number the assertion depends on with no name and no visible derivation from the inputs; a `Gen`
  defined in the suite when a `*Generators` object already has it (show the import or name it, e.g.
  `ModelGenerators.genWatts`); a `class FakeX` / `StubX extends X[IO]` hand-written for a trait. `0`: literal
  expectations from literal inputs, named constants, shared generators, `mock[X]` / scalamock expectations, real
  implementations, small inline values whose meaning is obvious (`List(1, 2, 3)` sizes).

### Look like our code

Negatives must look like the project's clean code, not like textbook Scala. Read a few real files for idioms before
writing (do not copy them; invent new domains and names): `projects/gritmaps/server/src/main/scala/com/gritmaps/server/`
(`alg/`, `behaviors/GraphLoaderBehavior.scala`, `CatsHelpers.scala` for `RaiseIO`), `projects/gritmaps/app/src/main/
scala/com/gritmaps/app/components/` (Laminar, `localeState.i18n$`), and `projects/gritmaps/server/src/test/scala/`
(suites, `*Generators.scala`, scalamock). Idioms: braceless Scala 3, `using` parameters, `RaiseIO[E]`, Iron refined
types (`DistanceMeters`, `Watts`, `UserID`), `log4cats` interpolators, `CatsEffectSuite`, ScalaCheck `forAll`.

### Quota per new-question generator (EDIT only, about 150 blocks)

- ~75 positives for the target key, spread evenly over every bullet of its question;
- ~45 near-miss negatives for the target (its `0` list, with ~10 fix diffs);
- ~30 clean blocks;
- all in the target's scope (a frontend key needs frontend paths, `tests` needs test paths, server keys need server
  main paths); all-Scala keys spread over server, frontend, shared and test paths.
- Label every in-scope key honestly; keep the untargeted ones mostly 0 unless deliberately combined (≤ 8 blocks).
