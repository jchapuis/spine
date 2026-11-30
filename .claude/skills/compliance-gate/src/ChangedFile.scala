package compliancegate

case class ChangedFile(path: os.RelPath, status: FileStatus):
  def isScala: Boolean = path.toString.endsWith(".scala") || path.toString.endsWith(".sc")
  def isPython: Boolean = path.toString.endsWith(".py")
  def isCode: Boolean = isScala || isPython
