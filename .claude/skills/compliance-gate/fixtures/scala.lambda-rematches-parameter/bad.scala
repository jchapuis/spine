val version = codec.mapDecode(name => name match
  case Archive(version) => DecodeResult.Value(version)
  case other            => DecodeResult.Error(other, NotAnArchive))
