case class DeviceMessage(status: Status):
  def isQueued: Boolean = status === Status.Queued
  def supersedes(other: DeviceMessage): Boolean = status > other.status
