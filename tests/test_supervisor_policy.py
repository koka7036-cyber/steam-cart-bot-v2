from supervisor_policy import HealthSnapshot, SupervisorAction, decide_supervisor_action

def test_healthy_continues():
 assert decide_supervisor_action(HealthSnapshot(True,1,True,True)).action is SupervisorAction.CONTINUE
def test_dead_restarts_until_limit():
 assert decide_supervisor_action(HealthSnapshot(False,None,True,True),restart_attempts=0).action is SupervisorAction.RESTART
 assert decide_supervisor_action(HealthSnapshot(False,None,True,True),restart_attempts=3).action is SupervisorAction.STOP
def test_storage_failure_stops():
 assert decide_supervisor_action(HealthSnapshot(True,1,False,True)).reason=="storage_unhealthy"
