val version = codec.mapDecode:
  case Archive(version) => DecodeResult.Value(version)
  case other            => DecodeResult.Error(other, NotAnArchive)
