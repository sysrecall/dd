from dd.gate import LedgerRow, extract_claims, gate

H = "a" * 64


def _ledger():
    return [
        LedgerRow("L1", "quote", "without demarcated content boundaries", "u", H, "verified"),
        LedgerRow("L2", "number", "5.9", "u", H, "verified"),
    ]


def test_verified_quote_publishes():
    draft = 'Okta passes logs "without demarcated content boundaries".'
    assert gate(draft, _ledger(), H).published


def test_fabricated_quote_blocked():
    draft = 'Okta says "exploitation is likely within 30 days".'
    assert not gate(draft, _ledger(), H).published


def test_near_miss_quote_blocked():
    draft = 'Okta says "without clear content boundaries".'
    assert not gate(draft, _ledger(), H).published


def test_number_needs_ledger():
    assert gate("Base score: 5.9.", _ledger(), H).published
    assert not gate("Base score: 7.4.", _ledger(), H).published


def test_citation_marker_is_not_a_number():
    draft = 'Okta passes logs "without demarcated content boundaries" [4].'
    assert gate(draft, _ledger(), H).published


def test_unverified_row_does_not_support_a_claim():
    ledger = [LedgerRow("L1", "number", "5.9", "u", H, "unverified", "not in source")]
    assert not gate("Base score: 5.9.", ledger, H).published


def test_hash_mismatch_blocks():
    assert not gate("Base score: 5.9.", _ledger(), "b" * 64).published


def test_unverified_allowed_only_in_caveat():
    ledger = _ledger() + [LedgerRow("L3", "number", "30 days", "u", H, "unverified", "absent")]
    assert not gate("It will be exploited in 30 days.", ledger, H).published
    draft = (
        'Okta passes logs "without demarcated content boundaries".\n\n'
        "## WHAT WE COULDN'T VERIFY\n"
        "Whether 30 days is a realistic window.\n"
    )
    assert gate(draft, ledger, H).published


def test_caveat_cannot_invent():
    draft = (
        'Okta passes logs "without demarcated content boundaries".\n\n'
        "## WHAT WE COULDN'T VERIFY\n"
        "Whether 999 tenants were hit.\n"
    )
    assert not gate(draft, _ledger(), H).published


def test_extract_claims_finds_both_kinds():
    claims = extract_claims('He said "hello world" on 5.9 [1].')
    assert ("quote", "hello world") in claims
    assert ("number", "5.9") in claims
    assert ("number", "1") not in claims
