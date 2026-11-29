class PushSuite extends munit.FunSuite:
  test("body"):
    assertEquals(body, parse("""{ "id": 1 }""").toOption.get)
