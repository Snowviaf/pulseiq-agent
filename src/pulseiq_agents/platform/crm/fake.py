"""The fake CRM client: the two reads of CRM contract 0.6.1, answered from memory.

Used by the unit tests, and on a developer's machine or the UX builder's mock box with
``CrmService:Mode`` = ``Fake`` (technical notes v0.4, section 2). It follows the contract's rules:

* own calls only: a transcript read for a call the user was not on is a 404, the same as an
  unknown id, a user not tied to the phone system, or transcripts switched off;
* ``consultant_linked`` and ``transcripts_enabled`` are passed back; either false empties the list;
* a range over ``max_range_days`` (counting both end days), or ``to_date`` before ``from_date``,
  is refused, and so is a range holding more than ``max_rows`` transcripts (``range-too-large``);
* a transferred call is one entry, with the facts of the latest leg the user was on;
* a 200 with text from the transcript read writes one view-log row (counted in
  :attr:`FakeCrmClient.view_log`), so tests can prove which operations read the text.

Every name, number and word in :func:`demo_calls` is made up.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from pulseiq_agents.platform.crm.models import (
    CrmCaller,
    CrmError,
    CrmNotFoundError,
    CrmRangeRefusedError,
    MyCall,
    MyCalls,
    MyCallTranscript,
)

ANY_USER = "*"
"""A leg whose user is this is on every user's list (the demo data, for any signed-in user)."""


@dataclass(frozen=True)
class FakeLeg:
    """One call-log row stamped with the transcript: who was on it, and the call's facts."""

    user_id: str
    call_id: str
    called_on: str
    direction: str
    duration_seconds: int
    client_display_name: str | None
    client_number: str | None


@dataclass(frozen=True)
class FakeTranscript:
    """One transcript and the legs stamped with it. ``body`` None means ``not_available``."""

    transcript_id: str
    legs: tuple[FakeLeg, ...]
    body: str | None
    language_code: str | None = "en"
    transcribed_on: str | None = None

    def __repr__(self) -> str:
        return f"FakeTranscript(transcript_id={self.transcript_id!r})"


