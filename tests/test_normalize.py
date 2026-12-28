from app.normalize import (
    canonical_invoice_no,
    invoice_token,
    is_fee_like,
    name_similarity,
    name_tokens,
    norm_ref,
)


def test_norm_ref_collapses_punctuation():
    assert norm_ref("PMT/INV-1042 dep.") == "PMT INV 1042 DEP"


def test_norm_ref_handles_none():
    assert norm_ref(None) == ""


def test_invoice_token_finds_number_in_free_text():
    assert invoice_token("PYMT for inv 1042 thank you") == "INV-1042"


def test_invoice_token_none_when_absent():
    assert invoice_token("cash deposit") is None


def test_canonical_invoice_no_accepts_three_formats():
    assert canonical_invoice_no("INV1042") == canonical_invoice_no("inv-1042") == "INV-1042"


def test_name_tokens_drop_legal_suffixes():
    assert name_tokens("Nile Trading Co.") == {"nile", "trading"}


def test_name_similarity_rewards_shared_words():
    assert name_similarity("Nile Trading Co.", "Nile Trading") > 0.6
    assert name_similarity("Nile Trading", "Delta Print Works") == 0.0


def test_name_similarity_empty_is_zero():
    assert name_similarity("", "Delta") == 0.0


def test_is_fee_like_recognises_charges():
    assert is_fee_like("MONTHLY ACCOUNT FEE")
    assert is_fee_like("service charge")
    assert not is_fee_like("TRANSFER FROM NILE TRADING")
