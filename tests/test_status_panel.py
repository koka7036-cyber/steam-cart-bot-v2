import pytest
from status_panel import ComponentState, ComponentStatus, build_status_panel

def test_all_healthy_is_ok():
 c={k:ComponentStatus(ComponentState.OK,"ok") for k in ("funpay","steam","telegram","database","stock","orders","errors")}
 assert build_status_panel(c).overall is ComponentState.OK
def test_missing_component_warns():
 c={"funpay":ComponentStatus(ComponentState.OK,"ok")}
 p=build_status_panel(c); assert p.overall is ComponentState.WARN and p.components["steam"].state is ComponentState.UNKNOWN
def test_error_dominates():
 c={"funpay":ComponentStatus(ComponentState.OK,"ok"),"errors":ComponentStatus(ComponentState.ERROR,"failed")}
 assert build_status_panel(c).overall is ComponentState.ERROR
def test_unexpected_component_rejected():
 with pytest.raises(ValueError): build_status_panel({"other":ComponentStatus(ComponentState.OK,"ok")})
