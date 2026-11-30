object Service:
  def render(name: String): String =
    val title = name.toUpperCase
    val width = title.length
    def banner(text: String) = s"== $text =="
    banner(title) + s" ($width)"

extension (text: String)
  def shout: String =
    def exclaim(value: String) = s"$value!"
    exclaim(text.toUpperCase)
  def whisper: String = text.toLowerCase

object Countdown:
  def from(start: Int): List[Int] =
    @annotation.tailrec
    def loop(current: Int, counted: List[Int]): List[Int] =
      if current < 0 then counted.reverse else loop(current - 1, current :: counted)
    loop(start, Nil)