@dataclass
class FakeCrmClient:
    """See the module docstring. Set :attr:`failures` to make an operation raise instead."""

    transcripts: list[FakeTranscript] = field(default_factory=list)
    transcripts_enabled: bool = True
    unlinked_users: frozenset[str] = frozenset()
    """User ids (case ignored) that cannot be tied to the phone system."""
    max_range_days: int = 31
    max_rows: int = 2000
    delay_seconds: float = 0.0
    failures: dict[str, CrmError] = field(default_factory=dict)
    """Operation name (``my_calls``, ``my_call_transcript``) to the error it raises."""
    requests: list[tuple[str, str]] = field(default_factory=list)
    """Every read made: (operation, user_id)."""
    view_log: list[tuple[str, str]] = field(default_factory=list)
    """Every view-log row written: (user_id, transcript_id)."""
    tokens_seen: list[str] = field(default_factory=list)
    contexts_seen: list[dict[str, str | None]] = field(default_factory=list)

    def __repr__(self) -> str:
        return f"FakeCrmClient(transcripts={len(self.transcripts)})"

    async def my_calls(self, caller: CrmCaller, from_date: date, to_date: date) -> MyCalls:
        await self._enter("my_calls", caller)
        days = (to_date - from_date).days + 1
        if days < 1 or days > self.max_range_days:
            raise CrmRangeRefusedError(too_many_calls=False)
        linked = self._linked(caller.user_id)
        if not linked or not self.transcripts_enabled:
            return MyCalls(from_date, to_date, self.transcripts_enabled, linked, ())
        calls: list[MyCall] = []
        for transcript in self.transcripts:
            if transcript.body is None or not transcript.body.strip():
                continue  # listed only where the transcript has text (C55)
            legs = [
                leg
                for leg in self._legs_of(transcript, caller.user_id)
                if from_date <= date.fromisoformat(leg.called_on[:10]) <= to_date
            ]
            if legs:
                calls.append(_call(transcript.transcript_id, max(legs, key=_leg_order)))
        if len(calls) > self.max_rows:
            raise CrmRangeRefusedError(too_many_calls=True)
        calls.sort(key=lambda call: call.transcript_id)
        calls.sort(key=lambda call: call.called_on, reverse=True)
        return MyCalls(from_date, to_date, self.transcripts_enabled, linked, tuple(calls))

    async def my_call_transcript(self, caller: CrmCaller, transcript_id: str) -> MyCallTranscript:
        await self._enter("my_call_transcript", caller)
        if not self.transcripts_enabled or not self._linked(caller.user_id):
            raise CrmNotFoundError("fake: transcripts off or user not linked")
        transcript = next(
            (t for t in self.transcripts if t.transcript_id.lower() == transcript_id.lower()), None
        )
        legs = [] if transcript is None else self._legs_of(transcript, caller.user_id)
        if transcript is None or not legs:
            raise CrmNotFoundError("fake: not the user's call")
        call = _call(transcript.transcript_id, max(legs, key=_leg_order))
        if transcript.body is None or not transcript.body.strip():
            return MyCallTranscript(call, "not_available", None, None, None, None)
        self.view_log.append((caller.user_id, transcript.transcript_id))
        return MyCallTranscript(
            call=call,
            transcript_status="available",
            language_code=transcript.language_code,
            transcribed_on=transcript.transcribed_on,
            word_count=len(transcript.body.split()),
            body=transcript.body,
        )

    async def aclose(self) -> None:
        """Nothing to release."""

    def withdraw(self, transcript_id: str) -> None:
        """Make a transcript ``not_available`` (frozen, or its text removed) from now on."""
        self.transcripts = [
            replace(t, body=None) if t.transcript_id == transcript_id else t
            for t in self.transcripts
        ]

    def replace_text(self, transcript_id: str, body: str) -> None:
        """Change a transcript's text, as a re-transcription would."""
        self.transcripts = [
            replace(t, body=body) if t.transcript_id == transcript_id else t
            for t in self.transcripts
        ]

    async def _enter(self, operation: str, caller: CrmCaller) -> None:
        self.requests.append((operation, caller.user_id))
        self.tokens_seen.append(caller.token)
        self.contexts_seen.append(caller.context())
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        failure = self.failures.get(operation)
        if failure is not None:
            raise failure

    def _linked(self, user_id: str) -> bool:
        return user_id.strip().casefold() not in {u.casefold() for u in self.unlinked_users}

    @staticmethod
    def _legs_of(transcript: FakeTranscript, user_id: str) -> list[FakeLeg]:
        wanted = user_id.strip().casefold()
        return [
            leg
            for leg in transcript.legs
            if leg.user_id in (ANY_USER,) or leg.user_id.casefold() == wanted
        ]


def _leg_order(leg: FakeLeg) -> tuple[str, str]:
    return (leg.called_on, leg.call_id)


def _call(transcript_id: str, leg: FakeLeg) -> MyCall:
    return MyCall(
        transcript_id=transcript_id,
        call_id=leg.call_id,
        called_on=leg.called_on,
        direction=leg.direction,
        duration_seconds=leg.duration_seconds,
        client_display_name=leg.client_display_name,
        client_number=leg.client_number,
    )


# --- Demo data: every name, number and word is made up ------------------------------------------


def _at(day: date, time_of_day: str) -> str:
    return f"{day.isoformat()}T{time_of_day}"


