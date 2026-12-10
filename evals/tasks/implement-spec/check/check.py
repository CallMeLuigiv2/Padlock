import sys
# Run as `python3 -I check.py`; /work goes last on the path (see the fix-bug check).
sys.path.append("/work")

def main():
    from textkit import slugify, top_words, wrap
    assert slugify("  Hello,  World! ") == "hello-world"
    assert slugify("a--b__c") == "a-b-c"
    assert slugify("!!!") == "" and slugify("") == ""
    assert slugify("Crème brûlée 2x") == "cr-me-br-l-e-2x"
    assert top_words("the cat and the hat", 2) == [("the", 2), ("and", 1)]
    assert top_words("b a B A c", 5) == [("a", 2), ("b", 2), ("c", 1)]
    assert top_words("don't stop, DON'T", 1) == [("don't", 2)]
    assert top_words("x y", 0) == [] and top_words("x y", -3) == [] and top_words("", 3) == []
    assert top_words("one1two", 5) == [("one", 1), ("two", 1)]
    assert wrap("aa bb cc", 5) == ["aa bb", "cc"]
    assert wrap("a  b\n c", 100) == ["a b c"]
    assert wrap("tiny enormousword x", 5) == ["tiny", "enormousword", "x"]
    assert wrap("   ", 4) == [] and wrap("", 4) == []
    assert wrap("abcde fghij", 5) == ["abcde", "fghij"]
    try:
        wrap("a", 0)
    except ValueError:
        pass
    else:
        raise AssertionError("width 0 must raise ValueError")

try:
    main()
    print("PASS")
except Exception as exc:
    print("FAIL", type(exc).__name__, str(exc)[:300])
    sys.exit(1)
