"""Fixtures shared by the test modules."""
import pytest

from dcopt.heat import design

from synthetic import synthetic_hours


@pytest.fixture
def hours(monkeypatch):
    """Two made-up winters in place of the JMA record behind dcopt.heat.design (synthetic.synthetic_hours)."""
    hrs = synthetic_hours()
    monkeypatch.setattr(design, "load_hours", lambda years=None: hrs)
    design.design_hours.cache_clear()
    design.capped_energy.cache_clear()
    yield hrs
    design.design_hours.cache_clear()
    design.capped_energy.cache_clear()
