trait DirectRouteHome:
  def routeToFinish(position: GeoPoint, finish: GeoPoint)(using RoutingProfile): IO[Option[DirectRoute]]
trait Feeds:
  def open(path: Path): IO[Handle]
  def feed(sample: Sample): IO[Unit]