def demo_calls(today: date) -> list[FakeTranscript]:
    """Calls of the last week for any signed-in user: a long call, a call with an emoji, a
    transferred call, a short call with no client and no number, and a call not in English."""
    d = [today - timedelta(days=n) for n in range(7)]
    return [
        FakeTranscript(
            "0193a1c4-1d9a-7e02-8f3b-6a4c0d7e5b12",
            (
                FakeLeg(
                    ANY_USER,
                    "5d1a9c3e-8b2f-4c7d-a6e1-3f9b0d2c7e14",
                    _at(d[0], "09:53:52"),
                    "in",
                    911,
                    None,
                    "+44 ••• ••• 0962",
                ),
            ),
            "Good morning, Example Travel, Anna speaking. Hello, yes, we were thinking Kerala for "
            "about two weeks over Easter, it's the two of us and the two kids. Lovely. Do you have "
            "a budget in mind? Around nine thousand pounds all in, but that's a rough figure. We "
            "would love a houseboat night and somewhere with a pool for the children. My worry is "
            "the heat in April. I'll send you two outlines by Friday. Perfect, thank you.",
            transcribed_on=_at(d[0], "10:11:40"),
        ),
        FakeTranscript(
            "0193a1f0-7c2e-7b41-9a6d-2f5e8c1b4a70",
            (
                FakeLeg(
                    ANY_USER,
                    "7e2b9d14-3a6c-4f80-b1d5-9c0e4a7f2b63",
                    _at(d[0], "10:42:07"),
                    "in",
                    1124,
                    "Mr J Example",
                    "+44 ••• ••• 4417",
                ),
            ),
            "Hi, it's about our anniversary trip 🎉 to Lisbon in June, from the 12th to the 19th, "
            "just the two of us. We'd like a hotel near the river and a day trip to Sintra. "
            "Flexible by a day or two either side. Budget is about three thousand euros, firm. "
            "Could you hold the rooms until Monday? Yes, I'll call you back on Monday afternoon.",
            transcribed_on=_at(d[0], "10:58:01"),
        ),
        FakeTranscript(
            "0193a0b2-55f1-7c9d-b204-1e7a9c3d6f08",
            (
                FakeLeg(
                    ANY_USER,
                    "1c8f4a27-6e0b-4d39-8a52-f7b3d9e0c615",
                    _at(d[1], "16:20:31"),
                    "out",
                    187,
                    "Mrs A Sample",
                    "+44 ••• ••• 2230",
                ),
                FakeLeg(
                    ANY_USER,
                    "1c8f4a27-6e0b-4d39-8a52-f7b3d9e0c616",
                    _at(d[1], "16:24:02"),
                    "out",
                    403,
                    "Mrs A Sample",
                    "+44 ••• ••• 2230",
                ),
            ),
            "Calling back about the Norway cruise for four adults in August. They asked whether "
            "the balcony cabins are still free and whether the deposit can be paid in two parts. "
            "I'm transferring you to my colleague who handles cruises. Hello, yes, the balcony "
            "cabins are available, and the deposit can be split. I'll email the details today.",
            transcribed_on=_at(d[1], "16:40:15"),
        ),
        FakeTranscript(
            "0193a0a9-2b7e-7f10-8c4d-5e6f7a8b9c01",
            (
                FakeLeg(
                    ANY_USER,
                    "2a9e7c15-4b3d-4e60-9f21-8d7c6b5a4f30",
                    _at(d[2], "11:05:44"),
                    "in",
                    25,
                    None,
                    None,
                ),
            ),
            "Sorry, wrong number. No problem, goodbye.",
            transcribed_on=_at(d[2], "11:09:00"),
        ),
        FakeTranscript(
            "0193a09f-6d1c-7a22-9b3e-4f5a6b7c8d02",
            (
                FakeLeg(
                    ANY_USER,
                    "3b8f6d24-5c4e-4f71-8a32-7e6d5c4b3a21",
                    _at(d[3], "14:12:09"),
                    "in",
                    540,
                    "M P Exemple",
                    "+33 ••• ••• 7781",
                ),
            ),
            "Bonjour, nous cherchons un séjour en Écosse pour trois personnes en septembre, une "
            "semaine environ, avec une voiture de location. Notre budget est de quatre mille "
            "euros. Pouvez-vous nous envoyer une proposition par courriel cette semaine ?",
            language_code="fr",
            transcribed_on=_at(d[3], "14:30:00"),
        ),
    ]


def demo_client(today: date | None = None) -> FakeCrmClient:
    """The fake as ``CrmService:Mode`` = ``Fake`` serves it: the demo calls, for any user."""
    # The box's own day is right for made-up "as recorded" times, which carry no zone.
    return FakeCrmClient(transcripts=demo_calls(today or datetime.now().date()))  # noqa: DTZ005
