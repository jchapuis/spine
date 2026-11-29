package fixtures

sealed trait Shape

case class Circle(radius: Double) extends Shape

case object Empty extends Shape
