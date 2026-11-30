given Decoder[Offer] = Decoder.instance(cursor => cursor.get[String]("bundle_url").map(Offer(_)))
