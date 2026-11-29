def isRename(before: NonBlankString, after: NonBlankString): Boolean = Eq[String].neqv(before, after)
