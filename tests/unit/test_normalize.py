from jobradar.normalize import content_hash, dedupe_key, fold, html_to_text, normalize_company


def test_html_to_text_keeps_paragraphs_and_marks_list_items() -> None:
    html = "<p>We need <b>Python</b> &amp; SQL.</p><ul><li>3+ years</li><li>Spark</li></ul>"
    assert html_to_text(html) == "We need Python & SQL.\n\n- 3+ years\n- Spark"


def test_html_to_text_drops_scripts_styles_and_extra_whitespace() -> None:
    html = "<div>  Remote\u00a0 role </div><script>track()</script><style>p{}</style><br/>LATAM"
    assert html_to_text(html) == "Remote role\n\nLATAM"


def test_html_to_text_of_empty_or_plain_input() -> None:
    assert html_to_text("") == ""
    assert html_to_text("   ") == ""
    assert html_to_text("plain text") == "plain text"


def test_fold_strips_accents_case_and_punctuation_but_keeps_language_symbols() -> None:
    assert (
        fold("Engenheiro de Confiabilidade — São Paulo") == "engenheiro de confiabilidade sao paulo"
    )
    assert fold("C++ / C# / .NET") == "c++ c# net"


def test_normalize_company_drops_legal_suffixes() -> None:
    assert normalize_company("Acme, Inc.") == "acme"
    assert normalize_company("Acme GmbH") == "acme"
    assert normalize_company("ACME") == "acme"


def test_dedupe_key_matches_the_same_posting_across_sources() -> None:
    assert dedupe_key("Senior Data Engineer", "Acme, Inc.") == dedupe_key(
        "senior data engineer ", "ACME LLC"
    )
    assert dedupe_key("Senior Data Engineer", "Acme") != dedupe_key("Data Engineer", "Acme")


def test_content_hash_ignores_case_and_whitespace_but_not_wording() -> None:
    base = content_hash("Data Engineer", "Acme", "Python and SQL")
    assert base == content_hash("data engineer", "Acme Inc", "python   and\nSQL")
    assert base != content_hash("Data Engineer", "Acme", "Python and Spark")


def test_content_hash_changes_with_the_hiring_region_or_salary() -> None:
    base = content_hash("Data Engineer", "Acme", "Python", "Worldwide", "USD 100,000")
    assert base == content_hash("Data Engineer", "Acme", "Python", "worldwide", "usd 100,000")
    assert base != content_hash("Data Engineer", "Acme", "Python", "US Only", "USD 100,000")
    assert base != content_hash("Data Engineer", "Acme", "Python", "Worldwide", "USD 90,000")


def test_list_items_wrapping_paragraphs_keep_their_bullet() -> None:
    html = "<ul><li><p>Develop IAM features</p></li><li>Python</li></ul>"
    assert html_to_text(html) == "- Develop IAM features\n\n- Python"


def test_html_headings_end_with_a_colon_once() -> None:
    html = "<h3>Requirements:</h3><p>Python</p><h2>Industry</h2><p>Energy</p><h3>Why us?</h3>"
    assert html_to_text(html) == "Requirements:\n\nPython\n\nIndustry:\n\nEnergy\n\nWhy us?"
