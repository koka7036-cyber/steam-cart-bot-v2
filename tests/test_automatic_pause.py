from automatic_pause import PauseReason, evaluate_pause

def test_pause_is_fail_closed_for_any_blocker():
    r=evaluate_pause(available_stock=0, required_balance="10", balance="2", profitable=False, supplier_error=True, critical_error=True, anomalous_market=True)
    assert r.paused and r.reasons == tuple(PauseReason)

def test_healthy_state_continues():
    r=evaluate_pause(available_stock=2, required_balance=10, balance=10, profitable=True)
    assert not r.paused and not r.reasons

def test_invalid_inputs_rejected():
    import pytest
    with pytest.raises(ValueError): evaluate_pause(available_stock=-1, required_balance=0, balance=0, profitable=True)
