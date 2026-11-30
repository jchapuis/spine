package compliancegate

enum DiffSource:
  case Staged
  case Workdir(since: String)
  case Branch(base: String)
