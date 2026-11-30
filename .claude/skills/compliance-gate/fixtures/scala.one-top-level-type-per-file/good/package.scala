package compliancegate

package object fixtures:
  type Latitude = Double
  type Longitude = Double
  case class GeoPoint(latitude: Latitude, longitude: Longitude)
