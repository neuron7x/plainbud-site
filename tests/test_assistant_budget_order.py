"""Денна межа звернень до моделі (DAY_CAP) списується лише за справжнє звернення (аудит 13.12): відмова «усі слоти зайняті»
й розмова без жодної репліки користувача бюджету не витрачають — раніше лічильник ріс до перевірки слота."""
import threading
from datetime import date, timedelta

import server.assistant as A


def test_a_busy_slot_or_an_empty_conversation_does_not_spend_the_daily_budget(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test-key-not-used')
    monkeypatch.setenv('ASSIST_THIRD_PARTY_DISCLOSED', '1')
    monkeypatch.setenv('ASSIST_LLM', '1')
    today = date(2099, 1, 15)
    monkeypatch.setattr(A, '_day', {'d': today, 'n': 7})
    monkeypatch.setattr(A, '_slots', threading.BoundedSemaphore(1))
    assert A._slots.acquire(blocking=False)                               # єдиний слот зайнято іншим зверненням
    assert A.llm_turn([{'role': 'user', 'text': 'Потрібен екскаватор'}], {}, today) is None
    assert A._day['n'] == 7                                               # відмова «зайнято» — бюджет не списано
    A._slots.release()
    assert A.llm_turn([{'role': 'bot', 'text': 'Вітаю'}], {}, today) is None   # немає репліки користувача — звернення немає
    assert A._day['n'] == 7 and A._slots.acquire(blocking=False)          # і слот повернуто


def test_the_daily_cap_admits_exactly_day_cap_calls(monkeypatch):
    today = date(2099, 1, 16)
    monkeypatch.setattr(A, '_day', {'d': today, 'n': A.DAY_CAP - 1})
    assert A._budget_ok(today) is True and A._day['n'] == A.DAY_CAP      # останнє дозволене звернення дня
    assert A._budget_ok(today) is False and A._day['n'] == A.DAY_CAP     # межа — рівно DAY_CAP, не DAY_CAP + 1
    assert A._budget_ok(today + timedelta(days=1)) is True               # новий київський день — новий бюджет
