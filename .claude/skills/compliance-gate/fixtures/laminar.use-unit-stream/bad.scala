val loaded$ = EventStream.fromValue(()).flatMapSwitch(_ => load())
