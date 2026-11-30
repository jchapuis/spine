def isRename(before: NonBlankString, after: NonBlankString): Boolean = Eq[String].neqv(before, after)
def isSame(a: Option[Int], b: Option[Int]): Boolean = Eq[Option[Int]].eqv(a, b)
