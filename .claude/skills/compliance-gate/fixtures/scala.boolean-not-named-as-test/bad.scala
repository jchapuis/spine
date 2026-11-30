case class DeviceMessage(status: Status):
  def queued: Boolean = status === Status.Queued
