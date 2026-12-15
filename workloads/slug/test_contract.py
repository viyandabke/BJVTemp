from slug import slugify


def test_slugify_basic_text() -> None:
    assert slugify("Hello, World!") == "hello-world"


def test_slugify_output_is_ascii() -> None:
    assert slugify("Crème brûlée").isascii()
