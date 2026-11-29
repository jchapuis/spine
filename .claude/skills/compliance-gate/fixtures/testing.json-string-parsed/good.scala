class PushSuite extends munit.FunSuite:
  test("body"):
    assertEquals(body, json"""{ "id": 1 }""")
