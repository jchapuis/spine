package compliancegate

case class DiffSelection(hook: Option[String], diff: Option[String], base: Option[String], onlyFiles: Option[Set[os.RelPath]]):
  def covers(file: ChangedFile): Boolean = onlyFiles.forall(_.contains(file.path))
