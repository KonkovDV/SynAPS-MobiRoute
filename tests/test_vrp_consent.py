"""Discounts for moving a promise: the best offers, the order of the calls, what answers teach."""

from __future__ import annotations

import itertools
import math
import random

import pytest

from mobiroute.vrp.consent import SURE, Answer, Consent


def gain(c: Consent, worth: float, minutes: list[float], discounts: list[float]) -> float:
    """Expected gain of these discounts before the calls, written out once more."""
    chance = math.prod(
        1.0 - math.exp(-x / c.wants(m)) for x, m in zip(discounts, minutes, strict=True)
    )
    return (worth - sum(discounts)) * chance


def deals(count: int) -> list[tuple[Consent, float, list[float]]]:
    rng = random.Random(7)
    return [
        (
            Consent(rng.uniform(0, 200), rng.uniform(1, 200), rng.uniform(0, 30)),
            rng.uniform(1, 8000),
            [rng.uniform(-240, 240) for _ in range(rng.randint(1, 6))],
        )
        for _ in range(count)
    ]


def test_no_other_discounts_bring_more() -> None:
    rng = random.Random(1)
    for c, worth, minutes in deals(60):
        offer = c.offer(worth, minutes)
        assert offer.keeps + sum(offer.discounts) == pytest.approx(worth)
        best = gain(c, worth, minutes, list(offer.discounts))
        assert best == pytest.approx(offer.keeps * offer.chance)
        most = [-c.wants(m) * math.log(1.0 - SURE) for m in minutes]
        for _ in range(100):
            other = [
                min(top, max(0.0, x * rng.uniform(0.5, 1.5)))
                for x, top in zip(offer.discounts, most, strict=True)
            ]
            assert gain(c, worth, minutes, other) <= best + 1e-9
            other = [min(top, rng.uniform(0, worth / len(minutes))) for top in most]
            assert gain(c, worth, minutes, other) <= best + 1e-9


def test_no_stake_buys_the_last_percent_of_certainty() -> None:
    c = Consent(per_ask=100.0, per_hour=0.0)
    for worth in (1e4, 1e9):
        offer = c.offer(worth, [30.0, 30.0])
        assert offer.chances == pytest.approx((SURE, SURE))
        assert offer.discounts[0] == pytest.approx(299.57, abs=0.01)


def test_rounded_offers_say_what_they_are_worth() -> None:
    for c, worth, minutes in deals(60):
        exact, offer = c.offer(worth, minutes), c.offer(worth, minutes, tick=10.0)
        for x, y in zip(offer.discounts, exact.discounts, strict=True):
            assert x % 10.0 == 0.0 and (x <= y < x + 10.0 or (y < x == 10.0))
        assert offer.keeps + sum(offer.discounts) == pytest.approx(worth)
        # Without the calls, which cost the same either way in the same order.
        fewer = gain(c, worth, minutes, list(offer.discounts))
        assert fewer == pytest.approx(offer.keeps * offer.chance)
        assert fewer <= exact.keeps * exact.chance + 1e-9


def test_offers_stay_the_best_ones_as_customers_agree() -> None:
    for c, worth, minutes in deals(60):
        offer = c.offer(worth, minutes)
        rest = c.offer(worth - offer.discounts[0], minutes[1:])
        assert rest.discounts == pytest.approx(offer.discounts[1:], abs=1e-6)
        assert rest.keeps == pytest.approx(offer.keeps, abs=1e-6)


def test_the_least_likely_customer_is_asked_first() -> None:
    def calls(order: tuple[int, ...], chances: tuple[float, ...]) -> float:
        asked, total = 1.0, 0.0
        for k in order:
            total += asked
            asked *= chances[k]
        return total

    for c, worth, minutes in deals(40):
        offer = c.offer(worth, minutes)
        fewest = min(calls(o, offer.chances) for o in itertools.permutations(range(len(minutes))))
        assert calls(offer.order, offer.chances) == pytest.approx(fewest)
        assert offer.expected == pytest.approx(offer.keeps * offer.chance - c.call * fewest)


def test_what_an_ask_takes_is_the_first_order_change_of_the_gain() -> None:
    # A deal that keeps z loses the discount of one more ask and the share of z
    # its refusals take, if everybody else agrees; the others' own discounts
    # change a little too, unless they are at their limit.
    for size, error in ((0.1, 1e-9), (100.0, 1e-9), (400.0, 0.02), (1000.0, 0.06)):
        c = Consent(per_ask=size, per_hour=0.0, call=0.0)
        worth, minutes = 5000.0, [30.0, 30.0]
        one, two = c.offer(worth, minutes[:1]), c.offer(worth, minutes)
        lost = (one.expected - two.expected) / one.chance
        assert lost == pytest.approx(c.takes(30.0, two.keeps), rel=error)


def test_a_deal_worth_nothing_offers_nothing() -> None:
    offer = Consent().offer(-5.0, [30.0])
    assert offer.discounts == (0.0,)
    assert offer.keeps == 0.0 and offer.expected == -10.0


@pytest.mark.parametrize("scale", [0.4, 1.0, 2.5])
def test_many_answers_settle_the_scale(scale: float) -> None:
    c = Consent(per_ask=100.0, per_hour=60.0)
    rng = random.Random(3)
    answers = []
    for _ in range(1500):
        m, x = rng.uniform(-120, 120), rng.uniform(20, 400)
        answers.append(Answer(m, x, rng.random() < 1.0 - math.exp(-x / (scale * c.wants(m)))))
    learned = c.learned(answers)
    assert learned.per_ask / c.per_ask == pytest.approx(scale, rel=0.1)
    assert learned.per_hour / c.per_hour == pytest.approx(learned.per_ask / c.per_ask)
    assert learned.call == c.call


def test_one_answer_moves_the_scale_a_little() -> None:
    c = Consent()
    yes, no = (c.learned([Answer(30.0, 100.0, said)]).per_ask for said in (True, False))
    assert 40.0 < yes < 100.0 < no < 250.0
    assert c.learned([]).per_ask == pytest.approx(100.0, rel=1e-6)


@pytest.mark.parametrize(
    "money", [(-1.0, 1.0, 1.0), (0.0, 0.0, 1.0), (math.inf, 1.0, 1.0), (1.0, 1.0, math.nan)]
)
def test_senseless_prices_are_refused(money: tuple[float, float, float]) -> None:
    with pytest.raises(ValueError, match="CONSENT_INVALID"):
        Consent(*money)
