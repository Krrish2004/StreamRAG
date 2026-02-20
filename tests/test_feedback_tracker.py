"""Tests for the FeedbackTracker gating module."""

from streamrag.gating.feedback import FeedbackTracker


def test_record_injection():
    """last_injected set correctly after record_injection."""
    tracker = FeedbackTracker()
    tracker.record_injection(["Foo", "Bar", "baz"])
    assert tracker.last_injected == {"Foo", "Bar", "baz"}


def test_check_usage_positive():
    """Entity found in tool_args returns True and resets ignores."""
    tracker = FeedbackTracker()
    tracker.record_injection(["MyComponent"])
    tracker.consecutive_ignores = 5  # pre-set to verify reset
    result = tracker.check_usage("editing MyComponent in the file")
    assert result is True
    assert tracker.consecutive_ignores == 0


def test_check_usage_negative():
    """Entity not found in tool_args returns False and increments ignores."""
    tracker = FeedbackTracker()
    tracker.record_injection(["MyComponent"])
    result = tracker.check_usage("doing something unrelated")
    assert result is False
    assert tracker.consecutive_ignores == 1


def test_should_dampen_after_3_ignores():
    """should_dampen returns True after 3 consecutive ignores."""
    tracker = FeedbackTracker()
    tracker.record_injection(["Foo"])
    assert tracker.should_dampen() is False
    tracker.check_usage("unrelated1")
    assert tracker.should_dampen() is False
    tracker.check_usage("unrelated2")
    assert tracker.should_dampen() is False
    tracker.check_usage("unrelated3")
    assert tracker.should_dampen() is True


def test_reset_on_positive():
    """A positive check_usage resets the ignore counter."""
    tracker = FeedbackTracker()
    tracker.record_injection(["Target"])
    tracker.check_usage("miss1")
    tracker.check_usage("miss2")
    assert tracker.consecutive_ignores == 2
    tracker.check_usage("using Target here")
    assert tracker.consecutive_ignores == 0
    assert tracker.should_dampen() is False


def test_budget_multiplier():
    """budget_multiplier returns correct values for 0, 1, 2, 3 ignores."""
    tracker = FeedbackTracker()
    tracker.record_injection(["X"])

    # 0 ignores -> 1.0
    assert tracker.budget_multiplier() == 1.0

    # 1 ignore -> 1.0
    tracker.check_usage("miss")
    assert tracker.budget_multiplier() == 1.0

    # 2 ignores -> 0.5
    tracker.check_usage("miss")
    assert tracker.budget_multiplier() == 0.5

    # 3 ignores -> 0.0
    tracker.check_usage("miss")
    assert tracker.budget_multiplier() == 0.0
