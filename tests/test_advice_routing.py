from advice_confidence import Confidence, ConfidenceResult
from advice_routing import AdviceRoute, route_advice

def test_none_discarded(): assert route_advice(ConfidenceResult(Confidence.NONE,"x")).route is AdviceRoute.DISCARD
def test_low_goes_operator(): assert route_advice(ConfidenceResult(Confidence.LOW,"x")).route is AdviceRoute.SHOW_OPERATOR
def test_high_never_auto_sends(): assert route_advice(ConfidenceResult(Confidence.HIGH,"x")).route is AdviceRoute.HOLD
