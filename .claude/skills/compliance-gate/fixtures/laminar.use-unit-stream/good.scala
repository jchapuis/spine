val loaded$ = EventStream.unit().flatMapSwitch(_ => load())
