"""Price detection must fail towards "this may cost money", never towards "free"."""

import pytest

import make_fixtures
from myclub_mcp.parse import parse_event_details


def priced(extra, status_html=""):
    block = make_fixtures.event(1, 1796133600, "ti 1.12.", "16:00 - 18:00", "Treenit", "Ryhmä", "Sali",
                                make_fixtures.amount(3), make_fixtures.rsvp(1), status_html, extra)
    (event,) = parse_event_details(block)
    return event.priced, event.price_text


INVOICE_ZERO = '<div class="invoice"><div class="list-group-item">Maksu <div>0,00  €</div></div></div>'


def test_no_money_mentioned_anywhere_is_free():
    assert priced("") == (False, None)


def test_price_block_as_seen_on_the_live_site():
    assert priced(make_fixtures.price('<span>Kurssi</span><span class="price-span-shrink">75,00  €</span>')) == (
        True, "75,00 €")


def test_price_is_found_even_if_the_block_is_renamed():
    assert priced('<div class="some-new-name"><h5>Hintatiedot</h5><span>75,00 €</span></div>') == (True, "75,00 €")


@pytest.mark.parametrize(
    "text,shown",
    [("75 €", "75 €"), ("75.00 €", "75.00 €"), ("75,00 EUR", "75,00 €"), ("1 250,00 €", "1250,00 €"), ("€ 75", None)],
)
def test_other_ways_of_writing_an_amount(text, shown):
    result = priced(f"<div><span>Hinta</span> <span>{text}</span></div>")
    if shown is None:
        assert result == (None, None)  # money is mentioned but not understood: may be billed
    else:
        assert result == (True, shown)


def test_a_zero_next_to_a_real_price_is_still_a_price():
    assert priced(INVOICE_ZERO + '<div>Hinta <span>75 €</span></div>') == (True, "75 €")


def test_only_zero_amounts_is_free():
    assert priced(INVOICE_ZERO + make_fixtures.price("<span>Maksuton</span><span>0,00 €</span>")) == (False, None)


def test_price_heading_without_an_amount_is_unknown():
    assert priced(make_fixtures.price("<span>Hinta sovitaan erikseen</span>")) == (None, None)


def test_price_heading_alone_anywhere_is_unknown():
    assert priced("<div><h5>Hintatiedot</h5></div>") == (None, None)


def test_an_unreadable_amount_next_to_a_zero_is_unknown_not_free():
    assert priced(INVOICE_ZERO + "<div>Hinta: sata €</div>") == (None, None)


def test_euro_sign_in_the_event_name_counts_as_money_mentioned():
    block = make_fixtures.event(1, 1796133600, "ti 1.12.", "16:00", "Leiri (maksu 20 €)", "Ryhmä", "Sali",
                                make_fixtures.amount(3), make_fixtures.rsvp(1))
    (event,) = parse_event_details(block)
    assert event.priced is True
    assert event.price_text == "20 €"
