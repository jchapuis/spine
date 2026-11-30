case class DeviceMessage(status: Status):
  def isQueued: Boolean = status === Status.Queued
  def supersedes(other: DeviceMessage): Boolean = status > other.status
  def nonEmpty: Boolean = status.nonEmpty
  def contains(other: DeviceMessage): Boolean = status === other.status
