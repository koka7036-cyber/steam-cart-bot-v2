from state_explainer import explain_status
from status_panel import ComponentState, ComponentStatus, build_status_panel

def test_explanation_is_deterministic_and_warns():
 p=build_status_panel({"telegram":ComponentStatus(ComponentState.ERROR,"offline")})
 s=explain_status(p); assert "telegram: error — offline" in s and "не следует выполнять" in s
def test_healthy_explanation_has_no_false_warning():
 names=("funpay","steam","telegram","database","stock","orders","errors")
 p=build_status_panel({n:ComponentStatus(ComponentState.OK,"ok") for n in names})
 assert "не следует выполнять" not in explain_status(p)
