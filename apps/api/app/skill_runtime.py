"""Load a frozen run package into an actual provider request."""
import json

from app.events import append_task_run_event
from app.agent_instructions import AGENT_INSTRUCTION_BINDING_KEY
from app.skills import instruction, receipt, selected_binding


def _selected(metrics, workspace_id, agent_id, agent=None):
    agent = agent or metrics.get(AGENT_INSTRUCTION_BINDING_KEY, {})
    return selected_binding(metrics, workspace_id, agent_id, agent.get("role"), agent.get("profileId"))


def load_instruction(metrics, workspace_id, agent_id, adapter_type, *, agent=None):
    binding = _selected(metrics, workspace_id, agent_id, agent)
    return instruction(binding, adapter_type) if binding else ""


def record_loaded(db, run, workspace_id, agent_id, adapter_type):
    metrics = json.loads(run.metrics_json)
    binding = _selected(metrics, workspace_id, agent_id)
    if binding is None:
        return
    evidence = receipt(binding, adapter_type, loaded=True)
    if metrics.get("skills") == evidence:
        return
    metrics["skills"] = evidence
    run.metrics_json = json.dumps(metrics, separators=(",", ":"))
    db.add(run)
    db.commit()
    if evidence["skills"]:
        event = "skills.loaded" if any(s["status"] == "loaded" for s in evidence["skills"]) else "skills.skipped"
        append_task_run_event(db, task_run_id=run.id, event_type=event, payload_json=json.dumps(evidence))
