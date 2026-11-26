from operator_advice import advise_operator
from status_panel import ComponentState, ComponentStatus, build_status_panel

def panel(**overrides):
 names=("funpay","steam","telegram","database","stock","orders","errors")
 c={k:ComponentStatus(ComponentState.OK,"ok") for k in names}; c.update(overrides); return build_status_panel(c)
def test_errors_first():
 r=advise_operator(panel(steam=ComponentStatus(ComponentState.ERROR,"down"))); assert r.priority=="critical"
def test_unknown_blocks_automation():
 r=advise_operator(build_status_panel({})); assert r.priority=="high"
def test_healthy_is_observation():
 assert advise_operator(panel()).priority=="low"
