"""What to offer for moving a promised time, and whether a call is worth making.

A deal (:class:`mobiroute.vrp.promise.Deal`) is worth :math:`W` if each of its
:math:`n` customers agrees. How much a customer wants for the trouble is not
known. The model here says it with one number per ask: customer :math:`i`
agrees to a discount :math:`x` with probability
:math:`F_i(x) = 1 - e^{-x / m_i}`, where :math:`m_i` is what such a change is
worth to a customer on average.

**Offers.** The company keeps :math:`z = W - \\sum x_i` if all agree, so it
expects :math:`G(x) = z \\prod_i F_i(x_i)`. The logarithm of :math:`G` is
concave and its derivatives vanish where :math:`F_i'/F_i = 1/z`, that is

.. math::

    x_i = m_i \\ln(1 + z / m_i), \\qquad
    P_i = \\frac{z}{z + m_i}, \\qquad
    z + \\sum_i m_i \\ln(1 + z / m_i) = W .

The left side of the last equation grows with :math:`z`, so there is one
solution, found by bisection. The offers can be named in advance: once some
customers have agreed, the best offers to the others are the same ones,
because what is left of :math:`W` is :math:`z` and their own discounts. No
offer buys more than ``SURE`` certainty, however large the stake: the tail of
the model is a guess, and an order that has to be served would pay anything
for the last percent. The left side then has :math:`\\min(x_i, x_{SURE})` in
place of :math:`x_i` and still grows with :math:`z`.

**Calls.** Nothing is paid unless all agree, so the calls stop at the first
refusal. With calls of equal cost the fewest are wasted if the customer least
likely to agree is asked first (exchange two neighbours in the order: the
expected number of calls falls iff the lower probability goes first).

**What does not depend on the model.** The limit :math:`W` comes from the plan
alone. Wrong averages :math:`m_i` make the offers too timid or too generous,
never dearer than :math:`W`; :meth:`Consent.learned` rescales them to the
answers heard so far.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

#: How far one round of answers may move the averages: standard deviation of
#: the logarithm of their scale before anything has been heard.
PRIOR = 1.0
#: No offer buys more certainty of a yes than this.
SURE = 0.95


@dataclass(frozen=True, slots=True)
class Answer:
    """What a customer said to an offer."""

    minutes: float
    discount: float
    agreed: bool


@dataclass(frozen=True, slots=True)
class Offer:
    """Discounts for the asks of one deal, in the order of the asks."""

    discounts: tuple[float, ...]
    #: Probability that each customer agrees.
    chances: tuple[float, ...]
    #: What the company keeps if all agree.
    keeps: float
    #: Positions of the asks in the order the customers should be called.
    order: tuple[int, ...]
    #: Expected gain less the calls: worth calling when above zero.
    expected: float

    @property
    def chance(self) -> float:
        """Probability that every customer agrees."""
        return math.prod(self.chances)


@dataclass(frozen=True, slots=True)
class Consent:
    """What customers want for a change of a promised time, on average."""

    #: For being asked at all, however small the change.
    per_ask: float = 100.0
    #: For every hour the service moves out of the promised window.
    per_hour: float = 100.0
    #: Cost of one call.
    call: float = 10.0

    def __post_init__(self) -> None:
        money = (self.per_ask, self.per_hour, self.call)
        if not all(0.0 <= v < math.inf for v in money) or self.per_ask + self.per_hour <= 0.0:
            raise ValueError("CONSENT_INVALID")

    def wants(self, minutes: float) -> float:
        """The average price of a change by ``minutes`` in either direction."""
        return max(self.per_ask + self.per_hour * abs(minutes) / 60.0, 1e-9)

    def takes(self, minutes: float, stake: float) -> float:
        """What one more ask takes from a deal that keeps ``stake``.

        Its best discount, the share of the stake lost to its refusals and
        the call: the first-order change of the expected gain, in money of a
        deal that everybody agrees to.
        """
        m = self.wants(minutes)
        return _best(stake, m) + stake * max(m / (stake + m), 1.0 - SURE) + self.call

    def offer(self, worth: float, minutes: Sequence[float], *, tick: float = 0.0) -> Offer:
        """The best discounts for a deal of this worth, and what to expect of it.

        ``tick`` rounds every discount down to a multiple of itself (at least
        one); the chances and the expected gain are those of the rounded ones.
        """
        means = [self.wants(m) for m in minutes]
        keeps = _margin(worth, means)
        discounts = tuple(_best(keeps, m) for m in means)
        if tick > 0.0:
            discounts = tuple(max(1, math.floor(x / tick + 1e-9)) * tick for x in discounts)
            keeps = worth - sum(discounts)
        chances = tuple(-math.expm1(-x / m) for x, m in zip(discounts, means, strict=True))
        order = tuple(sorted(range(len(means)), key=lambda k: (chances[k], k)))
        calls = 0.0
        asked = 1.0
        for k in order:
            calls += asked
            asked *= chances[k]
        return Offer(
            discounts=discounts,
            chances=chances,
            keeps=keeps,
            order=order,
            expected=keeps * asked - self.call * calls,
        )

    def learned(self, answers: Sequence[Answer]) -> Consent:
        """The averages rescaled to the answers: the most likely common factor.

        Agreeing to :math:`x` says that the customer wanted at most
        :math:`x`, refusing that they wanted more. The factor starts from one
        with a spread of ``PRIOR`` on the logarithmic scale, so a few answers
        move the averages a little and many settle them.
        """
        heard = [(max(a.discount, 0.0) / self.wants(a.minutes), a.agreed) for a in answers]

        def loss(log_factor: float) -> float:
            total = log_factor * log_factor / (2.0 * PRIOR * PRIOR)
            for x, agreed in heard:
                u = x * math.exp(-log_factor)
                total += (-math.log(max(-math.expm1(-u), 1e-300))) if agreed else u
            return total

        lo, hi = -6.0, 6.0
        for _ in range(80):  # the loss has one minimum; each step keeps two thirds
            a, b = lo + (hi - lo) / 3.0, hi - (hi - lo) / 3.0
            if loss(a) <= loss(b):
                hi = b
            else:
                lo = a
        factor = math.exp((lo + hi) / 2.0)
        return replace(self, per_ask=self.per_ask * factor, per_hour=self.per_hour * factor)


def _best(keeps: float, m: float) -> float:
    """The best discount for a customer who wants ``m`` on average, if ``keeps`` is at stake."""
    return m * min(math.log1p(keeps / m), -math.log1p(-SURE))


def _margin(worth: float, means: Sequence[float]) -> float:
    """What is left once every customer gets the best discount: a root, by bisection."""
    if worth <= 0.0:
        return 0.0
    lo, hi = 0.0, worth
    for _ in range(200):
        z = (lo + hi) / 2.0
        if z in (lo, hi):
            break
        if z + sum(_best(z, m) for m in means) < worth:
            lo = z
        else:
            hi = z
    return (lo + hi) / 2.0
