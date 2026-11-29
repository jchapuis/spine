package compliancegate

case class GateOptions(
    roots: GateRoots,
    selection: DiffSelection,
    skills: Option[String],
    json: Boolean,
    runScalafmt: Boolean,
    runScalafix: Boolean,
    selfTest: Boolean
)
