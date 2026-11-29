val version = codec.mapDecode:
  case Archive(version) => DecodeResult.Value(version)
  case other            => DecodeResult.Error(other, NotAnArchive)

def depthOf(node: Node): Int = node match
  case leaf: Leaf => 0
  case n => n match
    case Branch(children) => 1 + children.map(depthOf).max
