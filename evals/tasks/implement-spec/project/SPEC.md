# textkit

Implement these in `textkit.py`. Standard library only.

## slugify(text: str) -> str
- Lower-case the text.
- Every run of characters that are not ASCII letters or digits becomes ONE hyphen.
- No hyphen at the start or the end.
- An input with no letters or digits gives the empty string.
- Example: `slugify("  Hello,  World! ")` is `"hello-world"`.

## top_words(text: str, n: int) -> list[tuple[str, int]]
- A word is a run of ASCII letters and apostrophes; compare words in lower case.
- Return the `n` most frequent words with their counts, most frequent first.
- Words with the same count are ordered alphabetically.
- `n` larger than the number of distinct words returns all of them. `n <= 0` returns `[]`.
- Example: `top_words("the cat and the hat", 2)` is `[("the", 2), ("and", 1)]`.

## wrap(text: str, width: int) -> list[str]
- Split the text on whitespace into words and pack them into lines of at most `width` characters, words separated by one space.
- A word longer than `width` goes on a line of its own, unbroken.
- Empty or whitespace-only text returns `[]`.
- `width < 1` raises `ValueError`.
- Example: `wrap("aa bb cc", 5)` is `["aa bb", "cc"]`.
