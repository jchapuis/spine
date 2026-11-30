def isRename(before: NonBlankString, after: NonBlankString): Boolean = before =!= after
val ordering = summon[Order[Distance]].toOrdering
