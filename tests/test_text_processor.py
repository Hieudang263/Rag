from app.services.text_processor import clean_extracted_text


def test_clean_extracted_text_basic():
    assert clean_extracted_text("") == ""
    assert clean_extracted_text(None) == ""
    assert clean_extracted_text("   hello   ") == "hello"


def test_clean_extracted_text_single_newlines():
    text = "Line 1\nLine 2\nLine 3"
    expected = "Line 1 Line 2 Line 3"
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_multiple_newlines():
    text = "Para 1\n\nPara 2\n\n\nPara 3"
    expected = "Para 1\n\nPara 2\n\nPara 3"
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_tabs_and_spaces():
    text = "Word 1\tWord 2    Word 3"
    expected = "Word 1 Word 2 Word 3"
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_punctuation():
    text = "Hello , world ! This is a test \n;\n  what do you think ?"
    expected = "Hello, world! This is a test; what do you think?"
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_complex():
    text = (
        "updates\n,\n \nand\n \noperability\n \nfeatures\n \n"
        "(healthchecks,\n \nreadiness,\n  \nmetrics,\n \nstructured\n \nlogs)."
    )
    expected = (
        "updates, and operability features "
        "(healthchecks, readiness, metrics, structured logs)."
    )
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_with_paragraph_breaks():
    text = (
        "Heading 1\n\nThis is a paragraph with\na single newline.\n\n"
        "And here is another\nparagraph."
    )
    expected = (
        "Heading 1\n\nThis is a paragraph with a single newline.\n\n"
        "And here is another paragraph."
    )
    assert clean_extracted_text(text) == expected


def test_clean_extracted_text_vietnamese_dekerning():
    text = (
        "th ợ đóng đai thùng Kh ổng Dung xuất thân từ giảng vi ên đại học, "
        "nổi tiếng l à h ọc rộng t ài cao và đ ức trọng."
    )
    expected = (
        "thợ đóng đai thùng Khổng Dung xuất thân từ giảng viên đại học, "
        "nổi tiếng là học rộng tài cao và đức trọng."
    )
    assert clean_extracted_text(text) == expected
