"""The graders and the statistics: a wrong yardstick is worse than none."""
import pytest

from evals.agent import everyday_tasks
from evals.agent.run import chance, interval


@pytest.mark.parametrize("text,number,right", [
    ("It is 3596.", "3596", True), ("₹3,596.00 in total", "3596", True), ("3596.5", "3596", False), ("13596", "3596", False), ("35960", "3596", False), ("(3596)", "3596", True)])
def test_a_number_counts_however_it_is_written(text, number, right):
    assert everyday_tasks.Outcome(text, {}, []).says(number) is right


def test_statistics_against_known_values():
    assert interval(12, 20) == pytest.approx((0.387, 0.781), abs=0.001)  # Wilson
    assert chance(5, 0) == pytest.approx(0.0625) and chance(8, 1) == pytest.approx(0.0390625) and chance(3, 3) == 1
