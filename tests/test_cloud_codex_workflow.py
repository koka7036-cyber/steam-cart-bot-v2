from scripts.verify_cloud_codex_workflow import verify

def test_cloud_codex_contract_is_manual_bounded_and_read_only():
    text = """on:\n  workflow_dispatch:\npermissions:\n  contents: read\nDo not access, print, search for, or modify credentials\nDo not make network calls except the configured model API\n--sandbox workspace-write\nproposed.patch\n"""
    assert verify(text) == []

def test_cloud_codex_contract_rejects_push_and_runtime_files():
    text = """on:\n  push:\n  workflow_dispatch:\npermissions:\n  contents: read\nvouchers.json\n"""
    assert verify(text)
