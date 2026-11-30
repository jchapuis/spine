package compliancegate

import scala.util.Try

case class DiffSelection(hook: Option[String], diff: Option[String], base: Option[String], files: Option[Set[os.RelPath]]):
  def covers(file: ChangedFile): Boolean = files.forall(_.contains(file.path))

object DiffSelection:
  def parseFiles(raw: String): Either[GateError, Set[os.RelPath]] =
    val paths = raw.split(",").map(_.trim).filter(_.nonEmpty).toList.map: name =>
      Try(os.RelPath(name)).toOption.filter(_.ups == 0)
    Option.when(paths.nonEmpty && paths.forall(_.isDefined))(paths.flatten.toSet).toRight(GateError.InvalidFilesOption(raw))
