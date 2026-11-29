package compliancegate.fixtures

import io.github.iltotore.iron.*
import io.github.iltotore.iron.constraint.collection.MaxLength
import io.github.iltotore.iron.constraint.string.Match

type DigitStringMaxLength = 12

type DigitStringFormat = Match["^[0-9]+$"] DescribedAs "Must be digits"

type DigitString = DigitString.T

object DigitString extends RefinedSubtype[String, DigitStringFormat & MaxLength[DigitStringMaxLength]]:
  val zero: DigitString = DigitString("0")
