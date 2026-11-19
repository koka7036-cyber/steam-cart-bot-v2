from risk_control import RiskContext, RiskDecision, RiskMode, evaluate_risk


def test_read_only_allows_after_basic_checks() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.READ_ONLY,
            authorized=True,
            state_known=True,
            conditions_ok=True,
            preview_ready=True,
        )
    )
    assert result.decision is RiskDecision.ALLOW
    assert result.reason == "read_only"


def test_dry_run_allows_after_preview() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.DRY_RUN,
            authorized=True,
            state_known=True,
            conditions_ok=True,
            preview_ready=True,
        )
    )
    assert result.decision is RiskDecision.ALLOW
    assert result.reason == "dry_run"


def test_unknown_state_stops_before_preview_or_confirmation() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.MANUAL_CONFIRMATION,
            authorized=True,
            state_known=False,
            conditions_ok=True,
            preview_ready=True,
            confirmed=True,
        )
    )
    assert result.decision is RiskDecision.STOP
    assert result.reason == "state_unknown"


def test_manual_confirmation_requires_confirmation() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.MANUAL_CONFIRMATION,
            authorized=True,
            state_known=True,
            conditions_ok=True,
            preview_ready=True,
            confirmed=False,
        )
    )
    assert result.decision is RiskDecision.STOP
    assert result.reason == "confirmation_required"


def test_real_mode_stays_fail_closed() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.REAL,
            authorized=True,
            state_known=True,
            conditions_ok=True,
            preview_ready=True,
            confirmed=True,
        )
    )
    assert result.decision is RiskDecision.STOP
    assert result.reason == "real_execution_requires_separate_approval"


def test_failed_condition_stops() -> None:
    result = evaluate_risk(
        RiskContext(
            mode=RiskMode.DRY_RUN,
            authorized=True,
            state_known=True,
            conditions_ok=False,
            preview_ready=True,
        )
    )
    assert result.decision is RiskDecision.STOP
    assert result.reason == "conditions_failed"
