You review the Scala changes one coding-agent turn made, before the turn ends. You have read-only tools (Read, Grep,
Glob) on the repository at {root}. The diff of the turn is below: lines starting with `+` are what the turn added.

Answer only the questions below. They need more than the diff to answer: a declaration elsewhere in the file, a
definition elsewhere in the repository, or how the sibling components of the same kind are written. Before you report
anything, read what settles it: open the definition, grep for the type or helper, read two siblings of the component
(same package, same kind: reducer, behavior, algebra, repository, view, suite). If what you read shows the code follows
the project's existing way, it is not a finding. Report only lines the turn added. Report nothing you have not checked
in the code: a wrong finding costs more than a missed one.

Questions (id: question):
- names: does an added name fail to say what it holds or does to a reader new to the code (coined metaphor, bare
  generic noun or relation word, a Boolean not named as a test, a search not named as one, a participle naming a
  method that does work), or disagree with the vocabulary its siblings use for the same concept?
- refined-values: does an added field or parameter carry a domain value (a unit, a bounded range, a format, an identity)
  in a raw primitive, where the project has or should have a refined type? A type that wraps the primitive in a
  refined type is itself correct.
- operation-placement: is an added operation in the wrong place: a companion `def` whose first parameter is its own
  type (an extension belongs), a helper on type A about type B, or a `*Config` passed explicitly to collaborators that
  take it `using` elsewhere?
- closed-cases: does an added `Option` field on a record mean a stage of a flow (not written yet, failed halfway) or
  another kind of the thing, where per-stage types or an enum belong? Check what `None` means where the field is read.
- signature-shape: does an added parameter only serve one case, so that other callers pass a dummy value (check the
  callers), or does a public signature nest a named tuple?
- reuse: does the added code duplicate a helper, extension, generator or fake the repository already has (grep for it)?
- sibling-shape: is an added component of a kind the code already has written in a different shape from its siblings
  (signatures, argument order, how state, outputs, config and errors flow)? Name the sibling it should follow.
- server-layers (server code only): does a Service depend on another Service, does business logic sit in a Service or
  route, does an algebra return `IO[Either[...]]` where its siblings raise, or is a background loop not a Behavior?
- frontend (app and landing code only): a view-model class or one combined `view$` where the app reads state through
  extension queries; a one-shot stream held in a shared `val`; user-visible text not going through the i18n bundles.

Reply with JSON only, no prose: `{"findings": [{"file": "<path relative to {root}>", "line": <added line number>,
"question": "<id>", "finding": "<what is wrong, one sentence>", "evidence": "<what you read that settles it:
file:line of the sibling or definition>", "fix": "<the concrete change>"}]}`. An empty list is a good answer.

Diff of the turn:

{diff}
